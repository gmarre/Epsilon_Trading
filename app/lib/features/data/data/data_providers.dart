import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';

final dataStatusProvider = FutureProvider.autoDispose<DataStatus>(
  (ref) => ref.watch(noamApiProvider).getDataStatus(),
);

final instrumentSearchProvider = FutureProvider.autoDispose.family<List<InstrumentRef>, String>(
  (ref, query) => ref.watch(noamApiProvider).searchInstruments(query),
);

final instrumentProvider = FutureProvider.autoDispose.family<InstrumentDetail, String>(
  (ref, id) => ref.watch(noamApiProvider).getInstrument(id),
);

/// [from]: first session of an intraday window (null for the daily history).
typedef ScaledBarsQuery = ({String instrumentId, Timeframe tf, PriceScale prices, DateTime? from});

final scaledBarsProvider = FutureProvider.autoDispose.family<BarSeries, ScaledBarsQuery>(
  (ref, q) =>
      ref.watch(noamApiProvider).getBars(q.instrumentId, tf: q.tf, prices: q.prices, from: q.from),
);
