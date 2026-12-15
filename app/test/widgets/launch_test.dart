import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/app.dart';
import 'package:noam_app/core/api/api_providers.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/format/fr_format.dart';
import 'package:noam_app/core/routing/router.dart';
import 'package:noam_app/core/settings/settings_store.dart';
import 'package:noam_app/core/widgets/progress_line.dart';
import 'package:noam_app/features/runs/presentation/launch_page.dart';

import '../helpers/pump_app.dart';

final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

Future<void> _pumpLaunch(
  WidgetTester tester, {
  String location = '/runs/new',
  SettingsStore? settings,
}) async {
  tester.view
    ..physicalSize = desktop
    ..devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final router = buildRouter(initialLocation: location);
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        noamApiProvider.overrideWithValue(
          FixtureNoamApi(jobTick: const Duration(milliseconds: 100)),
        ),
        routerProvider.overrideWithValue(router),
        settingsStoreProvider.overrideWithValue(settings ?? MemorySettingsStore()),
      ],
      child: const NoamApp(),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('defaults: reference capital (D76), periods of the strategy file (D62)', (
    tester,
  ) async {
    await _pumpLaunch(tester);
    expect(find.text('Nouveau backtest'), findsOneWidget);
    expect(
      tester.widget<TextField>(find.byKey(const ValueKey('capital'))).controller!.text,
      '28${Fr.thinNbsp}000',
    );
    expect(find.text('01/01/2018'), findsOneWidget);
    expect(find.text('31/12/2026'), findsOneWidget);
    expect(
      find.text('Échauffement : 252 séances avant le 01/01/2018, non mesurées.'),
      findsOneWidget,
    );
    expect(
      find.text('Ce run comptera comme l\'essai n° 5 sur 20 de la famille (D62).'),
      findsOneWidget,
    );

    await tester.tap(find.text('Entraînement seul'));
    await tester.pumpAndSettle();
    expect(find.text('Entraînement libre : le compteur d\'essais n\'avance pas.'), findsOneWidget);
  });

  testWidgets('unlocking the validation warns, overlapping periods block', (tester) async {
    await _pumpLaunch(tester);
    await tester.tap(
      find.text('Jouer aussi la validation (une seule fois par version, journalisé)'),
    );
    await tester.pumpAndSettle();
    expect(find.textContaining('--unlock-validation'), findsOneWidget);

    final testFrom = find.descendant(
      of: find.byKey(const ValueKey('period-1-from')),
      matching: find.byType(TextField),
    );
    await tester.enterText(testFrom, '01/06/2022');
    await tester.pumpAndSettle();
    expect(
      find.text(
        'Périodes : entraînement, test et validation doivent se suivre sans se chevaucher.',
      ),
      findsOneWidget,
    );
    final launch = find.widgetWithText(FilledButton, 'Lancer le backtest');
    expect(tester.widget<FilledButton>(launch).onPressed, isNull);
  });

  testWidgets('a launched run shows its simulated progress to the end', (tester) async {
    await _pumpLaunch(tester);
    await tester.ensureVisible(find.text('Lancer le backtest'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Lancer le backtest'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Run #130 en cours'), findsOneWidget);
    await tester.pump(const Duration(seconds: 2));
    expect(find.byType(ProgressLine), findsOneWidget);
    expect(find.text('Passe A · entonnoir daily'), findsOneWidget);
    expect(find.text('Trades simulés'), findsOneWidget);

    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(find.text('Run #130 terminé'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('Voir un run d\'illustration (#128)'),
      300,
      scrollable: _page.first,
    );
    expect(find.textContaining('passe C terminée, run enregistré'), findsOneWidget);
  });

  testWidgets('a run can be cancelled', (tester) async {
    await _pumpLaunch(tester);
    await tester.ensureVisible(find.text('Lancer le backtest'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Lancer le backtest'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.text('Annuler le run'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(find.text('Run #130 annulé'), findsOneWidget);
  });

  testWidgets('the capital in euros at the typed rate, remembered (D19)', (tester) async {
    final settings = MemorySettingsStore();
    await _pumpLaunch(tester, settings: settings);
    expect(find.text('Saisir le taux EUR/USD pour voir l\'équivalent en euros.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('eur_usd')), '1,12');
    await tester.pumpAndSettle();
    expect(find.textContaining('≈ 25${Fr.thinNbsp}000${Fr.nbsp}€ au taux saisi'), findsOneWidget);
    expect(settings.read(eurUsdRateKey), '1,12');
  });

  testWidgets('costs: the commissions of the strategy file, IBKR Fixed (D76)', (tester) async {
    await _pumpLaunch(tester);
    expect(
      find.textContaining(
        'IBKR Fixed : 0,005${Fr.nbsp}\$/action, min. 1${Fr.nbsp}\$, max. 1${Fr.nbsp}%, plus frais '
        'SEC et FINRA sur les ventes ; slippage selon la liquidité',
      ),
      findsOneWidget,
    );
  });

  test('commission labels: IBKR Fixed and per order', () {
    expect(commissionLabel({'model': 'per_order', 'usd': 1.5}), '1,5${Fr.nbsp}\$/ordre');
    expect(
      commissionLabel({'model': 'ibkr_fixed', 'per_share_usd': 0.005, 'max_pct_of_value': null}),
      'IBKR Fixed : 0,005${Fr.nbsp}\$/action, min. 1${Fr.nbsp}\$',
    );
  });

  testWidgets('« Relancer avec coûts ×2 » preselects the stress costs', (tester) async {
    await _pumpLaunch(tester, location: '/runs/new?strategy=noam_breakout_long&costs=2');
    expect(find.text('Stress ×2'), findsOneWidget);
  });

  testWidgets('usable on a phone', (tester) async {
    await pumpApp(tester, size: phone, location: '/runs/new');
    expect(tester.takeException(), isNull);
    await tester.scrollUntilVisible(find.text('Lancer le backtest'), 300, scrollable: _page.first);
    expect(tester.takeException(), isNull);
  });
}
