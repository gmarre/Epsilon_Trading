import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/features/laboratory/presentation/answer_row.dart';
import 'package:noam_app/features/laboratory/presentation/correlation_heatmap.dart';
import 'package:noam_app/features/laboratory/presentation/day_chart.dart';
import 'package:noam_app/features/laboratory/presentation/month_bars.dart';
import 'package:noam_app/features/laboratory/presentation/setup_chart.dart';
import 'package:noam_app/features/laboratory/presentation/setup_details.dart';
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

/// The fixtures with three times the charts of each review: several pages of them, as in the
/// real sessions.
class _LongReviews extends CachingAssetBundle {
  @override
  Future<ByteData> load(String key) async {
    final data = await rootBundle.load(key);
    if (!key.contains('/lab/review/')) return data;
    final json = jsonDecode(utf8.decode(data.buffer.asUint8List())) as Map<String, Object?>;
    final items = json['items']! as List<Object?>;
    json['items'] = [
      for (var i = 0; i < 3; i++)
        for (final x in items.cast<Map<String, Object?>>())
          {...x, 'instrument_id': '${x['instrument_id']}:$i'},
    ];
    return ByteData.sublistView(utf8.encode(jsonEncode(json)));
  }
}

void main() {
  group('explorer of the measures', () {
    testWidgets('a measure by decile, then one year and one size', (tester) async {
      await pumpApp(tester, location: '/labo/mesures', size: _tall);
      expect(find.text('Largeur du canal, 10 séances'), findsOneWidget);
      expect(find.text('Espérance par décile, en R'), findsOneWidget);
      expect(find.text('Taux de réussite'), findsWidgets);
      expect(find.text('Nombre de trades'), findsOneWidget);
      expect(find.text('sur 1 545 candidats'), findsOneWidget);
      expect(find.text('Écartés de ces résultats'), findsOneWidget);
      expect(find.textContaining('HR-03 ou HR-04, '), findsOneWidget);
      expect(find.textContaining('fabriqués'), findsOneWidget);

      await _choose(tester, 'Année', '2021');
      expect(find.text('sur 1 545 candidats'), findsNothing);
      await _choose(tester, 'SA à D−1', '×1');
      expect(find.text('2021'), findsWidgets);
      expect(tester.takeException(), isNull);
    });

    testWidgets('the trades marked D63 count until the box is ticked', (tester) async {
      await pumpApp(tester, location: '/labo/mesures', size: _tall);
      expect(find.textContaining('(barre corrigée ou exemptée) comptent.'), findsOneWidget);
      await tester.tap(find.text('Exclure les trades marqués D63'));
      await tester.pumpAndSettle();
      expect(find.textContaining('sont exclus à votre demande'), findsOneWidget);
      // The other filters keep the choice; the accepted signal alone drops the hard rules.
      await _choose(tester, 'Signal', 'premier, sans filtre');
      expect(find.textContaining('sont exclus à votre demande'), findsOneWidget);
      expect(find.textContaining('HR-03 ou HR-04, '), findsNothing);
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
      expect(find.text('vendredi 22 avril 2022'), findsOneWidget);
      expect(find.byType(DayChart), findsOneWidget);
      expect(find.text('ENT-002 · RVOL du jour selon l\'heure'), findsOneWidget);
      expect(find.textContaining('Trade simulé : '), findsOneWidget);
      expect(find.byType(ReplayView), findsOneWidget);
    });

    testWidgets('a day without drawn bars, and a session out of the training', (tester) async {
      await pumpApp(tester, location: '/labo/titre?date=2022-04-22&pivot=pivot3', size: _tall);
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

    testWidgets('pivot, measures and verdicts wait for the answer', (tester) async {
      await pumpApp(tester, location: '/labo/revue', size: const Size(1440, 4000));
      Iterable<SetupChartView> lined() => tester
          .widgetList<SetupChartView>(find.byType(SetupChartView))
          .where((x) => x.levels.isNotEmpty || x.lines.isNotEmpty);
      expect(find.byType(SetupDetails), findsNothing);
      expect(find.textContaining('Droite, impulsion'), findsNothing);
      expect(lined(), isEmpty);
      final reminders = find.text(DrawFirstHint.text).evaluate().length;
      expect(reminders, greaterThan(0));

      await tester.tap(find.textContaining('Non  2').first);
      await tester.pumpAndSettle();
      expect(find.text(DrawFirstHint.text), findsNWidgets(reminders - 1));
      expect(find.byType(SetupDetails), findsOneWidget);
      expect(find.text('Largeur du canal, ADR'), findsOneWidget);
      expect(find.text('Base de la V2'), findsOneWidget);
      expect(find.text('Version 0.7.1'), findsOneWidget);
      expect(lined().single.levels, hasLength(4));
      expect(lined().single.lines, hasLength(3)); // impulsion 5 and 10, v1
      expect(find.text('pas à l\'aveugle'), findsNothing);

      // Taken back, the details are hidden but were seen: the next answer is not blind.
      await tester.tap(find.textContaining('Non  2').first);
      await tester.pumpAndSettle();
      expect(find.byType(SetupDetails), findsNothing);
      await tester.tap(find.textContaining('Oui  1').first);
      await tester.pumpAndSettle();
      expect(find.text('pas à l\'aveugle'), findsOneWidget);
    });

    testWidgets('only the sessions of the engine can be labelled', (tester) async {
      await pumpApp(tester, location: '/labo/revue?date=2022-11-14', size: _tall);
      expect(find.textContaining('2018 · à faire'), findsOneWidget);
    });

    testWidgets('a finished session leads to the next one', (tester) async {
      await pumpApp(tester, location: '/labo/revue', size: _tall);
      for (var i = 0; i < 9; i++) {
        await _keyAt(tester, PhysicalKeyboardKey.digit2, LogicalKeyboardKey.digit2);
        await tester.pumpAndSettle();
      }
      expect(find.text('Séance terminée : 0 oui, 9 non, 0 bof.'), findsOneWidget);
      await tester.ensureVisible(find.textContaining('Passer au '));
      await tester.tap(find.textContaining('Passer au '));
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

    testWidgets('a trade left out is listed, marked', (tester) async {
      await pumpApp(tester, location: '/labo/regime', size: _tall);
      expect(find.textContaining('Résultat barré : écarté de l\'espérance'), findsOneWidget);
      expect(find.textContaining('HR-03'), findsWidgets);
      expect(find.textContaining(' trades écartés. '), findsOneWidget);
    });

    testWidgets('a trade leads to its day', (tester) async {
      await pumpApp(tester, location: '/labo/regime?mois=2022-04', size: _tall);
      await tester.tap(find.text('22/04/2022').first);
      await tester.pumpAndSettle();
      expect(find.text('Titre × jour'), findsWidgets);
      expect(find.byType(DayChart), findsOneWidget);
    });
  });

  testWidgets('a review of several pages fits a phone', (tester) async {
    final api = FixtureNoamApi(bundle: _LongReviews());
    await pumpApp(tester, location: '/labo/revue', size: phone, api: api);
    await tester.scrollUntilVisible(
      find.text('Page suivante'),
      900,
      scrollable: find.byType(Scrollable).first,
    );
    expect(tester.takeException(), isNull);
  });

  for (final page in ['mesures', 'titre', 'revue', 'regime', 'cassures']) {
    testWidgets('/labo/$page is usable on a phone', (tester) async {
      await pumpApp(tester, location: '/labo/$page', size: phone);
      expect(tester.takeException(), isNull);
    });
  }
}
