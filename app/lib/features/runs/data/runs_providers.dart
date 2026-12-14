import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

final runsProvider = FutureProvider.autoDispose<List<RunSummary>>(
  (ref) => ref.watch(noamApiProvider).listRuns(),
);

final runDetailProvider = FutureProvider.autoDispose.family<RunDetail, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRun(runId),
);

final runTradesProvider = FutureProvider.autoDispose.family<List<Trade>, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunTrades(runId),
);

final runEquityProvider = FutureProvider.autoDispose.family<List<EquityPoint>, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunEquity(runId),
);

final runFunnelProvider = FutureProvider.autoDispose.family<FunnelStats, String>(
  (ref, runId) => ref.watch(noamApiProvider).getRunFunnel(runId),
);

typedef BarsQuery = ({String instrumentId, Timeframe tf});

final barsProvider = FutureProvider.autoDispose.family<BarSeries, BarsQuery>(
  (ref, q) => ref.watch(noamApiProvider).getBars(q.instrumentId, tf: q.tf),
);
