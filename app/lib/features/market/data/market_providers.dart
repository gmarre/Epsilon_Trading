import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

final marketSessionsProvider = FutureProvider.autoDispose<MarketSessions>(
  (ref) => ref.watch(noamApiProvider).listMarketSessions(),
);

final marketSessionProvider = FutureProvider.autoDispose.family<MarketSession, DateTime>(
  (ref, date) => ref.watch(noamApiProvider).getMarketSession(date),
);

final funnelSensitivityProvider = FutureProvider.autoDispose.family<FunnelSensitivity, String>(
  (ref, strategyId) => ref.watch(noamApiProvider).getFunnelSensitivity(strategyId),
);
