import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/core/format/fr_format.dart';
import 'package:noam_app/core/widgets/data_grid.dart';
import 'package:noam_app/features/verdict/data/verdict_providers.dart';
import 'package:noam_app/features/verdict/domain/verdict_format.dart';
import 'package:noam_app/features/verdict/presentation/random_entry_chart.dart';

import '../helpers/pump_app.dart';

const _s = Fr.nbsp;

VerdictCriterion _criterion(
  String key, {
  VerdictStatus status = VerdictStatus.met,
  String operator = '>',
  double threshold = 0,
  CriterionUnit unit = CriterionUnit.r,
}) => VerdictCriterion(
  id: 1,
  key: key,
  label: key,
  unit: unit,
  operator: operator,
  threshold: threshold,
  value: 1,
  status: status,
);

void main() {
  testWidgets('the ten criteria, one per row; one missed is enough to fail', (tester) async {
    await pumpApp(tester, location: '/verdict');
    expect(find.text('Verdict du run #125'), findsOneWidget);
    expect(find.textContaining('ce n\'est pas le verdict de la stratégie'), findsOneWidget);
    expect(find.text('Verdict global : non rempli'), findsOneWidget);
    expect(find.text('8 critères remplis sur 10.'), findsOneWidget);
    expect(find.text('Non rempli : Part des tirages au hasard battus.'), findsOneWidget);
    expect(find.text('Pas encore évalué : Espérance sur la période de test.'), findsOneWidget);

    final v = await FixtureNoamApi().getRunVerdict('125');
    expect(v.criteria.map((c) => c.key), verdictCriteria);
    // the first table is the one of the criteria
    Finder cell(String text) =>
        find.descendant(of: find.byType(DataGrid).first, matching: find.text(text));
    for (final c in v.criteria) {
      expect(cell('${c.id}'), findsOneWidget, reason: c.key);
      expect(cell(c.label), findsOneWidget, reason: c.key);
      expect(cell(criterionThreshold(c)), findsWidgets, reason: c.key);
    }
    expect(find.text('Rempli'), findsNWidgets(8));
    expect(find.text('Non rempli'), findsOneWidget);
    expect(find.text('Non évalué'), findsOneWidget);
  });

  testWidgets('random entries, sensitivity and trials', (tester) async {
    await pumpApp(tester, location: '/verdict');
    expect(find.text('Entrée au hasard : 200 tirages'), findsOneWidget);
    expect(find.byType(RandomEntryChart), findsOneWidget);
    expect(
      find.textContaining('mieux que 178 tirages sur 200 (${Fr.percent(0.89, decimals: 0)})'),
      findsOneWidget,
    );
    expect(find.textContaining('Pour information, hors critère'), findsOneWidget);

    for (final label in ['Référence', 'Coûts ×${_s}2', 'Coûts ×${_s}3', 'Sans top 5']) {
      expect(find.text(label), findsOneWidget, reason: label);
    }
    expect(find.textContaining('mêmes trades et coûts recalculés'), findsOneWidget);
    expect(find.text('Plus longue période sous l\'eau'), findsOneWidget);
    expect(find.textContaining('205 jours'), findsOneWidget);

    // the highest trial number of the family, the limit of the strategy file
    expect(find.text('Essais de la famille'), findsOneWidget);
    expect(find.text('4 / 20'), findsOneWidget);
  });

  testWidgets('a run that touches the test has no verdict: why, and no button', (tester) async {
    await pumpApp(tester, location: '/runs/128/verdict');
    expect(find.textContaining('Pas de verdict pour le run #128'), findsOneWidget);
    expect(find.textContaining('sur l\'entraînement seulement'), findsOneWidget);
    expect(find.text('Autre run'), findsOneWidget);

    await pumpApp(tester, location: '/runs/128');
    expect(find.widgetWithText(OutlinedButton, 'Verdict'), findsNothing);
  });

  testWidgets('the results link to the verdict, and back', (tester) async {
    await pumpApp(tester, location: '/runs/125');
    final button = find.widgetWithText(OutlinedButton, 'Verdict');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.text('Verdict du run #125'), findsOneWidget);
    await tester.tap(find.text('Voir les résultats'));
    await tester.pumpAndSettle();
    expect(find.text('Verdict du run #125'), findsNothing);
    expect(find.widgetWithText(OutlinedButton, 'Verdict'), findsOneWidget);
  });

  testWidgets('stacks on a phone without overflow', (tester) async {
    await pumpApp(tester, size: phone, location: '/verdict');
    expect(find.text('Verdict global : non rempli'), findsOneWidget);
    expect(find.byType(RandomEntryChart), findsOneWidget);
    // measure, threshold and state of each criterion, without scrolling sideways
    expect(find.text('+0,44${_s}R · seuil >${_s}0,15${_s}R'), findsOneWidget);
    expect(find.text('Rempli'), findsNWidgets(8));
    for (final state in [
      ...find.text('Rempli').evaluate(),
      ...find.text('Non rempli').evaluate(),
    ]) {
      final box = tester.getRect(find.byElementPredicate((e) => e == state));
      expect(box.right, lessThan(phone.width));
    }
    expect(tester.takeException(), isNull);
  });

  group('outcome', () {
    final all = [for (final id in verdictCriteria) _criterion(id)];

    test('met only when the ten criteria are met', () {
      expect(VerdictStatus.overall(all), VerdictStatus.met);
      for (var i = 0; i < all.length; i++) {
        final missed = [...all]..[i] = _criterion(verdictCriteria[i], status: VerdictStatus.notMet);
        expect(VerdictStatus.overall(missed), VerdictStatus.notMet);
      }
    });

    test('a criterion not measured, or absent, never gives a met verdict', () {
      final unknown = [...all]
        ..last = _criterion(verdictCriteria.last, status: VerdictStatus.notEvaluated);
      expect(VerdictStatus.overall(unknown), VerdictStatus.notEvaluated);
      expect(VerdictStatus.overall(all.sublist(1)), VerdictStatus.notEvaluated);
      expect(VerdictStatus.overall(const <VerdictCriterion>[]), VerdictStatus.notEvaluated);
      // the same criterion twice does not replace a missing one
      expect(VerdictStatus.overall([...all.sublist(1), all.last]), VerdictStatus.notEvaluated);
    });

    test('a missed criterion wins over one not measured', () {
      final mixed = [...all]
        ..first = _criterion(verdictCriteria.first, status: VerdictStatus.notMet)
        ..last = _criterion(verdictCriteria.last, status: VerdictStatus.notEvaluated);
      expect(VerdictStatus.overall(mixed), VerdictStatus.notMet);
    });
  });

  test('thresholds read as conditions', () {
    String threshold(String operator, double value, CriterionUnit unit) =>
        criterionThreshold(_criterion('x', operator: operator, threshold: value, unit: unit));
    expect(threshold('>=', 100, CriterionUnit.trades), '≥${_s}100');
    expect(threshold('>', 0.15, CriterionUnit.r), '>${_s}0,15${_s}R');
    expect(threshold('>=', 1.3, CriterionUnit.ratio), '≥${_s}1,3');
    expect(threshold('<=', 0.27, CriterionUnit.fraction), '≤${_s}27$_s%');
    expect(threshold('<=', 12, CriterionUnit.months), '≤${_s}12${_s}mois');
  });

  group('histogram', () {
    test('every draw is in one bin', () async {
      final r = (await FixtureNoamApi().getRunVerdict('125')).randomOpen;
      final bins = histogramBins(r.expectancies);
      expect(bins.fold(0, (n, b) => n + b.count), r.draws);
      for (final (i, b) in bins.indexed.skip(1)) {
        expect(b.from, closeTo(bins[i - 1].to, 1e-9));
      }
    });

    test('bins are aligned, a limit goes up, a gap stays visible', () {
      final bins = histogramBins([-0.01, 0.15, 0.16]);
      expect(bins.map((b) => b.count), [1, 0, 0, 0, 2]);
      expect(bins.first.from, closeTo(-0.05, 1e-9));
      expect(histogramBins(const []), isEmpty);
    });
  });

  test('the statuses and the outcome of the fixture agree with its figures', () async {
    final v = await FixtureNoamApi().getRunVerdict('125');
    for (final draws in [v.randomOpen, v.firstTrigger]) {
      expect(
        draws.expectancies.where((e) => e < v.expectancyR).length / draws.draws,
        closeTo(draws.beaten!, 1e-9),
      );
    }
    for (final c in v.criteria) {
      final met = switch ((c.value, c.operator)) {
        (null, _) => null,
        (final x?, '>=') => x >= c.threshold,
        (final x?, '>') => x > c.threshold,
        (final x?, _) => x <= c.threshold,
      };
      final expected = switch (met) {
        true => VerdictStatus.met,
        false => VerdictStatus.notMet,
        null => VerdictStatus.notEvaluated,
      };
      expect(c.status, expected, reason: c.key);
    }
    // the screen derives the overall state: the same as the one of the backend
    final json = jsonDecode(
      File('assets/fixtures/api/runs/125.verdict.json').readAsStringSync(),
    ) as Map<String, Object?>;
    expect(v.outcome, VerdictStatus.parse(json['outcome']));
  });

  test('only a finished run on the training, at normal costs, can be judged', () async {
    final api = FixtureNoamApi();
    final runs = await api.listRuns();
    expect(runs.where(canHaveVerdict).map((r) => r.id), ['125']);
    expect(defaultVerdictRun(runs), '125');
    expect(defaultVerdictRun(const []), isNull);
    await expectLater(api.getRunVerdict('128'), throwsA(isA<NotFoundException>()));
  });
}
