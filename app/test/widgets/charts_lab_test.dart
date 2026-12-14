import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/charts/equity_chart.dart';
import 'package:noam_app/core/charts/trade_chart.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('chart lab: Syncfusion charts, Lightweight Charts placeholder off the web', (
    tester,
  ) async {
    await pumpApp(tester, location: '/labo/graphiques');
    expect(find.text('Labo graphiques'), findsWidgets);
    expect(find.byType(TradeChart), findsOneWidget);
    expect(find.byType(EquityChart), findsOneWidget);
    expect(find.text('Lightweight Charts n\'existe que sur le web.'), findsNWidgets(2));
  });
}
