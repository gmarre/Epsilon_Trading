import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

/// `GET /runs/{id}/verdict`.
final runVerdictProvider = FutureProvider.autoDispose.family<RunVerdict, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunVerdict(runId),
);

/// Whether `noam verdict` accepts the run (ADR 0029): finished, on the training only and at
/// normal costs.
bool canHaveVerdict(RunSummary r) =>
    r.status == RunStatus.succeeded &&
    r.costMultiplier == 1 &&
    r.period.touched.length == 1 &&
    r.period.touched.single == ResearchPeriod.train;

/// The run judged by default: the latest one that can have a verdict; null when none can.
String? defaultVerdictRun(List<RunSummary> runs) {
  final judged = runs.where(canHaveVerdict).toList()
    ..sort((a, b) => b.createdAt.compareTo(a.createdAt));
  return judged.firstOrNull?.id;
}
