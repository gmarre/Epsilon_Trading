import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/lab_api.dart';
import '../../../core/api/lab/lab_models.dart';
import '../domain/seen_charts.dart';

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

/// The same stock on another session than the reviewed one.
typedef SetupKey = (DateTime session, String instrumentId);

final labChartProvider = FutureProvider.autoDispose.family<SetupChart, SetupKey>(
  (ref, k) => ref.watch(labApiProvider).getSetupChart(k.$2, k.$1),
);

/// Resistances of the engine. To read once the chart is judged, not before.
final pivotLinesProvider = FutureProvider.autoDispose.family<List<PivotLine>, SetupKey>(
  (ref, k) => ref.watch(labApiProvider).getPivotLines(k.$2, k.$1),
);

/// What has been in sight, as long as the application runs: a later answer is never blind, even
/// after the label was taken back.
final seenChartsProvider = Provider<SeenCharts>((ref) => SeenCharts());

/// Last chart opened in large, by drawn session: the list comes back to it.
final lastSetupProvider = Provider<Map<DateTime, String>>((ref) => {});

/// Every label, to count the progress of each session.
final labLabelsProvider = FutureProvider.autoDispose<List<SetupLabel>>(
  (ref) => ref.watch(labApiProvider).listLabels(),
);

/// Gives [answer] to a chart, or takes back the one [held] when null. Throws
/// [NoamApiException].
Future<void> saveAnswer(
  WidgetRef ref,
  SetupChart chart,
  SetupAnswer? answer, {
  required SetupLabel? held,
}) async {
  if (answer == null && held == null) return;
  final api = ref.read(labApiProvider), seen = ref.read(seenChartsProvider);
  void showDetails() => seen.showDetails(chart.session, chart.instrumentId);
  if (held != null) showDetails();
  try {
    if (answer == null) {
      await api.deleteLabel(chart);
    } else {
      final blind = seen.isBlind(chart.session, chart.instrumentId);
      await api.saveLabel(chart, answer, rulesShown: !blind);
      showDetails();
    }
  } finally {
    if (ref.context.mounted) ref.invalidate(labLabelsProvider);
  }
}
