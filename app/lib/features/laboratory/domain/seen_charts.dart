import '../../../core/api/lab/lab_models.dart';

/// What has been in sight during the session of the application. An answer or a line is blind
/// when it comes before the details of its chart and before the bar of its own day, which the
/// chart of a later day shows.
class SeenCharts {
  final _details = <(DateTime, String)>{};
  final _bars = <String, List<(DateTime, DateTime)>>{};

  /// The pivots, measures and verdicts of a chart are shown.
  void showDetails(DateTime session, String instrumentId) => _details.add((session, instrumentId));

  void showBars(SetupChart chart) {
    if (chart.bars.isEmpty) return;
    final range = (chart.bars.first.bar.time, chart.bars.last.bar.time);
    final known = _bars.putIfAbsent(chart.instrumentId, () => []);
    if (!known.contains(range)) known.add(range);
  }

  bool isBlind(DateTime session, String instrumentId) =>
      !_details.contains((session, instrumentId)) &&
      !(_bars[instrumentId] ?? const []).any(
        (r) => !session.isBefore(r.$1) && !session.isAfter(r.$2),
      );
}
