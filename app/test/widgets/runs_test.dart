import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/charts/equity_chart.dart';
import 'package:noam_app/core/format/fr_format.dart';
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
    await pumpApp(tester, size: phone, location: '/runs/128');
    expect(tester.takeException(), isNull);
    expect(find.text('Espérance'), findsWidgets);
    expect(find.text('Par année'), findsOneWidget);
  });
}
