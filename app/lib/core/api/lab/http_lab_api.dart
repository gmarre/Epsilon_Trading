import '../generated/noam_api_client.dart';
import '../models.dart';
import '../noam_api.dart';
import 'lab_api.dart';
import 'lab_models.dart';

/// [LabApi] against the local backend, which reads the dataset of the engine (ADR 0104).
class HttpLabApi implements LabApi {
  HttpLabApi(this._client, this._guard);

  final NoamApiClient _client;

  /// Turns the errors of the client into the exceptions of [NoamApi].
  final Future<T> Function<T>(Future<T> Function() call) _guard;

  static String _date(DateTime d) => d.toIso8601String().substring(0, 10);

  @override
  Future<LabDataset> getDataset() =>
      _guard(() async => LabDataset.fromJson(await _client.getLabDataset() as Json));

  @override
  Future<MeasureProfile> getMeasure(String key, TradeReading reading, {int? year, double? sa}) =>
      _guard(
        () async => MeasureProfile.fromJson(
          await _client.getLabMeasure(
            key: key,
            pivot: reading.pivot,
            signal: reading.signal.wire,
            excludeFlagged: reading.excludeFlagged,
            year: year,
            sa: sa,
          ) as Json,
        ),
      );

  @override
  Future<MeasureCorrelations> getCorrelations() =>
      _guard(() async => MeasureCorrelations.fromJson(await _client.getLabCorrelations() as Json));

  @override
  Future<List<LabMonth>> getMonths(TradeReading reading) => _guard(() async {
    final json = await _client.getLabRegime(
      pivot: reading.pivot,
      signal: reading.signal.wire,
      excludeFlagged: reading.excludeFlagged,
    ) as Json;
    return [for (final m in json['months'] as List<Object?>) LabMonth.fromJson(m as Json)];
  });

  @override
  Future<List<LabCandidate>> listCandidates(
    TradeReading reading, {
    DateTime? session,
    DateTime? month,
    CandidateStatus? status,
  }) => _guard(() async {
    final json = await _client.listLabCandidates(
      pivot: reading.pivot,
      signal: reading.signal.wire,
      excludeFlagged: reading.excludeFlagged,
      session: session == null ? null : _date(session),
      month: month == null ? null : _date(month).substring(0, 7),
      status: status?.wire,
    ) as Json;
    return [for (final c in json['items'] as List<Object?>) LabCandidate.fromJson(c as Json)];
  });

  @override
  Future<LabDay> getDay(String instrumentId, DateTime session, TradeReading reading) => _guard(
    () async => LabDay.fromJson(
      await _client.getLabDay(
        instrumentId: instrumentId,
        session: _date(session),
        pivot: reading.pivot,
        signal: reading.signal.wire,
      ) as Json,
    ),
  );

  @override
  Future<List<SetupChart>> getReview(DateTime session) => _guard(() async {
    final json = await _client.getLabReview(session: _date(session)) as Json;
    return [for (final c in json['items'] as List<Object?>) SetupChart.fromJson(c as Json)];
  });

  @override
  Future<List<SetupLabel>> listLabels({DateTime? session}) => _guard(() async {
    final json =
        await _client.listSetupLabels(session: session == null ? null : _date(session)) as Json;
    return [for (final l in json['items'] as List<Object?>) SetupLabel.fromJson(l as Json)];
  });

  @override
  Future<SetupLabel> saveLabel(SetupChart chart, SetupAnswer answer, {required bool rulesShown}) =>
      _guard(
        () async => SetupLabel.fromJson(
          await _client.saveSetupLabel(
            session: _date(chart.session),
            instrumentId: chart.instrumentId,
            body: {'symbol': chart.symbol, 'answer': answer.wire, 'rules_shown': rulesShown},
          ) as Json,
        ),
      );

  @override
  Future<void> deleteLabel(SetupChart chart) => _guard(
    () => _client.deleteSetupLabel(session: _date(chart.session), instrumentId: chart.instrumentId),
  );
}
