import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/app.dart';
import 'package:noam_app/core/api/api_providers.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/charts/price_chart.dart';
import 'package:noam_app/core/download/file_saver.dart';
import 'package:noam_app/core/format/fr_format.dart';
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

Future<void> _pumpData(WidgetTester tester, {Size size = desktop, FileSaver? saver}) async {
  tester.view
    ..physicalSize = size
    ..devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final router = buildRouter(initialLocation: '/data');
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        noamApiProvider.overrideWithValue(
          FixtureNoamApi(jobTick: const Duration(milliseconds: 50)),
        ),
        routerProvider.overrideWithValue(router),
        settingsStoreProvider.overrideWithValue(MemorySettingsStore()),
        if (saver != null) fileSaverProvider.overrideWithValue(saver),
      ],
      child: const NoamApp(),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _scrollTo(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 300, scrollable: _page.first, maxScrolls: 100);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('state of the data, then NVDA over its last six months', (tester) async {
    await pumpApp(tester, location: '/data');
    expect(
      find.text('Disque N: · dernière mise à jour le 12/12/2026 · données d\'illustration'),
      findsOneWidget,
    );
    expect(find.text('2${Fr.thinNbsp}500'), findsOneWidget);
    expect(find.text('3,53${Fr.nbsp}Md barres'), findsOneWidget);
    expect(find.text('radiés inclus'), findsOneWidget);
    expect(find.text('OK'), findsOneWidget);
    expect(find.text('Fiche NVDA'), findsOneWidget);
    expect(find.text('4:1 (2021) · 10:1 (2024)'), findsOneWidget);
    expect(find.text('25/11/2024 · 8-K'), findsOneWidget);
    expect(find.text('1 (High du 10/06/2024)'), findsOneWidget);
    final chart = tester.widget<PriceChart>(find.byType(PriceChart));
    expect(chart.bars.length, lessThanOrEqualTo(126));
    expect(chart.overlays.map((o) => o.label), ['MM20', 'MM50', 'MM200']);
    // MM200 defined from the first bar shown: the averages use the bars before.
    expect(chart.overlays.last.values.first, isNotNull);
    expect(chart.events.map((e) => e.label), contains('Split 10:1 · 10/06 · High corrigé'));
    // Averages read at each session's scale: no jump at the split.
    final mm20 = chart.overlays.first.values;
    final split = chart.bars.indexWhere((b) => b.time == DateTime.utc(2024, 6, 10));
    expect(mm20[split]! / mm20[split - 1]!, closeTo(0.1, 0.02));
    expect(find.textContaining('High corrigé le 10/06/2024 : 195,95 → 21,01'), findsOneWidget);
  });

  testWidgets('raw prices show the bad tick, adjusted ones remove the split jump', (tester) async {
    await pumpApp(tester, location: '/data');
    double highOf(String day) => tester
        .widget<PriceChart>(find.byType(PriceChart))
        .bars
        .firstWhere((b) => b.time == DateTime.parse('${day}T00:00:00Z'))
        .high;
    expect(highOf('2024-06-10'), 21.01);

    await tester.tap(find.text('À l\'échelle du jour'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bruts').last);
    await tester.pumpAndSettle();
    expect(highOf('2024-06-10'), 195.95);
    expect(find.textContaining('High brut du 10/06/2024 affiché : 195,95'), findsOneWidget);

    await tester.tap(find.text('Bruts'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Ajustés aujourd\'hui').last);
    await tester.pumpAndSettle();
    expect(highOf('2024-06-07'), lessThan(30));
    expect(find.textContaining('divisés par son ratio'), findsOneWidget);
  });

  testWidgets('toggles hide the averages and the marks', (tester) async {
    await pumpApp(tester, location: '/data');
    await tester.tap(find.text('MM20 / 50 / 200'));
    await tester.tap(find.text('Splits et earnings'));
    await tester.tap(find.text('Corrections de données'));
    await tester.pumpAndSettle();
    final chart = tester.widget<PriceChart>(find.byType(PriceChart));
    expect(chart.overlays, isEmpty);
    expect(chart.events, isEmpty);
  });

  testWidgets('intraday bars in New York time, none for an instrument without', (tester) async {
    await pumpApp(tester, location: '/data');
    await tester.tap(find.text('5 min'));
    await tester.pumpAndSettle();
    var chart = tester.widget<PriceChart>(find.byType(PriceChart));
    expect(chart.intraday, isTrue);
    expect(chart.bars.length, 5 * 78);
    expect(find.text('Heures de New York.'), findsOneWidget);

    await tester.tap(find.text('1 min'));
    await tester.pumpAndSettle();
    chart = tester.widget<PriceChart>(find.byType(PriceChart));
    expect(chart.bars.length, 390);

    // Another instrument through the search.
    await tester.enterText(find.byKey(const ValueKey('instrument-search')), 'vert');
    await tester.pumpAndSettle();
    await tester.tap(find.text('Vertiv Holdings · XNYS'));
    await tester.pumpAndSettle();
    expect(find.text('Fiche VRT'), findsOneWidget);
    expect(find.text('Pas de barres 1 min pour VRT dans ces données.'), findsOneWidget);
  });

  testWidgets('integrity check and CSV export', (tester) async {
    final saver = _FakeSaver();
    await _pumpData(tester, saver: saver);
    await tester.tap(find.text('Vérifier l\'intégrité'));
    await tester.pump();
    expect(find.text('Vérification…'), findsOneWidget);
    await tester.pumpAndSettle();
    expect(find.text('Intégrité vérifiée : aucun problème.'), findsOneWidget);
    expect(find.text('Vérifier l\'intégrité'), findsOneWidget);

    await tester.tap(find.text('Exporter en CSV'));
    await tester.pumpAndSettle();
    final name = saver.saved.keys.single;
    expect(name, startsWith('NVDA_1d_session_'));
    final lines = saver.saved[name]!.trim().split('\n');
    expect(lines.first, 'time,open,high,low,close,volume');
    expect(lines.length, 127);
  });

  testWidgets('quality by year', (tester) async {
    await pumpApp(tester, location: '/data');
    await _scrollTo(tester, find.text('2026'));
    expect(find.text('Qualité par année'), findsOneWidget);
    expect(find.text('2017'), findsOneWidget);
    expect(find.text('301,8${Fr.nbsp}M'), findsOneWidget);
    expect(find.text('95${Fr.nbsp}%'), findsOneWidget);
  });

  testWidgets('stacks on a phone without overflow', (tester) async {
    await pumpApp(tester, size: phone, location: '/data');
    await _scrollTo(tester, find.text('2026'));
    expect(tester.takeException(), isNull);
  });
}
