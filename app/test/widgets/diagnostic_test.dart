import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/features/diagnostic/data/diagnostic_providers.dart';
import 'package:noam_app/features/diagnostic/presentation/diagnostic_page.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../helpers/pump_app.dart';

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the training run is diagnosed by default, in four sections', (tester) async {
    await pumpApp(tester, location: '/diagnostic');
    expect(find.text('Diagnostic du run #125'), findsOneWidget);
    expect(find.textContaining('le test et la validation ne sont jamais lus ici'), findsOneWidget);
    expect(find.textContaining('Données d\'illustration'), findsOneWidget);
    for (final title in [
      '1. Comment on perd',
      'MAE et MFE',
      '2. Conditions qui reviennent dans les pertes',
      '3. Trades manqués : ce qu\'ont fait les signaux écartés',
      '4. Voisinage des réglages',
      'Propositions à valider',
    ]) {
      expect(find.text(title), findsOneWidget, reason: title);
    }
    expect(find.text('Ouverture sous le stop (gap)'), findsOneWidget);
    expect(find.byType(SfCartesianChart), findsOneWidget);
    // garde-fous visibles : conditions testées et attendu par hasard
    expect(
      find.textContaining('Catalogue des conditions v1 : 24 conditions simples testées'),
      findsOneWidget,
    );
    expect(find.textContaining('environ 1,2 sembleraient significatives'), findsOneWidget);
  });

  testWidgets('a condition that misses a guard is not proposed, and says why', (tester) async {
    await pumpApp(tester, location: '/diagnostic');
    // two conditions pass the guards of D65
    expect(find.text('Proposer une variante'), findsNWidgets(2));
    expect(find.textContaining('Instable : même signe 3 années sur 5'), findsWidgets);
    expect(find.text('Pas d\'explication de trading écrite'), findsOneWidget);
    expect(find.textContaining('Trop peu de trades (9, minimum 30)'), findsOneWidget);
    // hard rules are measured, never proposed
    expect(find.textContaining('jamais assouplie ici'), findsNWidgets(2));
    expect(find.textContaining('HR-01'), findsOneWidget);
  });

  testWidgets('proposals are chosen from the sections and count as trials', (tester) async {
    await pumpApp(tester, location: '/diagnostic');
    expect(find.text('Essais de la famille : 4 / 20'), findsOneWidget);
    final launch = find.widgetWithText(FilledButton, 'Créer la variante et la lancer sur le test');
    expect(tester.widget<FilledButton>(launch).onPressed, isNull);

    await _tap(tester, find.text('Proposer une variante').first);
    expect(find.text('Proposée'), findsOneWidget);
    expect(find.textContaining('après ce lancement : 5 / 20'), findsOneWidget);

    // the neighbour cell and the phantom row share the same proposal
    await _tap(tester, find.text('+0,43 · 394')); // base 4 × ADR20, EXT50 < 5
    expect(find.text('Proposée'), findsNWidgets(2));
    expect(find.textContaining('après ce lancement : 6 / 20'), findsOneWidget);
    final checked = tester
        .widgetList<CheckboxListTile>(find.byType(CheckboxListTile))
        .where((t) => t.value ?? false);
    expect(checked, hasLength(2));

    await _tap(tester, find.text('Créer les 2 variantes et les lancer sur le test'));
    expect(find.textContaining('4 → 6 sur 20'), findsOneWidget);
    await tester.tap(find.text('Créer et lancer'));
    await tester.pumpAndSettle();
    expect(find.text('Variantes lancées'), findsOneWidget);
    expect(find.text('Essais de la famille : 6 / 20'), findsOneWidget);
    expect(find.textContaining('noam_breakout_long_d125_1 · run #'), findsOneWidget);
    expect(find.text('Voir le run'), findsNWidgets(2));
    // the simulated jobs run to their end
    await tester.pump(const Duration(seconds: 30));
    await tester.pumpAndSettle();
    expect(find.text('Terminé'), findsNWidgets(2));
  });

  testWidgets('a run without a diagnostic says so; the run page links to it', (tester) async {
    await pumpApp(tester, location: '/runs/128/diagnostic');
    expect(find.textContaining('Pas de diagnostic pour le run #128'), findsOneWidget);

    await pumpApp(tester, location: '/runs/125');
    await _tap(tester, find.widgetWithText(OutlinedButton, 'Diagnostic'));
    expect(find.text('Diagnostic du run #125'), findsOneWidget);
  });

  test('the default run is the latest succeeded one on the training only', () async {
    final runs = await FixtureNoamApi().listRuns();
    expect(defaultDiagnosedRun(runs), '125');
    expect(defaultDiagnosedRun(const []), isNull);
  });

  test('neighbourhood spread: one step on one parameter', () async {
    final d = await FixtureNoamApi().getRunDiagnostic('125');
    final s = neighbourSpread(d.neighbourhood.single)!;
    expect(s.minR, closeTo(-0.09, 1e-9));
    expect(s.maxR, closeTo(0.02, 1e-9));
    expect(s.minTrades, closeTo(-0.2, 0.01));
    expect(s.maxTrades, greaterThan(0));
    final empty = NeighbourGrid(axes: const [], cells: const []);
    expect(neighbourSpread(empty), isNull);
  });

  test('variants beyond the trial budget are refused', () async {
    final api = FixtureNoamApi();
    final d = await api.getRunDiagnostic('125');
    expect(d.trials.used, 4);
    final launched = await api.launchDiagnosticVariants('125', ['late_entry']);
    expect(launched.trials.used, 5);
    expect(launched.variants.single.strategyId, 'noam_breakout_long_d125_1');
    await expectLater(
      api.launchDiagnosticVariants('125', const []),
      throwsA(isA<RefusedException>()),
    );
    await expectLater(
      api.launchDiagnosticVariants('125', ['nope']),
      throwsA(isA<NotFoundException>()),
    );
  });
}
