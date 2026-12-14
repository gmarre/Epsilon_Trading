import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/layout/app_shell.dart';
import 'package:noam_app/core/theme/noam_colors.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('desktop: full side menu with labels, no drawer', (tester) async {
    await pumpApp(tester);
    expect(find.text('Marché et entonnoir'), findsOneWidget);
    expect(find.text('Comparaison de runs'), findsOneWidget);
    expect(find.text('Live IBKR · P3'), findsOneWidget);
    expect(find.byTooltip('Open navigation menu'), findsNothing);
    expect(find.byType(Drawer), findsNothing);
  });

  testWidgets('tablet: compact menu of icons with tooltips', (tester) async {
    await pumpApp(tester, size: tablet);
    expect(find.byType(SideNav), findsOneWidget);
    expect(find.text('Stratégies'), findsNothing);
    expect(find.byTooltip('Stratégies'), findsOneWidget);

    await tester.tap(find.byTooltip('Stratégies'));
    await tester.pumpAndSettle();
    expect(find.text('Écran prévu en P1-16.'), findsOneWidget);
  });

  testWidgets('phone: menu in a drawer, closed after navigating', (tester) async {
    await pumpApp(tester, size: phone);
    expect(find.byType(SideNav), findsNothing);

    final scaffold = tester.firstState<ScaffoldState>(find.byType(Scaffold));
    scaffold.openDrawer();
    await tester.pumpAndSettle();
    expect(find.text('Données'), findsOneWidget);

    await tester.tap(find.text('Données'));
    await tester.pumpAndSettle();
    expect(find.byType(Drawer), findsNothing);
    expect(find.text('Écran prévu en P1-16.'), findsOneWidget);
  });

  testWidgets('screens of a later phase are listed but disabled', (tester) async {
    await pumpApp(tester);
    await tester.tap(find.text('Fondamentaux · P2'));
    await tester.pumpAndSettle();
    expect(find.text('Backtests'), findsWidgets);
    expect(find.text('Écran prévu en P1-16.'), findsNothing);
  });

  testWidgets('theme switch: dark by default, light on demand', (tester) async {
    await pumpApp(tester);
    BuildContext ctx() => tester.element(find.byType(SideNav));
    expect(Theme.of(ctx()).brightness, Brightness.dark);
    expect(ctx().noam.bg, NoamColors.dark.bg);

    await tester.tap(find.byTooltip('Thème clair'));
    await tester.pumpAndSettle();
    expect(Theme.of(ctx()).brightness, Brightness.light);
    expect(ctx().noam.bg, NoamColors.light.bg);
  });

  testWidgets('unknown address: not-found page with a way back', (tester) async {
    await pumpApp(tester, location: '/nulle-part');
    expect(find.text('Page introuvable'), findsOneWidget);
    await tester.tap(find.text('Retour aux backtests'));
    await tester.pumpAndSettle();
    expect(find.text('Runs enregistrés, du plus récent au plus ancien.'), findsOneWidget);
  });
}
