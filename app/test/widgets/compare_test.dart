import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/format/fr_format.dart';

import '../helpers/pump_app.dart';

final _page = find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

Future<void> _scrollTo(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 300, scrollable: _page.first, maxScrolls: 100);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('without ids, the three latest succeeded runs, the newest as reference', (
    tester,
  ) async {
    await pumpApp(tester, location: '/compare');
    expect(find.text('Comparaison de runs'), findsWidgets);
    expect(find.text('#128 · v1.0.0 · référence'), findsOneWidget);
    expect(find.text('#127 · v1.0.0'), findsOneWidget);
    expect(find.text('#125 · v1.0.0'), findsOneWidget);
    expect(find.textContaining('Périodes différentes'), findsOneWidget);
    expect(find.textContaining('période de validation non utilisée'), findsOneWidget);
  });

  testWidgets('only what differs is listed, the rest summed up', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,127');
    expect(
      find.text(
        'Même période 02/01/2018 → 31/12/2024 pour les 2 runs · '
        'période de validation non utilisée · données d\'illustration',
      ),
      findsOneWidget,
    );
    expect(find.text('Coûts'), findsOneWidget);
    expect(find.text('×${Fr.nbsp}2'), findsOneWidget);
    expect(find.text('Période'), findsNothing);
    expect(
      find.textContaining('Identique : stratégie NOAM breakout long · version 1.0.0'),
      findsOneWidget,
    );
  });

  testWidgets('indicators side by side with signed gaps', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,127');
    await _scrollTo(tester, find.text('Espérance'));
    expect(find.text('+0,38${Fr.nbsp}R'), findsOneWidget);
    expect(find.text('+0,35${Fr.nbsp}R'), findsOneWidget);
    expect(find.text('${Fr.minus}0,03${Fr.nbsp}R'), findsWidgets);
  });

  testWidgets('the runs are compared on the profile chosen (D77)', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,127');
    await tester.tap(find.text('Défensif (comparaison)'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Le verdict ne lit pas'), findsOneWidget);
    await _scrollTo(tester, find.text('Espérance'));
    expect(find.text('Écart #127'), findsOneWidget);
    expect(find.text('+0,43${Fr.nbsp}R'), findsOneWidget);
    expect(find.text('+0,37${Fr.nbsp}R'), findsOneWidget);
    expect(find.text('${Fr.minus}0,06${Fr.nbsp}R'), findsWidgets);
    expect(find.text('+1,15${Fr.nbsp}\$'), findsOneWidget);
  });

  testWidgets('at constant risk, the same signals give the same trades', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,127');
    await _scrollTo(tester, find.text('communs · 461'));
    expect(find.text('#128 seul · 0'), findsOneWidget);
    expect(find.textContaining('Mêmes entrées sur la période commune.'), findsOneWidget);
  });

  testWidgets('defensive profile: some entries of one run are « à blanc » in the other', (
    tester,
  ) async {
    await pumpApp(tester, location: '/compare?ids=128,127&profile=defensive');
    await _scrollTo(tester, find.text('communs · 315'));
    // costs ×2: 4 entries of #128 fail the cost check in #127, played « à blanc » (D76)
    expect(find.text('#128 seul · 4'), findsOneWidget);
    expect(find.text('#127 seul · 0'), findsOneWidget);
    expect(find.textContaining('Les 4 trades propres à #128'), findsOneWidget);
    expect(
      find.textContaining(
        'Sur les trades communs, #127 fait ${Fr.minus}0,03${Fr.nbsp}R par trade.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('4 essais sur cette stratégie (D62)'), findsOneWidget);
  });

  testWidgets('a shorter run is compared on the shared days', (tester) async {
    await pumpApp(tester, location: '/compare?ids=125,128');
    await _scrollTo(tester, find.text('communs · 320'));
    expect(find.text('#125 et #128, du 02/01/2018 au 30/12/2022'), findsOneWidget);
    expect(find.text('#128 seul · 0'), findsOneWidget);
  });

  testWidgets('runs are added, removed and promoted through the URL', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,127');

    await tester.tap(find.byTooltip('Retirer #127 de la comparaison'));
    await tester.pumpAndSettle();
    expect(find.text('#127 · v1.0.0'), findsNothing);
    expect(find.text('Ajoutez un run pour le comparer à #128.'), findsOneWidget);

    await tester.tap(find.text('+ Ajouter un run'));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('#125 · v1.0.0 · 02/01/2018').last);
    await tester.pumpAndSettle();
    expect(find.text('#125 · v1.0.0'), findsOneWidget);

    await tester.tap(find.text('#125 · v1.0.0'));
    await tester.pumpAndSettle();
    expect(find.text('#125 · v1.0.0 · référence'), findsOneWidget);
    expect(find.text('#128 · v1.0.0'), findsOneWidget);
  });

  testWidgets('a failed run is set aside', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128,126');
    expect(find.textContaining('Non comparé : #126'), findsOneWidget);
  });

  testWidgets('a single run asks for another one', (tester) async {
    await pumpApp(tester, location: '/compare?ids=128');
    expect(find.text('Ajoutez un run pour le comparer à #128.'), findsOneWidget);
    expect(find.text('Trades communs'), findsNothing);
  });

  testWidgets('stacks on a phone without overflow', (tester) async {
    await pumpApp(tester, size: phone, location: '/compare?profile=defensive');
    await _scrollTo(tester, find.text('Prudence'));
    expect(tester.takeException(), isNull);
  });
}
