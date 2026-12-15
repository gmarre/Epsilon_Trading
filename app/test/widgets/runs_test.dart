import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/charts/equity_chart.dart';
import 'package:noam_app/core/charts/ladder_strip.dart';
import 'package:noam_app/core/format/fr_format.dart';
import 'package:noam_app/core/theme/noam_colors.dart';
import 'package:noam_app/core/widgets/progress_line.dart';

import '../helpers/pump_app.dart';

/// The page's vertical scroll view (tables have their own horizontal ones).
final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

void main() {
  testWidgets('list of runs from the fake API', (tester) async {
    await pumpApp(tester);
    for (final id in ['129', '128', '127', '126', '125', '124']) {
      expect(find.text('#$id'), findsOneWidget);
    }
    expect(find.text('En cours'), findsOneWidget);
    expect(find.text(Fr.percent(0.42, decimals: 0)), findsOneWidget);
    expect(find.text('Échec'), findsOneWidget);
    expect(find.text('Annulé'), findsOneWidget);
    expect(find.text('Terminé'), findsNWidgets(3));
    expect(find.byTooltip('Touche la période de validation'), findsOneWidget);
  });

  testWidgets('a finished run opens on its results', (tester) async {
    await pumpApp(tester);
    await tester.tap(find.text('#128'));
    await tester.pumpAndSettle();

    expect(find.text('NOAM breakout long v1.0.0', findRichText: true), findsOneWidget);
    expect(find.text('Période de validation intacte'), findsOneWidget);
    expect(find.text('Essai n° 3 de la famille'), findsOneWidget);
    for (final label in ['Trades', 'Espérance', 'Taux de réussite', 'Profit factor', 'CAGR']) {
      expect(find.text(label), findsWidgets);
    }
    expect(find.text('Par année'), findsOneWidget);
    expect(find.byType(EquityChart), findsOneWidget);
    expect(find.text('Entonnoir moyen par séance'), findsOneWidget);
  });

  testWidgets('trades: first page, filter, show all', (tester) async {
    await pumpApp(tester, location: '/runs/128');
    await tester.scrollUntilVisible(find.text('Trades').last, 400, scrollable: _page.first);
    await tester.pumpAndSettle();
    expect(find.text('50 sur 461 trades'), findsOneWidget);
    expect(find.text('Slippage (bps)'), findsOneWidget);
    expect(find.text('Cassure OR'), findsWidgets); // never the identifier of the API
    expect(find.textContaining('_breakout'), findsNothing);
    expect(find.byTooltip(RegExp('palier de liquidité')), findsNWidgets(50));

    await tester.enterText(find.byType(TextField), 'tsla');
    await tester.pumpAndSettle();
    expect(find.textContaining('trades filtrés (461 au total)'), findsOneWidget);
    expect(find.text('50 sur 461 trades'), findsNothing);

    await tester.enterText(find.byType(TextField), '');
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(find.text('Tout afficher'), 400, scrollable: _page.first);
    await tester.tap(find.text('Tout afficher'));
    await tester.pumpAndSettle();
    expect(find.text('461 sur 461 trades'), findsOneWidget);
  });

  testWidgets('two profiles: the reference first, the defensive one on demand (D77)', (
    tester,
  ) async {
    await pumpApp(tester, location: '/runs/128');
    expect(find.text('Risque constant (référence du verdict)'), findsOneWidget);
    expect(find.text('+0,38${Fr.nbsp}R'), findsWidgets);
    // constant risk: no ladder, nothing played « à blanc »
    expect(find.byType(LadderStrip), findsNothing);
    expect(find.text('Trades à blanc'), findsNothing);
    expect(find.textContaining('Le verdict ne lit pas'), findsNothing);

    await tester.tap(find.text('Défensif (comparaison)'));
    await tester.pumpAndSettle();
    expect(find.text('+0,43${Fr.nbsp}R'), findsWidgets);
    expect(find.byType(LadderStrip), findsOneWidget);
    expect(find.text('Trades à blanc'), findsOneWidget);
    expect(find.textContaining('Le verdict ne lit pas'), findsOneWidget);

    await tester.tap(find.text('Risque constant (référence du verdict)'));
    await tester.pumpAndSettle();
    expect(find.byType(LadderStrip), findsNothing);
  });

  testWidgets('drawdown levels over time under the equity (MM-004)', (tester) async {
    await pumpApp(tester, location: '/runs/128?profile=defensive');
    expect(find.byType(LadderStrip), findsOneWidget);
    expect(find.text('Paliers (part des séances)'), findsOneWidget);
    for (final level in ['START', 'DD1', 'DD2', 'DD3', 'DD4']) {
      expect(find.textContaining(RegExp('^$level ')), findsOneWidget);
    }
    expect(
      find.bySemanticsLabel(RegExp('^Paliers défensifs dans le temps : START')),
      findsOneWidget,
    );
  });

  testWidgets('shadow trades are listed apart, marked « à blanc » (D76)', (tester) async {
    await pumpApp(tester, location: '/runs/128?profile=defensive');
    await tester.scrollUntilVisible(find.text('Trades à blanc'), 400, scrollable: _page.first);
    await tester.pumpAndSettle();
    expect(find.text('142 trades'), findsOneWidget);
    expect(find.text('à blanc'), findsWidgets);
    expect(find.textContaining('leur résultat compte pour descendre ou remonter'), findsOneWidget);
  });

  testWidgets('a « nul » result (±0,1 R) is neither blue nor orange (D76)', (tester) async {
    await pumpApp(tester, location: '/runs/128');
    await tester.scrollUntilVisible(find.text('Tout afficher'), 400, scrollable: _page.first);
    await tester.tap(find.text('Tout afficher'));
    await tester.pumpAndSettle();
    final c = tester.element(find.text('Trades').last).noam;
    Iterable<Color?> colorsOf(Pattern result) =>
        tester.widgetList<Text>(find.textContaining(result)).map((t) => t.style?.color);
    final neutral = colorsOf(RegExp('^[+${Fr.minus}]?0,0${Fr.nbsp}R\$'));
    expect(neutral, isNotEmpty);
    expect(neutral, everyElement(c.text));
    expect(colorsOf(RegExp('^${Fr.minus}1,0${Fr.nbsp}R\$')), everyElement(c.loss));
  });

  testWidgets('a running run shows its progress, a failed one its error', (tester) async {
    await pumpApp(tester, location: '/runs/129');
    expect(find.text('Statut du run'), findsOneWidget);
    expect(find.byType(ProgressLine), findsWidgets);

    await pumpApp(tester, location: '/runs/126');
    expect(find.textContaining('--unlock-validation'), findsOneWidget);
  });

  testWidgets('an unknown run says so', (tester) async {
    await pumpApp(tester, location: '/runs/999');
    expect(find.text('Introuvable.'), findsOneWidget);
  });

  testWidgets('results stay usable on a phone', (tester) async {
    await pumpApp(tester, size: phone, location: '/runs/128?profile=defensive');
    expect(tester.takeException(), isNull);
    expect(find.text('Défensif (comparaison)'), findsOneWidget);
    expect(find.text('Espérance'), findsWidgets);
    expect(find.text('Par année'), findsOneWidget);
  });
}
