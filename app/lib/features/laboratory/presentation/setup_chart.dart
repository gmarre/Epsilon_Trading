import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';

/// Daily candles of a setup up to D−1, with MM10, MM20, MM50 and volume. Light on purpose: a
/// page shows a dozen of them. The pivot is only drawn when [pivot] is given.
class SetupChartView extends StatelessWidget {
  const SetupChartView({super.key, required this.bars, this.pivot, this.height = 220});

  final List<SetupBar> bars;
  final double? pivot;
  final double height;

  @override
  Widget build(BuildContext context) => RepaintBoundary(
    child: CustomPaint(
      size: Size(double.infinity, height),
      painter: _SetupPainter(bars: bars, pivot: pivot, colors: context.noam, mono: context.mono),
    ),
  );
}

class _SetupPainter extends CustomPainter {
  _SetupPainter({
    required this.bars,
    required this.pivot,
    required this.colors,
    required this.mono,
  });

  final List<SetupBar> bars;
  final double? pivot;
  final NoamColors colors;
  final TextStyle mono;

  static const _axis = 46.0, _volume = 34.0, _dates = 16.0;

  @override
  void paint(Canvas canvas, Size size) {
    if (bars.isEmpty) return;
    final width = size.width - _axis, bottom = size.height - _dates - _volume - 4;
    var low = double.infinity, high = double.negativeInfinity, most = 1;
    for (final b in bars) {
      low = math.min(low, b.bar.low);
      high = math.max(high, b.bar.high);
      most = math.max(most, b.bar.volume);
    }
    if (pivot case final p?) high = math.max(high, p);
    final span = math.max(high - low, high * 0.002);
    double y(double price) => 4 + (high - price) / span * (bottom - 4);
    final slot = width / bars.length;
    double x(int i) => (i + 0.5) * slot;

    void text(String s, Offset at, {bool end = false, Color? color}) {
      final painter = TextPainter(
        text: TextSpan(
          text: s,
          style: mono.copyWith(fontSize: 10, color: color ?? colors.muted),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      painter.paint(canvas, at + Offset(end ? -painter.width : 0, -painter.height / 2));
      painter.dispose();
    }

    final grid = Paint()..color = colors.line.withValues(alpha: 0.5);
    final step = niceStep(span / 4);
    for (var v = (low / step).ceil() * step; v <= high; v += step) {
      canvas.drawLine(Offset(0, y(v)), Offset(width, y(v)), grid);
      text(Fr.number(v, decimals: step < 1 ? 2 : 0), Offset(width + 6, y(v)));
    }

    final body = math.max(1.0, slot * 0.66);
    final base = size.height - _dates;
    for (final (i, b) in bars.indexed) {
      final up = b.bar.close >= b.bar.open;
      final paint = Paint()..color = up ? colors.gain : colors.loss;
      canvas
        ..drawRect(
          Rect.fromLTRB(
            x(i) - body / 2,
            base - b.bar.volume / most * _volume,
            x(i) + body / 2,
            base,
          ),
          Paint()..color = colors.line,
        )
        ..drawLine(Offset(x(i), y(b.bar.high)), Offset(x(i), y(b.bar.low)), paint);
      final top = y(math.max(b.bar.open, b.bar.close));
      final end = y(math.min(b.bar.open, b.bar.close));
      canvas.drawRect(
        Rect.fromLTRB(x(i) - body / 2, top, x(i) + body / 2, math.max(end, top + 1)),
        paint,
      );
    }

    void average(double? Function(SetupBar) of, Color color, {bool dashed = false}) {
      Offset? last;
      final paint = Paint()
        ..color = color
        ..strokeWidth = 1.3;
      for (final (i, b) in bars.indexed) {
        final v = of(b);
        final point = v == null || v < low || v > high ? null : Offset(x(i), y(v));
        if (last != null && point != null && !(dashed && i.isOdd)) {
          canvas.drawLine(last, point, paint);
        }
        last = point;
      }
    }

    average((b) => b.ma50, colors.muted, dashed: true);
    average((b) => b.ma20, colors.muted);
    average((b) => b.ma10, colors.text);

    if (pivot case final p?) {
      final paint = Paint()
        ..color = colors.accent
        ..strokeWidth = 1.5;
      for (var left = width * 0.6; left < width; left += 7) {
        canvas.drawLine(Offset(left, y(p)), Offset(math.min(left + 4, width), y(p)), paint);
      }
    }
    final line = size.height - _dates / 2 + 1;
    text(Fr.date(bars.first.bar.time), Offset(0, line));
    text(Fr.date(bars.last.bar.time), Offset(width, line), end: true, color: colors.text);
  }

  @override
  bool shouldRepaint(_SetupPainter old) =>
      old.bars != bars || old.pivot != pivot || old.colors != colors;
}
