import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

/// `GET /runs/{id}/regime`.
final runRegimeProvider = FutureProvider.autoDispose.family<RunRegime, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunRegime(runId),
);

/// The run shown by default: the latest one that succeeded; null when there is none.
String? defaultRegimeRun(List<RunSummary> runs) {
  final done = runs.where((r) => r.status == RunStatus.succeeded).toList()
    ..sort((a, b) => b.createdAt.compareTo(a.createdAt));
  return done.firstOrNull?.id;
}
