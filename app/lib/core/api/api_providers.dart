import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'fixture_noam_api.dart';
import 'noam_api.dart';

/// The backend client. Overridden in tests; replaced by the generated client in P1-14.
final noamApiProvider = Provider<NoamApi>(
  (ref) => FixtureNoamApi(latency: const Duration(milliseconds: 150)),
);

/// Retry policy of the providers: a missing resource is final, other errors are
/// retried twice with a short back-off.
Duration? noamRetry(int retryCount, Object error) {
  if (error is NotFoundException || retryCount >= 2) return null;
  return Duration(milliseconds: 300 * (retryCount + 1));
}
