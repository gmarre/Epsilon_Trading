import '../generated/noam_api_client.dart';
import '../models.dart';
import '../noam_api.dart';
import 'lab_api.dart';
import 'lab_models.dart';

/// [LabApi] against the local backend. The labels are served; the views of the dataset wait
/// for `DATA_ROOT/dataset/candidates_v1.parquet` and its endpoints (proposed, ADR 0104).
class HttpLabApi implements LabApi {
  HttpLabApi(this._client, this._guard);

  final NoamApiClient _client;

  /// Turns the errors of the client into the exceptions of [NoamApi].
  final Future<T> Function<T>(Future<T> Function() call) _guard;

  static String _date(DateTime d) => d.toIso8601String().substring(0, 10);

  static Never _waiting() => throw const NotServedException(
    'Laboratoire : pas encore servi par l\'API locale. Il attend le jeu de données du moteur '
    '(contrat proposé, ADR 0104).',
  );

  @override
  Future<LabDataset> getDataset() async => _waiting();

  @override
  Future<MeasureProfile> getMeasure(
    String key,
    TradeReading reading, {
    int? year,
    double? sa,
  }) async => _waiting();

  @override
  Future<MeasureCorrelations> getCorrelations() async => _waiting();

  @override
  Future<List<LabMonth>> getMonths(TradeReading reading) async => _waiting();

  @override
  Future<List<LabCandidate>> listCandidates(
    TradeReading reading, {
    DateTime? session,
    DateTime? month,
    CandidateStatus? status,
  }) async => _waiting();

  @override
  Future<LabDay> getDay(String instrumentId, DateTime session, TradeReading reading) async =>
      _waiting();

  @override
  Future<List<SetupChart>> getReview(DateTime session) async => _waiting();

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
