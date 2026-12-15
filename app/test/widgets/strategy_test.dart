import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/app.dart';
import 'package:noam_app/core/api/api_providers.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/download/file_saver.dart';
import 'package:noam_app/core/routing/router.dart';
import 'package:noam_app/core/settings/settings_store.dart';

import '../helpers/pump_app.dart';

final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

class _FakeSaver implements FileSaver {
  final saved = <String, String>{};

  @override
  Future<String> saveText(String fileName, String text, {String mimeType = 'text/plain'}) async {
    saved[fileName] = text;
    return '$fileName téléchargé.';
  }
}

Finder _field(String path) => find.byKey(ValueKey('field:$path'));

Future<void> _pumpStrategy(WidgetTester tester, {required FileSaver saver}) async {
  tester.view
    ..physicalSize = desktop
    ..devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final router = buildRouter(initialLocation: '/strategies/noam_breakout_long');
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        noamApiProvider.overrideWithValue(FixtureNoamApi()),
        routerProvider.overrideWithValue(router),
        settingsStoreProvider.overrideWithValue(MemorySettingsStore()),
        fileSaverProvider.overrideWithValue(saver),
      ],
      child: const NoamApp(),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _openSection(WidgetTester tester, String title) async {
  final button = find.descendant(
    of: find.ancestor(of: find.text(title), matching: find.byType(Container)).first,
    matching: find.text('Régler'),
  );
  await tester.scrollUntilVisible(button, 300, scrollable: _page.first);
  await tester.tap(button);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the list shows the strategies of strategies/, drafts left out', (tester) async {
    await pumpApp(tester, location: '/strategies');
    expect(find.text('NOAM — Breakout momentum long'), findsOneWidget);
    expect(find.text('strategies/noam_breakout_long/strategy.yaml'), findsOneWidget);
    expect(find.textContaining('qqq'), findsNothing);

    await tester.tap(find.text('NOAM — Breakout momentum long'));
    await tester.pumpAndSettle();
    expect(find.text('Réglages'), findsOneWidget);
  });

  testWidgets('every section of the format, the funnel unfolded', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    for (final title in ['Description', 'Univers', 'Santé du marché', 'Entonnoir', 'Entrée']) {
      expect(find.text(title), findsWidgets);
    }
    expect(find.text('Aucun changement : le YAML est celui du fichier.'), findsOneWidget);
    expect(find.text('Conforme au schéma du format'), findsOneWidget);
    expect(find.text('Les périodes se suivent sans se chevaucher'), findsOneWidget);
    expect(find.text('Essais restants avant la limite : 16 sur 20'), findsOneWidget);
    // The funnel's stages, generated from the schema.
    expect(find.textContaining('scans'), findsWidgets);
  });

  testWidgets('a changed setting: marked, diffed, versioned, downloaded, undone', (tester) async {
    final saver = _FakeSaver();
    await _pumpStrategy(tester, saver: saver);
    await _openSection(tester, 'Santé du marché');

    final vix = _field('regime.params.vix_max');
    await tester.scrollUntilVisible(vix, 300, scrollable: _page.first);
    await tester.enterText(vix, '25');
    await tester.pumpAndSettle();

    expect(find.textContaining('1 paramètre modifié', findRichText: true), findsOneWidget);
    expect(find.text('était : 20'), findsOneWidget);
    expect(find.text('Enregistrer en v0.6.0'), findsOneWidget);
    expect(
      find.text('NOAM — Breakout momentum long v0.5.0 → v0.6.0', findRichText: true),
      findsOneWidget,
    );
    expect(find.textContaining('+   params: { vix_max: 25'), findsOneWidget);
    expect(find.textContaining('−   params: { vix_max: 20'), findsOneWidget);

    await tester.ensureVisible(find.text('Télécharger le YAML'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Télécharger le YAML'));
    await tester.pumpAndSettle();
    final yaml = saver.saved['noam_breakout_long-v0.6.0.strategy.yaml']!;
    expect(yaml, contains('version: 0.6.0'));
    expect(yaml, contains('vix_max: 25'));
    expect(find.text('noam_breakout_long-v0.6.0.strategy.yaml téléchargé.'), findsOneWidget);

    await tester.ensureVisible(find.text('Annuler les modifications'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Annuler les modifications'));
    await tester.pumpAndSettle();
    expect(find.textContaining('1 paramètre modifié', findRichText: true), findsNothing);
    expect(tester.widget<TextField>(vix).controller!.text, '20');
  });

  testWidgets('an out-of-bounds value is refused by the schema', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    await _openSection(tester, 'Risque et taille');
    final base = _field('risk.sizing.base_pct');
    await tester.scrollUntilVisible(base, 300, scrollable: _page.first);
    await tester.enterText(base, '0');
    await tester.pumpAndSettle();
    expect(find.text('doit être > 0'), findsWidgets);
    expect(find.text('1 problème à corriger dans les réglages'), findsOneWidget);

    await tester.enterText(base, 'abc');
    await tester.pumpAndSettle();
    expect(find.text('nombre attendu'), findsOneWidget);
  });

  testWidgets('changing family warns that it makes a new strategy (D72)', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    await _openSection(tester, 'Description');
    final family = _field('meta.family');
    await tester.scrollUntilVisible(family, 300, scrollable: _page.first);
    expect(tester.widget<TextField>(family).controller!.text, 'noam_breakout_long');
    await tester.enterText(family, 'autre_hypothese');
    await tester.pumpAndSettle();
    expect(find.textContaining('Changer de famille'), findsOneWidget);
    expect(find.textContaining('nouvel identifiant et README'), findsOneWidget);
  });

  testWidgets('overlapping periods are flagged', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    await _openSection(tester, 'Protocole de recherche');
    final from = _field('research.periods.test.from');
    await tester.scrollUntilVisible(from, 300, scrollable: _page.first);
    expect(tester.widget<TextField>(from).controller!.text, '01/01/2023');
    await tester.enterText(from, '01/06/2022');
    await tester.pumpAndSettle();
    expect(
      find.text(
        'Les périodes doivent se suivre sans se chevaucher : entraînement, test, validation',
      ),
      findsOneWidget,
    );
  });

  testWidgets('the YAML tab shows the generated file and the original one', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    await tester.tap(find.text('YAML complet'));
    await tester.pumpAndSettle();
    expect(find.textContaining('timeframes: { selection: 1d'), findsOneWidget);
    await tester.tap(find.text('Fichier d\'origine'));
    await tester.pumpAndSettle();
    expect(find.textContaining('# NOAM — breakout momentum long'), findsOneWidget);
  });

  testWidgets('the runs tab lists the runs of the strategy', (tester) async {
    await _pumpStrategy(tester, saver: _FakeSaver());
    await tester.tap(find.text('Runs (6)'));
    await tester.pumpAndSettle();
    expect(find.text('#128'), findsOneWidget);
  });

  testWidgets('usable on a phone', (tester) async {
    await pumpApp(tester, size: phone, location: '/strategies/noam_breakout_long');
    expect(tester.takeException(), isNull);
    await tester.scrollUntilVisible(find.text('Garde-fous'), 400, scrollable: _page.first);
    expect(tester.takeException(), isNull);
  });
}
