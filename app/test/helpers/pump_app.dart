import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/app.dart';
import 'package:noam_app/core/api/api_providers.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/core/routing/router.dart';
import 'package:noam_app/core/settings/settings_store.dart';

/// Desktop, tablet and phone widths of the responsive shell.
const desktop = Size(1440, 1000);
const tablet = Size(900, 1000);
const phone = Size(400, 860);

/// Pumps the whole app at [location], on the fixture API without latency.
Future<void> pumpApp(
  WidgetTester tester, {
  Size size = desktop,
  String location = '/runs',
  SettingsStore? settings,
  NoamApi? api,
}) async {
  tester.view
    ..physicalSize = size
    ..devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final router = buildRouter(initialLocation: location);
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      retry: noamRetry,
      overrides: [
        noamApiProvider.overrideWithValue(api ?? FixtureNoamApi()),
        routerProvider.overrideWithValue(router),
        settingsStoreProvider.overrideWithValue(settings ?? MemorySettingsStore()),
      ],
      child: const NoamApp(),
    ),
  );
  await tester.pumpAndSettle();
}
