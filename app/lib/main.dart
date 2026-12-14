import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import 'app.dart';
import 'core/api/api_providers.dart';

void main() {
  LicenseRegistry.addLicense(_fontLicenses);
  runApp(const ProviderScope(retry: noamRetry, child: NoamApp()));
}

/// The embedded fonts (SIL Open Font License) in the licence page.
Stream<LicenseEntry> _fontLicenses() async* {
  for (final (package, path) in [
    ('Inter', 'assets/fonts/inter/OFL.txt'),
    ('JetBrains Mono', 'assets/fonts/jetbrains_mono/OFL.txt'),
  ]) {
    yield LicenseEntryWithLineBreaks([package], await rootBundle.loadString(path));
  }
}
