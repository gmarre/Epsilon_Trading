import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/format/fr_format.dart';
import 'package:noam_app/core/widgets/meter_bar.dart';

import '../helpers/pump_app.dart';

final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

Future<void> _scrollTo(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 400, scrollable: _page.first, maxScrolls: 100);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('opens on the latest session with its regime and cascade', (tester) async {
    await pumpApp(tester, location: '/market');
    expect(find.text('Séance du vendredi 11 décembre 2026'), findsOneWidget);
    expect(find.textContaining('données d\'illustration'), findsOneWidget);
    expect(find.text('×${Fr.nbsp}0,5'), findsOneWidget);
    expect(find.text('1 condition défavorable sur 3'), findsOneWidget);
    expect(find.text('21,5'), findsOneWidget);
    expect(find.text('! Défavorable (> 20)'), findsOneWidget);
    expect(find.text('CPI · mer. 16/12'), findsOneWidget);
    expect(find.text('Entrées bloquées le mar. 15/12 (HR-03)'), findsOneWidget);
    // One bar per step of the funnel, the universe full.
    expect(find.byType(MeterBar), findsNWidgets(6));
    expect(find.text('Séance suivante ›').hitTestable(), findsOneWidget);
    expect(
      tester
          .widget<OutlinedButton>(find.widgetWithText(OutlinedButton, 'Séance suivante ›'))
          .onPressed,
      isNull,
    );
  });

  testWidgets('a step lists its eliminated stocks with the failed criterion', (tester) async {
    await pumpApp(tester, location: '/market');
    expect(find.text('APP'), findsOneWidget, reason: 'never both eliminated and retained');
    // The base step is open by default.
    expect(find.text('Base : titres éliminés (échantillon de 12)'), findsOneWidget);
    expect(find.text('SHOP'), findsOneWidget);
    expect(find.text('TEC-007 · Participation'), findsWidgets);

    await tester.tap(find.text('Tendance'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Tendance : titres éliminés'), findsOneWidget);
    expect(find.text('UBER'), findsOneWidget);
    expect(find.text('SHOP'), findsNothing);

    // Tapping the open step closes it.
    await tester.tap(find.text('Tendance'));
    await tester.pumpAndSettle();
    expect(find.textContaining(': titres éliminés'), findsNothing);
  });

  testWidgets('sensitivity in counts only, with a way to a variant', (tester) async {
    await pumpApp(tester, location: '/market');
    await _scrollTo(tester, find.text('Base CON-001'));
    expect(find.text('31${Fr.nbsp}%'), findsOneWidget);
    expect(find.text('5 → 20'), findsOneWidget);
    expect(find.text('Règle de Noam : conservée'), findsOneWidget);
    await tester.tap(find.text('Essayer dans une variante').first);
    await tester.pumpAndSettle();
    expect(find.text('YAML complet'), findsOneWidget);
    expect(find.text('Réglages'), findsOneWidget);
  });

  testWidgets('a retained stock shows why, with its verdicts', (tester) async {
    await pumpApp(tester, location: '/market');
    final row = find.text('ENPH');
    await _scrollTo(tester, row);
    await tester.tap(row);
    await tester.pumpAndSettle();
    expect(find.text('ENPH · pourquoi il est retenu'), findsOneWidget);
    expect(find.text('RSI14 ≥ 50'), findsOneWidget);
    expect(find.text('+22${Fr.nbsp}%'), findsOneWidget); // RS25 in the list, in points of %
    expect(find.text('8${Fr.nbsp}séances'), findsOneWidget);
    expect(find.text('✓ VRAI'), findsNWidgets(9));
  });

  testWidgets('moves between sessions through the URL', (tester) async {
    await pumpApp(tester, location: '/market?date=2026-12-07');
    expect(find.text('Séance du lundi 7 décembre 2026'), findsOneWidget);
    expect(
      tester
          .widget<OutlinedButton>(find.widgetWithText(OutlinedButton, '‹ Séance précédente'))
          .onPressed,
      isNull,
    );
    expect(find.text('! Défavorable (≥ 5)'), findsOneWidget);
    await tester.tap(find.text('Séance suivante ›'));
    await tester.pumpAndSettle();
    expect(find.text('Séance du mardi 8 décembre 2026'), findsOneWidget);
  });

  testWidgets('stacks on a phone without overflow', (tester) async {
    await pumpApp(tester, size: phone, location: '/market');
    expect(find.text('Séance du vendredi 11 décembre 2026'), findsOneWidget);
    await _scrollTo(tester, find.text('APP · pourquoi il est retenu'));
    expect(tester.takeException(), isNull);
  });
}
