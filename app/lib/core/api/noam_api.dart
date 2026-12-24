import 'lab/breakout_api.dart';
import 'lab/lab_api.dart';
import 'lab/replay_api.dart';
import 'models.dart';

/// Client of the NOAM backend (ARCHITECTURE §7).
///
/// Screens depend on this interface only. [HttpNoamApi] calls the local backend
/// (`noam serve`, client generated from `app/openapi.json`); [FixtureNoamApi] reads the
/// illustrative fixtures (tests, `--dart-define=NOAM_API=fixtures`).
abstract interface class NoamApi {
  /// Short description of the data source, shown in the interface.
  String get sourceLabel;

  /// True when the data are illustrative (fixtures), not produced by the engine.
  bool get isIllustrative;

  /// The laboratory (`/lab`).
  LabApi get lab;

  /// The replay review (`/lab/replays`, D88, ADR 0106).
  ReplayApi get replay;

  /// The confirmation of the breakouts of the inventory (`/lab/breakouts`, ADR 0108).
  BreakoutCheckApi get breakouts;

  /// `GET /runs`, most recent first.
  Future<List<RunSummary>> listRuns();

  /// `GET /runs/{id}`.
  Future<RunDetail> getRun(String runId);

  /// `GET /runs/{id}/trades`, in entry order. [profile]: the reference one when null (D77).
  Future<List<Trade>> getRunTrades(String runId, {RunProfile? profile});

  /// `GET /runs/{id}/equity`, one point per session. [profile]: the reference one when null.
  Future<List<EquityPoint>> getRunEquity(String runId, {RunProfile? profile});

  /// `GET /runs/{id}/trades/{trade_id}/replay`: the candles of a trade, its stop orders with
  /// their quantities and its events (D80), at the price scale of the entry session.
  Future<TradeReplay> getTradeReplay(String runId, String tradeId, {RunProfile? profile});

  /// `GET /runs/{id}/regime`: the market regime of each session of the run, read at D-1, and
  /// the sizes its entries took.
  Future<RunRegime> getRunRegime(String runId);

  /// `GET /runs/{id}/funnel`.
  Future<FunnelStats> getRunFunnel(String runId);

  /// `GET /runs/compare?ids=`: the runs with figures, in order, and those left out.
  Future<RunComparison> compareRuns(List<String> runIds);

  /// `GET /instruments/{id}/bars?tf=&prices=&from=`, at the session scale by default.
  /// Daily: the whole history. Intraday: a window of sessions from [from] (5 for 5 min,
  /// 1 for 1 min; the last ones when [from] is null).
  Future<BarSeries> getBars(
    String instrumentId, {
    required Timeframe tf,
    PriceScale prices = PriceScale.session,
    DateTime? from,
  });

  /// `GET /instruments?q=`: instruments whose symbol or name contains [query].
  Future<List<InstrumentRef>> searchInstruments(String query);

  /// `GET /instruments/{id}`: card, splits, earnings, corrections, funnel presence.
  Future<InstrumentDetail> getInstrument(String instrumentId);

  /// `GET /data/status`: state of DATA_ROOT and quality by year.
  Future<DataStatus> getDataStatus();

  /// `POST /data/verify`: integrity check, as `noam data verify` (without `--full`).
  Future<IntegrityReport> verifyData();

  /// `GET /strategies`.
  Future<List<StrategySummary>> listStrategies();

  /// `GET /strategies/{id}`.
  Future<StrategyDetail> getStrategy(String strategyId);

  /// JSON Schema of the strategy format, as `noam strategy schema` exports it
  /// (`GET /strategies/schema`).
  Future<Json> getStrategySchema();

  /// True when [saveStrategy] writes the file (the backend); the fake API cannot.
  bool get canSaveStrategies;

  /// `POST /strategies/{id}/validate`: the file a save of [document] would write
  /// (comments of the file kept, version bumped) and its issues. Writes nothing.
  /// [baseHash] is the `content_hash` of the version being edited.
  Future<StrategyCheck> checkStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  });

  /// `PUT /strategies/{id}`: saves [document] as a new version of the file. The
  /// backend validates it (schema, hard rules) and refuses it with
  /// [StrategyRejectedException] if it has errors.
  Future<StrategyDetail> saveStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  });

  /// `POST /strategies`: saves an edited copy of [sourceId] as a new strategy, under
  /// the `meta.id` of [document], with its README ([readme], the hypothesis). The only
  /// way to change family (D72).
  Future<StrategyDetail> createStrategy(
    String sourceId, {
    required String baseHash,
    required Json document,
    required String readme,
  });

  /// `GET /strategies/{id}/file`: the YAML file as saved, comments included.
  Future<String> downloadStrategyFile(String strategyId);

  /// `POST /runs`: creates the run and its job. Refuses a run that touches the
  /// validation period without [RunRequest.unlockValidation] (D62).
  Future<LaunchedRun> createRun(RunRequest request);

  /// `WS /ws/jobs/{id}`: the job's progress until it ends.
  Stream<JobProgress> watchJob(String jobId);

  /// `DELETE /jobs/{id}`: cancels the job.
  Future<void> cancelJob(String jobId);

  /// `GET /market/sessions`: sessions of the last pass A output of the strategy.
  Future<MarketSessions> listMarketSessions();

  /// `GET /market/sessions/{date}`: regime, funnel cascade and ACTIONNABLE list.
  Future<MarketSession> getMarketSession(DateTime date);

  /// `GET /strategies/{id}/sensitivity`: how strict each criterion is (counts only).
  Future<FunnelSensitivity> getFunnelSensitivity(String strategyId);

  /// `GET /runs/{id}/verdict`: the ten criteria of D64, the cost stress and the random
  /// entries (D67) of a run on the training. Not found until `noam verdict` computed it.
  Future<RunVerdict> getRunVerdict(String runId);

  /// `GET /runs/{id}/diagnostic`: losses, conditions, phantom trades and neighbourhood
  /// of the run, on the training period only (P1-18, D65).
  Future<RunDiagnostic> getRunDiagnostic(String runId);

  /// `POST /runs/{id}/diagnostic/variants`: each proposal becomes a strategy of the same
  /// family (one change, no combination) and a run on the test, counted as a trial.
  /// Refused (409) beyond the family's `max_trials`.
  Future<LaunchedVariants> launchDiagnosticVariants(String runId, List<String> proposalIds);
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

/// The backend refused a request by a rule (D62 lock, trial budget, stale version:
/// HTTP 403, 409 or 422); [message] says which.
class RefusedException extends NoamApiException {
  const RefusedException(super.message, {required this.statusCode});

  final int statusCode;
}

/// A save refused by the validator: nothing was written.
class StrategyRejectedException extends NoamApiException {
  const StrategyRejectedException(super.message, {required this.check});

  final StrategyCheck check;
}

/// The local API does not serve this resource yet.
class NotServedException extends NoamApiException {
  const NotServedException(super.message);
}
