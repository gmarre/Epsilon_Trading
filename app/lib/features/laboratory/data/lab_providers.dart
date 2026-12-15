import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/lab_api.dart';
import '../../../core/api/lab/lab_models.dart';

final labApiProvider = Provider<LabApi>((ref) => ref.watch(noamApiProvider).lab);

final labDatasetProvider = FutureProvider.autoDispose<LabDataset>(
  (ref) => ref.watch(labApiProvider).getDataset(),
);

typedef MeasureKey = ({String key, TradeReading reading, int? year, double? sa});

final labMeasureProvider = FutureProvider.autoDispose.family<MeasureProfile, MeasureKey>(
  (ref, k) => ref.watch(labApiProvider).getMeasure(k.key, k.reading, year: k.year, sa: k.sa),
);

final labCorrelationsProvider = FutureProvider.autoDispose<MeasureCorrelations>(
  (ref) => ref.watch(labApiProvider).getCorrelations(),
);

final labMonthsProvider = FutureProvider.autoDispose.family<List<LabMonth>, TradeReading>(
  (ref, reading) => ref.watch(labApiProvider).getMonths(reading),
);

typedef CandidatesKey = ({
  TradeReading reading,
  DateTime? session,
  DateTime? month,
  CandidateStatus? status,
});

final labCandidatesProvider = FutureProvider.autoDispose.family<List<LabCandidate>, CandidatesKey>(
  (ref, k) => ref
      .watch(labApiProvider)
      .listCandidates(k.reading, session: k.session, month: k.month, status: k.status),
);

typedef DayKey = ({String instrumentId, DateTime session, TradeReading reading});

final labDayProvider = FutureProvider.autoDispose.family<LabDay, DayKey>(
  (ref, k) => ref.watch(labApiProvider).getDay(k.instrumentId, k.session, k.reading),
);

final labReviewProvider = FutureProvider.autoDispose.family<List<SetupChart>, DateTime>(
  (ref, session) => ref.watch(labApiProvider).getReview(session),
);

/// Every label, to count the progress of each session.
final labLabelsProvider = FutureProvider.autoDispose<List<SetupLabel>>(
  (ref) => ref.watch(labApiProvider).listLabels(),
);
