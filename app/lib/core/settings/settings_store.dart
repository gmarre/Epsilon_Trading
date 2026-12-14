import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Small key-value store for the user's interface settings (theme…).
abstract interface class SettingsStore {
  String? read(String key);
  Future<void> write(String key, String value);
}

/// In-memory store: the default, and the one of the tests.
class MemorySettingsStore implements SettingsStore {
  MemorySettingsStore([Map<String, String>? initial]) : _values = {...?initial};

  final Map<String, String> _values;

  @override
  String? read(String key) => _values[key];

  @override
  Future<void> write(String key, String value) async => _values[key] = value;
}

/// Store kept by the platform (local storage of the browser on the web).
class PreferencesSettingsStore implements SettingsStore {
  PreferencesSettingsStore(this._prefs);

  static const _prefix = 'noam.';
  final SharedPreferences _prefs;

  static Future<PreferencesSettingsStore> open() async =>
      PreferencesSettingsStore(await SharedPreferences.getInstance());

  @override
  String? read(String key) => _prefs.getString('$_prefix$key');

  @override
  Future<void> write(String key, String value) => _prefs.setString('$_prefix$key', value);
}

/// Overridden in `main` with [PreferencesSettingsStore].
final settingsStoreProvider = Provider<SettingsStore>((ref) => MemorySettingsStore());
