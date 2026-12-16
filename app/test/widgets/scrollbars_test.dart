import 'dart:ui' show PointerDeviceKind;

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/widgets/data_grid.dart';

import '../helpers/pump_app.dart';

/// Moves a mouse over the middle of [area], then along its right and bottom edges, where the
/// bars are: each hover asks a scrollbar for the position of its controller.
Future<void> _hover(WidgetTester tester, Rect area) async {
  final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
  addTearDown(mouse.removePointer);
  await mouse.addPointer(location: area.center);
  for (final at in [
    area.center,
    area.centerRight - const Offset(3, 0),
    area.topRight + const Offset(-3, 40),
    area.bottomCenter - const Offset(0, 3),
  ]) {
    await mouse.moveTo(at);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull, reason: 'hover at $at');
  }
}

void main() {
  // The page scrolls with a mouse on these platforms, the web included.
  final desktops = TargetPlatformVariant.only(TargetPlatform.windows);

  testWidgets('a mouse over the bar of a page', (tester) async {
    await pumpApp(tester, location: '/labo/mesures');
    await _hover(tester, const Rect.fromLTRB(300, 100, 1440, 1000));
    // The bar moves the page it belongs to.
    final page = find.byType(Scrollbar).evaluate().map((e) => e.widget as Scrollbar).first;
    expect(page.controller!.hasClients, isTrue);
    expect(page.controller!.position.maxScrollExtent, greaterThan(0));
  }, variant: desktops);

  testWidgets('a mouse over the bar of a wide table', (tester) async {
    await pumpApp(tester, location: '/runs/125', size: phone);
    final table = find.byWidgetPredicate((w) => w is DataGrid && w.minWidth > 400).first;
    await tester.ensureVisible(table);
    await tester.pumpAndSettle();
    await _hover(tester, tester.getRect(table).intersect(Offset.zero & phone));
  }, variant: desktops);

  for (final page in ['mesures', 'titre', 'revue', 'regime']) {
    testWidgets('one bar per scroll view on /labo/$page', (tester) async {
      await pumpApp(tester, location: '/labo/$page');
      final controllers = [
        for (final bar in tester.widgetList<Scrollbar>(find.byType(Scrollbar))) bar.controller,
      ];
      expect(controllers.nonNulls, hasLength(controllers.length));
      expect(controllers.toSet(), hasLength(controllers.length));
    }, variant: desktops);
  }
}
