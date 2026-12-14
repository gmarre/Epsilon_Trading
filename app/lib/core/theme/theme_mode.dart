import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../settings/settings_store.dart';

/// Light, dark or system theme: dark by default, remembered between visits
/// (design system §1).
final themeModeProvider = NotifierProvider<ThemeModeController, ThemeMode>(ThemeModeController.new);

class ThemeModeController extends Notifier<ThemeMode> {
  static const key = 'theme_mode';

  @override
  ThemeMode build() {
    final saved = ref.watch(settingsStoreProvider).read(key);
    return ThemeMode.values.asNameMap()[saved] ?? ThemeMode.dark;
  }

  void set(ThemeMode mode) {
    state = mode;
    ref.read(settingsStoreProvider).write(key, mode.name);
  }
}
