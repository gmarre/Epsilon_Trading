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

import '../helpers/pump_app.dart';

final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

Future<void> _pumpLaunch(WidgetTester tester, {String location = '/runs/new'}) async {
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
        settingsStoreProvider.overrideWithValue(MemorySettingsStore()),
      ],
      child: const NoamApp(),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('defaults come from the strategy file (D62 periods, capital)', (tester) async {
    await _pumpLaunch(tester);
    expect(find.text('Nouveau backtest'), findsOneWidget);
    expect(
      tester.widget<TextField>(find.byKey(const ValueKey('capital'))).controller!.text,
      '10${Fr.thinNbsp}000',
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
    await tester.tap(find.text('Lancer le backtest'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.text('Annuler le run'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(find.text('Run #130 annulé'), findsOneWidget);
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
