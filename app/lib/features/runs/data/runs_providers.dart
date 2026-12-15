import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

final runsProvider = FutureProvider.autoDispose<List<RunSummary>>(
  (ref) => ref.watch(noamApiProvider).listRuns(),
);

final runDetailProvider = FutureProvider.autoDispose.family<RunDetail, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRun(runId),
);

/// A run and one of its profiles; the reference profile when null (D77).
typedef ProfileKey = ({String runId, RunProfile? profile});

final runTradesProvider = FutureProvider.autoDispose.family<List<Trade>, ProfileKey>(
  (ref, k) => ref.watch(noamApiProvider).getRunTrades(k.runId, profile: k.profile),
);

final runEquityProvider = FutureProvider.autoDispose.family<List<EquityPoint>, ProfileKey>(
  (ref, k) => ref.watch(noamApiProvider).getRunEquity(k.runId, profile: k.profile),
);

final runFunnelProvider = FutureProvider.autoDispose.family<FunnelStats, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunFunnel(runId),
);

typedef BarsQuery = ({String instrumentId, Timeframe tf});

final barsProvider = FutureProvider.autoDispose.family<BarSeries, BarsQuery>(
  (ref, q) => ref.watch(noamApiProvider).getBars(q.instrumentId, tf: q.tf),
);
