import 'models.dart';

/// Client of the NOAM backend (ARCHITECTURE §7).
///
/// Screens depend on this interface only. P1-15 ships [FixtureNoamApi]; the client
/// generated from `app/openapi.json` (P1-14) will implement it against
/// `http://127.0.0.1:8000`.
abstract interface class NoamApi {
  /// Short description of the data source, shown in the interface.
  String get sourceLabel;

  /// True when the data are illustrative (fixtures), not produced by the engine.
  bool get isIllustrative;

  /// `GET /runs`, most recent first.
  Future<List<RunSummary>> listRuns();

  /// `GET /runs/{id}`.
  Future<RunDetail> getRun(String runId);

  /// `GET /runs/{id}/trades`, in entry order.
  Future<List<Trade>> getRunTrades(String runId);

  /// `GET /runs/{id}/equity`, one point per session.
  Future<List<EquityPoint>> getRunEquity(String runId);

  /// `GET /runs/{id}/funnel`.
  Future<FunnelStats> getRunFunnel(String runId);

  /// `GET /instruments/{id}/bars?tf=`.
  Future<BarSeries> getBars(String instrumentId, {required Timeframe tf});

  /// `GET /strategies`.
  Future<List<StrategySummary>> listStrategies();

  /// `GET /strategies/{id}`.
  Future<StrategyDetail> getStrategy(String strategyId);

  /// JSON Schema of the strategy format, as `noam strategy schema` exports it
  /// (`GET /strategies/schema`, endpoint to add in P1-14).
  Future<Json> getStrategySchema();

  /// `POST /runs`: creates the run and its job. Refuses a run that touches the
  /// validation period without [RunRequest.unlockValidation] (D62).
  Future<LaunchedRun> createRun(RunRequest request);

  /// `WS /ws/jobs/{id}`: the job's progress until it ends.
  Stream<JobProgress> watchJob(String jobId);

  /// `DELETE /jobs/{id}` (cancel; endpoint to add in P1-14).
  Future<void> cancelJob(String jobId);

  /// `GET /market/sessions`: sessions whose funnel can be shown (endpoint proposed
  /// for P1-14, built on `GET /market/regime` and `GET /universe/{date}`).
  Future<MarketSessions> listMarketSessions();

  /// `GET /market/sessions/{date}`: regime, funnel cascade and ACTIONNABLE list.
  Future<MarketSession> getMarketSession(DateTime date);

  /// `GET /strategies/{id}/sensitivity`: how strict each criterion is (counts only).
  Future<FunnelSensitivity> getFunnelSensitivity(String strategyId);
}

class NoamApiException implements Exception {
  const NoamApiException(this.message);

  final String message;

  @override
  String toString() => 'NoamApiException: $message';
}

/// The resource does not exist (HTTP 404).
class NotFoundException extends NoamApiException {
  const NotFoundException(super.message);
}
