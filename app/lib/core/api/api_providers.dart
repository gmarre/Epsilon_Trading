import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api_base.dart';
import 'fixture_noam_api.dart';
import 'http_noam_api.dart';
import 'noam_api.dart';

/// Source of the data: the API at [apiBaseUrlSetting] (default), or `fixtures` for the
/// illustrative fake API (`flutter run -d chrome --dart-define=NOAM_API=fixtures`).
const noamApiSetting = String.fromEnvironment('NOAM_API');

/// The backend client. Overridden in tests.
final noamApiProvider = Provider<NoamApi>(
  (ref) => noamApiSetting == 'fixtures'
      ? FixtureNoamApi(latency: const Duration(milliseconds: 150))
      : HttpNoamApi(resolveApiBase(apiBaseUrlSetting, Uri.base)),
);

/// Retry policy of the providers: a missing resource is final, other errors are
/// retried twice with a short back-off.
Duration? noamRetry(int retryCount, Object error) {
  if (error is NotFoundException ||
      error is NotServedException ||
      error is RefusedException ||
      retryCount >= 2) {
    return null;
  }
  return Duration(milliseconds: 300 * (retryCount + 1));
}
