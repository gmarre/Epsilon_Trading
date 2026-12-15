import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/features/replay/presentation/trade_replay_page.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('a trade of the run opens its replay', (tester) async {
    await pumpApp(tester, location: '/runs/128', size: const Size(1440, 3000));
    final row = find.bySemanticsLabel(RegExp('^Rejouer le trade .* en bougies'));
    await tester.ensureVisible(row.first);
    await tester.tap(row.first);
    await tester.pumpAndSettle();
    expect(find.byType(TradeReplayPage), findsOneWidget);
  });

  testWidgets('the whole trade first, then step by step without the future', (tester) async {
    await pumpApp(tester, location: '/runs/128/trades/0042', size: const Size(1440, 2200));
    expect(find.text('HIMS Cassure niveau', findRichText: true), findsOneWidget);
    expect(find.textContaining('Données d\'illustration'), findsOneWidget);
    expect(find.text('Position soldée : plus aucun stop.'), findsOneWidget);
    expect(find.text('Suivi sous la MM10 (D80)'), findsOneWidget);
    expect(find.text('touché : sortie'), findsOneWidget);

    await tester.tap(find.byTooltip('Au début'));
    await tester.pumpAndSettle();
    expect(find.text('Pas encore de position.'), findsOneWidget);
    expect(find.text('Pas encore d\'événement.'), findsOneWidget);
    expect(find.text('touché : sortie'), findsNothing);
    expect(find.text('8 événements à venir, cachés jusqu\'à leur heure.'), findsOneWidget);

    await tester.tap(find.byTooltip('Barre suivante'));
    await tester.pumpAndSettle();
    expect(find.text('34 / 34'), findsOneWidget);
    expect(find.textContaining('couvrent les 34 actions détenues'), findsOneWidget);

    // The arrow keys do the same.
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
    await tester.pumpAndSettle();
    expect(find.text('Pas encore de position.'), findsOneWidget);
  });

  testWidgets('playing goes on by itself and stops at the end', (tester) async {
    await pumpApp(tester, location: '/runs/128/trades/0013', size: const Size(1440, 2200));
    await tester.tap(find.byTooltip('Rejouer'));
    await tester.pump();
    expect(find.text('Pas encore de position.'), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 850));
    expect(find.text('Pas encore de position.'), findsNothing);
    expect(find.byTooltip('Pause'), findsOneWidget);
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 800));
    }
    expect(find.byTooltip('Rejouer'), findsOneWidget);
    expect(find.text('Position soldée : plus aucun stop.'), findsOneWidget);
  });

  testWidgets('an event of the journal brings back to its 5-minute bar', (tester) async {
    await pumpApp(tester, location: '/runs/128/trades/0042', size: const Size(1440, 2200));
    await tester.tap(find.text('5 minutes'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Vente partielle en R'));
    await tester.pumpAndSettle();
    expect(find.text('24 / 34'), findsOneWidget);
    expect(find.textContaining('J3 · mer. 29/08 · 13:10'), findsWidgets);
  });

  testWidgets('a trade without a replay says so', (tester) async {
    await pumpApp(tester, location: '/runs/128/trades/9999');
    expect(find.text('Trade 9999'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('usable on a phone', (tester) async {
    await pumpApp(tester, location: '/runs/128/trades/0042', size: phone);
    expect(tester.takeException(), isNull);
    expect(find.byTooltip('Rejouer'), findsOneWidget);
  });
}
