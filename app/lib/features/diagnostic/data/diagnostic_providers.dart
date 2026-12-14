import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

/// `GET /runs/{id}/diagnostic`.
final runDiagnosticProvider = FutureProvider.autoDispose.family<RunDiagnostic, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunDiagnostic(runId),
);

/// The run diagnosed by default: the latest succeeded run on the training period only
/// (the first verdict, D62), else the latest succeeded run; null when there is none.
String? defaultDiagnosedRun(List<RunSummary> runs) {
  final succeeded = [
    for (final r in runs)
      if (r.status == RunStatus.succeeded) r,
  ]..sort((a, b) => b.createdAt.compareTo(a.createdAt));
  final trainOnly = succeeded.where(
    (r) => r.period.touched.length == 1 && r.period.touched.single == ResearchPeriod.train,
  );
  return (trainOnly.firstOrNull ?? succeeded.firstOrNull)?.id;
}
