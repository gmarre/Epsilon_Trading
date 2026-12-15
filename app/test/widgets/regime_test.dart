import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/features/regime/presentation/regime_page.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('the latest run, its whole period then one year', (tester) async {
    await pumpApp(tester, location: '/regime', size: const Size(1440, 2400));
    expect(find.text('Régime de marché du run #128'), findsOneWidget);
    expect(find.textContaining('séances sur 1'), findsWidgets);
    expect(find.textContaining('clôture de la veille (D−1)'), findsOneWidget);
    expect(find.bySemanticsLabel(RegExp('^Taille permise dans le temps')), findsOneWidget);
    expect(find.text('défavorable au-dessus de 20'), findsOneWidget);

    await tester.tap(find.text('2020').first);
    await tester.pumpAndSettle();
    expect(find.textContaining('séances sur 262'), findsWidgets);
  });

  testWidgets('from the results of a run', (tester) async {
    await pumpApp(tester, location: '/runs/125', size: const Size(1440, 3000));
    await tester.tap(find.text('Dans le temps'));
    await tester.pumpAndSettle();
    expect(find.byType(RegimePage), findsOneWidget);
    expect(find.text('Régime de marché du run #125'), findsOneWidget);
  });

  testWidgets('/runs/:id/regime leads to it; a run without regime says why', (tester) async {
    await pumpApp(tester, location: '/runs/127/regime');
    expect(find.text('Régime de marché du run #127'), findsOneWidget);
    expect(find.text('Autre run'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('usable on a phone', (tester) async {
    await pumpApp(tester, location: '/regime?run=128', size: phone);
    expect(tester.takeException(), isNull);
    expect(find.text('Tout'), findsOneWidget);
  });
}
