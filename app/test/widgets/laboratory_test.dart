import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/features/laboratory/presentation/correlation_heatmap.dart';
import 'package:noam_app/features/laboratory/presentation/day_chart.dart';
import 'package:noam_app/features/laboratory/presentation/month_bars.dart';
import 'package:noam_app/features/laboratory/presentation/setup_chart.dart';
import 'package:noam_app/features/replay/presentation/replay_view.dart';

import '../helpers/pump_app.dart';

const _tall = Size(1440, 3200);

Future<void> _choose(WidgetTester tester, String field, String item) async {
  await tester.tap(find.widgetWithText(InputDecorator, field).first);
  await tester.pumpAndSettle();
  await tester.tap(find.text(item).last);
  await tester.pumpAndSettle();
}

/// A key by its position. On a French keyboard the 1 key gives « & », which the simulator does
/// not know: any other character stands for it.
Future<void> _keyAt(WidgetTester tester, PhysicalKeyboardKey key, LogicalKeyboardKey logical) =>
    tester.sendKeyEvent(logical, physicalKey: key);

void main() {
  group('explorer of the measures', () {
    testWidgets('a measure by decile, then one year and one size', (tester) async {
      await pumpApp(tester, location: '/labo/mesures', size: _tall);
      expect(find.text('Largeur du canal, 10 séances'), findsOneWidget);
      expect(find.text('Espérance par décile, en R'), findsOneWidget);
      expect(find.text('Taux de réussite'), findsWidgets);
      expect(find.text('Nombre de trades'), findsOneWidget);
      expect(find.text('sur 1 845 candidats'), findsOneWidget);
      expect(find.textContaining('fabriqués'), findsOneWidget);

      await _choose(tester, 'Année', '2021');
      expect(find.text('sur 1 845 candidats'), findsNothing);
      await _choose(tester, 'SA à D−1', '×1');
      expect(find.text('2021'), findsWidgets);
      expect(tester.takeException(), isNull);
    });

    testWidgets('another base keeps the window; a flag has two bars', (tester) async {
      await pumpApp(tester, location: '/labo/mesures?mesure=chan5_width_adr', size: _tall);
      await _choose(tester, 'Mesure', 'Canal · Pente du canal');
      expect(find.text('Pente du canal, 5 séances'), findsOneWidget);
      await pumpApp(tester, location: '/labo/mesures?mesure=nr7', size: _tall);
      expect(find.text('oui'), findsOneWidget);
      expect(find.text('non'), findsOneWidget);
    });

    testWidgets('a cell of the heat map picks the measure of its row', (tester) async {
      await pumpApp(tester, location: '/labo/mesures', size: _tall);
      final map = find.descendant(
        of: find.byType(CorrelationHeatmap),
        matching: find.byType(GestureDetector),
      );
      // First row, third column: the height of the impulse.
      await tester.tapAt(tester.getTopLeft(map) + const Offset(200 + 45, 18 + 8));
      await tester.pumpAndSettle();
      expect(find.text('Hauteur de l\'impulsion, 10 séances'), findsOneWidget);
    });
  });

  group('stock and day', () {
    testWidgets('the last reviewed session, on a candidate with a trade', (tester) async {
      await pumpApp(tester, location: '/labo/titre', size: _tall);
      expect(find.text('vendredi 18 novembre 2022'), findsOneWidget);
      expect(find.byType(DayChart), findsOneWidget);
      expect(find.text('ENT-002 · RVOL du jour selon l\'heure'), findsOneWidget);
      expect(find.textContaining('Trade simulé : '), findsOneWidget);
      expect(find.byType(ReplayView), findsOneWidget);
    });

    testWidgets('a day without drawn bars, and a session out of the training', (tester) async {
      await pumpApp(tester, location: '/labo/titre?date=2022-11-18&pivot=pivot3', size: _tall);
      expect(find.textContaining('les journées sont dessinées pour'), findsOneWidget);
      await pumpApp(tester, location: '/labo/titre?date=2024-03-01', size: _tall);
      expect(find.textContaining('hors de l\'entraînement'), findsOneWidget);
    });
  });

  group('review of the setups', () {
    testWidgets('labels by keyboard, on an AZERTY layout too', (tester) async {
      await pumpApp(tester, location: '/labo/revue', size: _tall);
      expect(find.byType(SetupChartView), findsNWidgets(9));
      expect(find.text('0 graphiques jugés sur 9'), findsOneWidget);
      // Nothing tells what came next before an answer.
      expect(find.text('Voir ce qui s\'est passé à D'), findsNothing);

      await _keyAt(tester, PhysicalKeyboardKey.digit1, LogicalKeyboardKey.keyA);
      await tester.pumpAndSettle();
      expect(find.text('1 graphiques jugés sur 9 : 1 oui, 0 non, 0 bof'), findsOneWidget);
      expect(find.text('Voir ce qui s\'est passé à D'), findsOneWidget);
      // The next chart is selected: two more answers go to two other charts.
      await _keyAt(tester, PhysicalKeyboardKey.numpad2, LogicalKeyboardKey.numpad2);
      await tester.pumpAndSettle();
      await _keyAt(tester, PhysicalKeyboardKey.digit3, LogicalKeyboardKey.keyB);
      await tester.pumpAndSettle();
      expect(find.text('3 graphiques jugés sur 9 : 1 oui, 1 non, 1 bof'), findsOneWidget);

      await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.backspace);
      await tester.pumpAndSettle();
      expect(find.text('2 graphiques jugés sur 9 : 1 oui, 1 non, 0 bof'), findsOneWidget);
    });

    testWidgets('rules are hidden, and an answer given with them says so', (tester) async {
      await pumpApp(tester, location: '/labo/revue', size: const Size(1440, 4000));
      expect(find.textContaining('Largeur du canal, 10 séances'), findsNothing);
      expect(find.text('Pivot'), findsNothing);
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(find.textContaining('Largeur du canal, 10 séances'), findsNWidgets(9));
      // Hidden again, they were seen all the same.
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      await tester.tap(find.textContaining('Non  2').first);
      await tester.pumpAndSettle();
      expect(find.text('règles vues'), findsOneWidget);
    });

    testWidgets('a finished session leads to the next one', (tester) async {
      await pumpApp(tester, location: '/labo/revue', size: _tall);
      for (var i = 0; i < 9; i++) {
        await _keyAt(tester, PhysicalKeyboardKey.digit2, LogicalKeyboardKey.digit2);
        await tester.pumpAndSettle();
      }
      expect(find.text('Séance terminée : 0 oui, 9 non, 0 bof.'), findsOneWidget);
      await tester.tap(find.text('Passer au 15/11/2022'));
      await tester.pumpAndSettle();
      expect(find.text('0 graphiques jugés sur 9'), findsOneWidget);
    });
  });

  group('regime by month', () {
    testWidgets('a tap on a month filters the trades', (tester) async {
      await pumpApp(tester, location: '/labo/regime', size: _tall);
      expect(find.textContaining('Trades simulés : tout l\'entraînement'), findsOneWidget);
      final plot = find.byType(MonthBars).first;
      final box = tester.getRect(plot);
      await tester.tapAt(Offset(box.left + 4, box.bottom - 20));
      await tester.pumpAndSettle();
      expect(find.textContaining('Trades simulés : 01/2018'), findsOneWidget);
      await tester.tap(find.text('Tout afficher'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Trades simulés : tout l\'entraînement'), findsOneWidget);
    });

    testWidgets('a trade leads to its day', (tester) async {
      await pumpApp(tester, location: '/labo/regime?mois=2022-11', size: _tall);
      await tester.tap(find.text('18/11/2022').first);
      await tester.pumpAndSettle();
      expect(find.text('Titre × jour'), findsWidgets);
      expect(find.byType(DayChart), findsOneWidget);
    });
  });

  for (final page in ['mesures', 'titre', 'revue', 'regime']) {
    testWidgets('/labo/$page is usable on a phone', (tester) async {
      await pumpApp(tester, location: '/labo/$page', size: phone);
      expect(tester.takeException(), isNull);
    });
  }
}
