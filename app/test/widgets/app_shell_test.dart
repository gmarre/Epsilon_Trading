import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/layout/app_shell.dart';
import 'package:noam_app/core/settings/settings_store.dart';
import 'package:noam_app/core/theme/noam_colors.dart';
import 'package:noam_app/core/theme/theme_mode.dart';

import '../helpers/pump_app.dart';

void main() {
  testWidgets('desktop: side menu of 210 px with labels, no drawer', (tester) async {
    await pumpApp(tester);
    expect(find.text('Marché et entonnoir'), findsOneWidget);
    expect(find.text('Comparaison de runs'), findsOneWidget);
    expect(find.text('Live IBKR · P3'), findsOneWidget);
    expect(find.byType(DrawerButton), findsNothing);
    expect(find.byType(Drawer), findsNothing);
    expect(tester.getSize(find.byType(SideNav)).width, Breakpoints.menuWidth);
  });

  testWidgets('900 px is still wide: side menu; below, a drawer', (tester) async {
    await pumpApp(tester, size: tablet);
    expect(find.byType(SideNav), findsOneWidget);

    await pumpApp(tester, size: const Size(899, 1000));
    expect(find.byType(SideNav), findsNothing);
    expect(find.byType(DrawerButton), findsOneWidget);
  });

  testWidgets('menu entries are tap targets of 44 px at least', (tester) async {
    await pumpApp(tester);
    final entry = find.ancestor(of: find.text('Données'), matching: find.byType(InkWell));
    expect(tester.getSize(entry.first).height, greaterThanOrEqualTo(NoamTokens.tapTarget));
  });

  testWidgets('phone: menu in a drawer, closed after navigating', (tester) async {
    await pumpApp(tester, size: phone);
    expect(find.byType(SideNav), findsNothing);

    final scaffold = tester.firstState<ScaffoldState>(find.byType(Scaffold));
    scaffold.openDrawer();
    await tester.pumpAndSettle();
    expect(find.text('Données'), findsOneWidget);

    await tester.tap(find.text('Diagnostic'));
    await tester.pumpAndSettle();
    expect(find.byType(Drawer), findsNothing);
    expect(find.text('Diagnostic du run #125'), findsOneWidget);
  });

  testWidgets('screens of a later phase are listed but disabled', (tester) async {
    await pumpApp(tester);
    await tester.tap(find.text('Fondamentaux · P2'));
    await tester.pumpAndSettle();
    expect(find.text('Backtests'), findsWidgets);
    expect(find.textContaining('Écran prévu'), findsNothing);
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

  testWidgets('the chosen theme is remembered', (tester) async {
    final settings = MemorySettingsStore();
    await pumpApp(tester, settings: settings);
    await tester.tap(find.byTooltip('Thème clair'));
    await tester.pumpAndSettle();
    expect(settings.read(ThemeModeController.key), 'light');

    await pumpApp(tester, settings: settings);
    expect(Theme.of(tester.element(find.byType(SideNav))).brightness, Brightness.light);
  });

  testWidgets('unknown address: not-found page with a way back', (tester) async {
    await pumpApp(tester, location: '/nulle-part');
    expect(find.text('Page introuvable'), findsOneWidget);
    await tester.tap(find.text('Retour aux backtests'));
    await tester.pumpAndSettle();
    expect(find.text('Runs enregistrés, du plus récent au plus ancien.'), findsOneWidget);
  });
}
