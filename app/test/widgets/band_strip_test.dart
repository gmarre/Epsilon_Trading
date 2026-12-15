import 'dart:ui' as ui;

import 'package:noam_app/core/charts/band_strip.dart';
import 'package:noam_app/core/theme/app_theme.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('the bands are painted, each over its own dates', (tester) async {
    const first = Color(0xFF112233), second = Color(0xFF445566);
    final dates = [for (var i = 0; i < 100; i++) DateTime.utc(2024).add(Duration(days: i))];
    final key = GlobalKey();
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.light(),
        home: Scaffold(
          body: Align(
            alignment: Alignment.topLeft,
            child: RepaintBoundary(
              key: key,
              child: SizedBox(
                width: 600,
                child: BandStrip(
                  semanticLabel: 'États',
                  title: 'États',
                  dates: dates,
                  labelsExtent: 64,
                  bands: [
                    (from: dates.first, to: dates[49], color: first, text: null),
                    (from: dates[49], to: dates.last, color: second, text: null),
                  ],
                  legend: const [(color: first, label: 'un', present: true)],
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final pixels = await tester.runAsync(() async {
      final boundary = key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      final image = await boundary.toImage();
      final data = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
      return (width: image.width, data: data!);
    });
    Color at(int x, int y) {
      final i = (y * pixels!.width + x) * 4;
      final d = pixels.data;
      return Color.fromARGB(255, d.getUint8(i), d.getUint8(i + 1), d.getUint8(i + 2));
    }

    // Middle of the strip, left then right of the change.
    expect(at(100, 16), first);
    expect(at(450, 16), second);
    // Same right edge as a chart with labels of that width (64 and the gap of the axis, 8).
    expect(at(525, 16), second);
    expect(at(530, 16), isNot(second));
  });
}
