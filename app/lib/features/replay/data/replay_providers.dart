import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

/// A trade of a run; the reference profile when null (D77).
typedef ReplayKey = ({String runId, String tradeId, RunProfile? profile});

/// `GET /runs/{id}/trades/{trade_id}/replay`.
final tradeReplayProvider = FutureProvider.autoDispose.family<TradeReplay, ReplayKey>(
  (ref, k) => ref.watch(noamApiProvider).getTradeReplay(k.runId, k.tradeId, profile: k.profile),
);
