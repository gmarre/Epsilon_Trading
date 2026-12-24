import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/lab/breakout_api.dart';
import 'package:noam_app/features/laboratory/presentation/setup_chart.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('lists the sample, opens the first chart, ends at D (ADR 0108)', (tester) async {
    final api = FixtureNoamApi();
    final first = (await api.breakouts.listChecks()).first;
    await pumpApp(tester, api: api, location: '/labo/cassures');
    expect(find.text('0 / 8 graphiques jugés'), findsOneWidget);
    await tester.tap(find.text('Commencer'));
    await tester.pumpAndSettle();
    final chart = tester.widget<SetupChartView>(find.byType(SetupChartView));
    expect(chart.bars.last.bar.time, first.session);
    expect(chart.markers.where((m) => m.sign == '·'), hasLength(5));
    expect(find.textContaining('1 / 8'), findsOneWidget);
  });

  testWidgets('an answer by key is sent and the next chart to judge opens', (tester) async {
    final api = FixtureNoamApi();
    final items = await api.breakouts.listChecks();
    await pumpApp(tester, api: api, location: '/labo/cassures?id=${items.first.id}');
    await tester.sendKeyEvent(LogicalKeyboardKey.keyO);
    await tester.pumpAndSettle();
    expect((await api.breakouts.getCheck(items.first.id)).verdict, BreakoutVerdict.yes);
    expect(find.textContaining('2 / 8'), findsOneWidget);
    await tester.tap(find.text('Non (N)'));
    await tester.pumpAndSettle();
    expect((await api.breakouts.getCheck(items[1].id)).verdict, BreakoutVerdict.no);
    expect(find.textContaining('3 / 8'), findsOneWidget);
    // back to the first one: its answer shows, and can change
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
    await tester.pumpAndSettle();
    expect(find.text('Réponse enregistrée : cassure'), findsOneWidget);
  });
}
