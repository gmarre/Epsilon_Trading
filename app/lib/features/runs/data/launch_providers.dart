import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

/// Progress of a job (`WS /ws/jobs/{id}`), kept while a screen listens.
final jobProgressProvider = StreamProvider.autoDispose.family<JobProgress, String>(
  (ref, jobId) => ref.watch(noamApiProvider).watchJob(jobId),
);

/// Trials already counted for a strategy's family (D62): the highest trial number of
/// its runs, 0 without runs.
int trialsUsed(List<RunSummary> runs, String strategyId) => runs
    .where((r) => r.strategy.id == strategyId)
    .fold(0, (m, r) => r.familyTrialCount > m ? r.familyTrialCount : m);
