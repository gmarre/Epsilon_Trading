// Models of the backend API (provisional contract, assets/fixtures/README.md).
//
// Hand-written until P1-14 exports app/openapi.json; the generated client will then
// provide its own models, mapped to these in the data layer or replacing them.

typedef Json = Map<String, Object?>;

enum RunStatus {
  queued('En attente'),
  running('En cours'),
  succeeded('Terminé'),

  /// Passes A and B only (pass C not written yet): no gain metric, never a trial (D62).
  partial('Partiel'),
  failed('Échec'),
  cancelled('Annulé');

  const RunStatus(this.label);
  final String label;
}

/// Research periods (D62).
enum ResearchPeriod {
  train('Entraînement'),
  test('Test'),
  validation('Validation');

  const ResearchPeriod(this.label);
  final String label;
}

enum Timeframe {
  d1('1d'),
  m5('5m'),
  m1('1m');

  const Timeframe(this.wire);
  final String wire;
}

class StrategyRef {
  const StrategyRef({
    required this.id,
    required this.name,
    required this.version,
    required this.hash,
    required this.family,
  });

  /// Id, name and version only (screens that do not need the hashes).
  factory StrategyRef.partial(Json j) => StrategyRef(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    hash: '',
    family: '',
  );

  factory StrategyRef.fromJson(Json j) => StrategyRef(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    hash: j['hash'] as String,
    family: j['family'] as String,
  );

  final String id;
  final String name;
  final String version;
  final String hash;

  /// `meta.family`: the trial counter is kept per family (D62, D72).
  final String family;
}

class RunPeriod {
  const RunPeriod({required this.start, required this.end, required this.touched});

  factory RunPeriod.fromJson(Json j) => RunPeriod(
    start: _date(j['start']),
    end: _date(j['end']),
    touched: [
      for (final p in j['touched'] as List<Object?>) ResearchPeriod.values.byName(p as String),
    ],
  );

  final DateTime start;
  final DateTime end;
  final List<ResearchPeriod> touched;
}

/// The few metrics shown in the list of runs.
class RunHeadline {
  const RunHeadline({
    required this.trades,
    required this.expectancyR,
    required this.profitFactor,
    required this.cagr,
    required this.maxDrawdown,
  });

  factory RunHeadline.fromJson(Json j) => RunHeadline(
    trades: j['trades'] as int,
    expectancyR: _double(j['expectancy_r']),
    profitFactor: _double(j['profit_factor']),
    cagr: _double(j['cagr']),
    maxDrawdown: _double(j['max_drawdown']),
  );

  final int trades;
  final double expectancyR;
  final double profitFactor;
  final double cagr;
  final double maxDrawdown;
}

class RunSummary {
  const RunSummary({
    required this.id,
    required this.status,
    required this.strategy,
    required this.gitCommit,
    required this.dataVersion,
    required this.createdAt,
    required this.finishedAt,
    required this.period,
    required this.countsAsTrial,
    required this.validationUnlocked,
    required this.familyTrialCount,
    required this.capital,
    required this.costMultiplier,
    required this.seed,
    required this.progress,
    required this.error,
    required this.headline,
    this.jobId,
  });

  factory RunSummary.fromJson(Json j) => RunSummary(
    id: j['id'] as String,
    status: RunStatus.values.byName(j['status'] as String),
    strategy: StrategyRef.fromJson(j['strategy'] as Json),
    gitCommit: j['git_commit'] as String?,
    dataVersion: j['data_version'] as String?,
    createdAt: DateTime.parse(j['created_at'] as String),
    finishedAt: _instantOrNull(j['finished_at']),
    period: RunPeriod.fromJson(j['period'] as Json),
    countsAsTrial: j['counts_as_trial'] as bool,
    validationUnlocked: j['validation_unlocked'] as bool,
    familyTrialCount: j['family_trial_count'] as int,
    capital: _double(j['capital']),
    costMultiplier: _double(j['cost_multiplier']),
    seed: j['seed'] as int,
    progress: _doubleOrNull(j['progress']),
    error: j['error'] as String?,
    headline: j['headline'] == null ? null : RunHeadline.fromJson(j['headline'] as Json),
    jobId: j['job_id'] as String?,
  );

  final String id;
  final RunStatus status;
  final StrategyRef strategy;

  /// Unknown when the backend could not read git (null).
  final String? gitCommit;
  final String? dataVersion;
  final DateTime createdAt;
  final DateTime? finishedAt;
  final RunPeriod period;
  final bool countsAsTrial;
  final bool validationUnlocked;
  final int familyTrialCount;
  final double capital;
  final double costMultiplier;
  final int seed;
  final double? progress;
  final String? error;
  final RunHeadline? headline;

  /// The job that computes the run (backend only).
  final String? jobId;
}

class Benchmark {
  const Benchmark({required this.symbol, required this.cagr});

  factory Benchmark.fromJson(Json j) =>
      Benchmark(symbol: j['symbol'] as String, cagr: _double(j['cagr']));

  final String symbol;
  final double cagr;
}

class RunMetrics {
  const RunMetrics({
    required this.trades,
    required this.tradesPerMonth,
    required this.expectancyR,
    required this.winRate,
    required this.avgWinR,
    required this.avgLossR,
    required this.profitFactor,
    required this.cagr,
    required this.maxDrawdown,
    required this.maxDrawdownDate,
    required this.maxUnderwaterSessions,
    required this.sharpe,
    required this.sortino,
    required this.exposure,
    required this.avgHoldingSessions,
    required this.costPerTrade,
    required this.nonExecutions,
    required this.benchmark,
  });

  factory RunMetrics.fromJson(Json j) => RunMetrics(
    trades: j['trades'] as int,
    tradesPerMonth: _double(j['trades_per_month']),
    expectancyR: _double(j['expectancy_r']),
    winRate: _double(j['win_rate']),
    avgWinR: _double(j['avg_win_r']),
    avgLossR: _double(j['avg_loss_r']),
    profitFactor: _double(j['profit_factor']),
    cagr: _double(j['cagr']),
    maxDrawdown: _double(j['max_drawdown']),
    maxDrawdownDate: j['max_drawdown_date'] == null ? null : _date(j['max_drawdown_date']),
    maxUnderwaterSessions: j['max_underwater_sessions'] as int,
    sharpe: _double(j['sharpe']),
    sortino: _double(j['sortino']),
    exposure: _double(j['exposure']),
    avgHoldingSessions: _double(j['avg_holding_sessions']),
    costPerTrade: _double(j['cost_per_trade']),
    nonExecutions: j['non_executions'] as int,
    benchmark: j['benchmark'] == null ? null : Benchmark.fromJson(j['benchmark'] as Json),
  );

  final int trades;
  final double tradesPerMonth;
  final double expectancyR;
  final double winRate;
  final double avgWinR;
  final double avgLossR;
  final double profitFactor;
  final double cagr;
  final double maxDrawdown;

  /// Null when the equity never fell below a peak.
  final DateTime? maxDrawdownDate;
  final int maxUnderwaterSessions;
  final double sharpe;
  final double sortino;
  final double exposure;
  final double avgHoldingSessions;
  final double costPerTrade;
  final int nonExecutions;

  /// Null when the benchmark is missing from the data.
  final Benchmark? benchmark;
}

class YearStats {
  const YearStats({
    required this.year,
    required this.trades,
    required this.winRate,
    required this.expectancyR,
    required this.returnRatio,
    required this.maxDrawdown,
  });

  factory YearStats.fromJson(Json j) => YearStats(
    year: j['year'] as int,
    trades: j['trades'] as int,
    winRate: _doubleOrNull(j['win_rate']),
    expectancyR: _doubleOrNull(j['expectancy_r']),
    returnRatio: _double(j['return']),
    maxDrawdown: _double(j['max_drawdown']),
  );

  final int year;
  final int trades;
  final double? winRate;
  final double? expectancyR;
  final double returnRatio;
  final double maxDrawdown;
}

class RegimeStats {
  const RegimeStats({
    required this.sizeMultiplier,
    required this.trades,
    required this.winRate,
    required this.expectancyR,
  });

  factory RegimeStats.fromJson(Json j) => RegimeStats(
    sizeMultiplier: _double(j['size_multiplier']),
    trades: j['trades'] as int,
    winRate: _doubleOrNull(j['win_rate']),
    expectancyR: _doubleOrNull(j['expectancy_r']),
  );

  final double sizeMultiplier;
  final int trades;
  final double? winRate;
  final double? expectancyR;
}

/// `GET /runs/compare`: runs with figures, and the ids left out with the reason.
class RunComparison {
  const RunComparison({required this.runs, required this.skipped});

  factory RunComparison.fromJson(Json j) => RunComparison(
    runs: [for (final r in j['items'] as List<Object?>) RunDetail.fromJson(r as Json)],
    skipped: [
      for (final s in j['skipped'] as List<Object?>)
        (id: (s as Json)['id'] as String, reason: s['reason'] as String),
    ],
  );

  final List<RunDetail> runs;
  final List<({String id, String reason})> skipped;
}

/// A portfolio profile simulated by a run (D77): same signals, another way to size.
enum RunProfile {
  constantRisk('constant_risk', 'Risque constant'),
  defensive('defensive', 'Défensif');

  const RunProfile(this.wire, this.label);

  final String wire;
  final String label;

  static RunProfile? parse(Object? v) => values.where((p) => p.wire == v).firstOrNull;
}

/// The figures of one profile of a run.
class ProfileResults {
  const ProfileResults({
    required this.profile,
    required this.metrics,
    required this.byYear,
    required this.byRegime,
  });

  factory ProfileResults.fromJson(Json j) => ProfileResults(
    profile: RunProfile.parse(j['profile']) ?? RunProfile.constantRisk,
    metrics: RunMetrics.fromJson(j['metrics'] as Json),
    byYear: [
      for (final y in (j['by_year'] as List<Object?>?) ?? const []) YearStats.fromJson(y as Json),
    ],
    byRegime: [
      for (final r in (j['by_regime'] as List<Object?>?) ?? const [])
        RegimeStats.fromJson(r as Json),
    ],
  );

  final RunProfile profile;
  final RunMetrics metrics;
  final List<YearStats> byYear;
  final List<RegimeStats> byRegime;
}

/// A run with its full results, once it succeeded.
class RunDetail {
  const RunDetail({required this.summary, this.reference, this.companion, this.notes = const []});

  factory RunDetail.fromJson(Json j) => RunDetail(
    summary: RunSummary.fromJson(j),
    reference: j['metrics'] == null ? null : ProfileResults.fromJson(j),
    companion: j['companion'] == null ? null : ProfileResults.fromJson(j['companion'] as Json),
    notes: [for (final n in (j['notes'] as List<Object?>?) ?? const []) n as String],
  );

  final RunSummary summary;

  /// The profile the verdict reads (D77); null while the run has no figures.
  final ProfileResults? reference;

  /// The profile reported next to it for comparison only (EXE-008), if any.
  final ProfileResults? companion;

  List<ProfileResults> get profiles => [?reference, ?companion];

  /// Figures of [profile], the reference ones when null; null when the run has none.
  ProfileResults? results(RunProfile? profile) =>
      profile == null ? reference : profiles.where((p) => p.profile == profile).firstOrNull;

  /// Remarks of the backend on the run (e.g. why a partial run has no metric).
  final List<String> notes;
}

class Trade {
  const Trade({
    required this.tradeId,
    required this.instrumentId,
    required this.symbol,
    required this.setup,
    required this.entryTime,
    required this.entryPrice,
    required this.initialStop,
    required this.exitTime,
    required this.exitPrice,
    required this.exitReason,
    required this.holdingSessions,
    required this.shares,
    required this.sizeMultiplier,
    required this.resultR,
    required this.pnl,
    this.shadow = false,
    this.fillPrice,
    this.slippageBps,
  });

  factory Trade.fromJson(Json j) => Trade(
    tradeId: j['trade_id'] as String,
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    setup: j['setup'] as String,
    entryTime: DateTime.parse(j['entry_time'] as String),
    entryPrice: _double(j['entry_price']),
    initialStop: _double(j['initial_stop']),
    exitTime: DateTime.parse(j['exit_time'] as String),
    exitPrice: _doubleOrNull(j['exit_price']),
    exitReason: j['exit_reason'] as String,
    holdingSessions: j['holding_sessions'] as int,
    shares: j['shares'] as int,
    sizeMultiplier: _double(j['size_multiplier']),
    resultR: _double(j['result_r']),
    pnl: _double(j['pnl']),
    shadow: j['shadow'] as bool? ?? false,
    fillPrice: _doubleOrNull(j['fill_price']),
    slippageBps: _doubleOrNull(j['slippage_bps']),
  );

  /// A result within ±[neutralBandR] is « nul » (exit at breakeven): neither a loss
  /// nor a gain (D76, MM-008).
  static const neutralBandR = 0.1;

  final String tradeId;
  final String instrumentId;
  final String symbol;
  final String setup;

  /// UTC instants.
  final DateTime entryTime;
  final DateTime exitTime;
  final double entryPrice;
  final double initialStop;

  /// Null for a shadow trade: nothing was sold.
  final double? exitPrice;
  final String exitReason;
  final int holdingSessions;
  final int shares;
  final double sizeMultiplier;
  final double resultR;
  final double pnl;

  /// Played « à blanc » (D76): refused only for the budget of the drawdown level or the
  /// cost check, followed without capital; its result counts for the levels (MM-004).
  final bool shadow;

  /// Raw Open of the fill minute: [entryPrice] − [fillPrice] is the slippage of the entry.
  final double? fillPrice;

  /// Slippage rate of the liquidity tier of the title (D24), in basis points, at costs ×1.
  /// Null when the run does not have it.
  final double? slippageBps;

  bool get isNeutral => resultR.abs() <= neutralBandR;
}

/// Defensive level of the drawdown ladder (MM-004), from START down to DD4.
enum DrawdownLevel {
  start('START'),
  dd1('DD1'),
  dd2('DD2'),
  dd3('DD3'),
  dd4('DD4');

  const DrawdownLevel(this.wire);

  final String wire;

  static DrawdownLevel? parse(Object? v) =>
      v == null ? null : values.firstWhere((l) => l.wire == v);
}

class EquityPoint {
  const EquityPoint({
    required this.date,
    required this.equity,
    required this.drawdown,
    required this.benchmark,
    this.level,
  });

  factory EquityPoint.fromJson(Json j) => EquityPoint(
    date: _date(j['date']),
    equity: _double(j['equity']),
    drawdown: _double(j['drawdown']),
    benchmark: _double(j['benchmark']),
    level: DrawdownLevel.parse(j['level']),
  );

  /// Level at the session close, for the defensive profile only (D77).
  final DrawdownLevel? level;

  final DateTime date;
  final double equity;

  /// Fraction below the running peak, ≤ 0.
  final double drawdown;
  final double benchmark;
}

class FunnelStep {
  const FunnelStep({required this.key, required this.label, required this.avgPerSession});

  factory FunnelStep.fromJson(Json j) => FunnelStep(
    key: j['key'] as String,
    label: j['label'] as String,
    avgPerSession: _double(j['avg_per_session']),
  );

  final String key;
  final String label;
  final double avgPerSession;
}

class FunnelStats {
  const FunnelStats({required this.sessions, required this.steps, required this.mostEliminating});

  factory FunnelStats.fromJson(Json j) => FunnelStats(
    sessions: j['sessions'] as int,
    steps: [for (final s in j['steps'] as List<Object?>) FunnelStep.fromJson(s as Json)],
    mostEliminating: [for (final s in j['most_eliminating'] as List<Object?>) s as String],
  );

  final int sessions;
  final List<FunnelStep> steps;
  final List<String> mostEliminating;
}

class Bar {
  const Bar({
    required this.time,
    required this.open,
    required this.high,
    required this.low,
    required this.close,
    required this.volume,
    this.corrected = false,
  });

  factory Bar.fromJson(Json j) {
    final t = j['time'] as String;
    return Bar(
      time: t.length == 10 ? _date(t) : DateTime.parse(t),
      open: _double(j['open']),
      high: _double(j['high']),
      low: _double(j['low']),
      close: _double(j['close']),
      volume: j['volume'] as int,
      corrected: j['corrected'] as bool? ?? false,
    );
  }

  /// Session date (daily bars) or UTC instant of the bar open (intraday).
  final DateTime time;
  final double open;
  final double high;
  final double low;
  final double close;
  final int volume;

  /// Touched by a correction of the data (D63): a minute bar, or a session that holds one.
  final bool corrected;
}

class BarSeries {
  const BarSeries({
    required this.instrumentId,
    required this.symbol,
    required this.timeframe,
    required this.bars,
  });

  factory BarSeries.fromJson(Json j) => BarSeries(
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    timeframe: Timeframe.values.firstWhere((t) => t.wire == j['tf']),
    bars: [for (final b in j['bars'] as List<Object?>) Bar.fromJson(b as Json)],
  );

  final String instrumentId;
  final String symbol;
  final Timeframe timeframe;
  final List<Bar> bars;
}

/// A strategy of `strategies/<id>/` (`GET /strategies`).
class StrategySummary {
  const StrategySummary({
    required this.id,
    required this.name,
    required this.version,
    required this.status,
    required this.direction,
    required this.scope,
    required this.path,
    this.family,
    this.contentHash,
  });

  factory StrategySummary.fromJson(Json j) => StrategySummary(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    status: j['status'] as String,
    direction: j['direction'] as String,
    scope: j['scope'] as String,
    path: j['path'] as String,
    family: j['family'] as String?,
    contentHash: j['content_hash'] as String?,
  );

  final String id;
  final String name;
  final String version;

  /// `meta.status`: draft, backtested, validated, paper, live, archived.
  final String status;
  final String direction;
  final String scope;

  /// Path of the YAML file in the repository.
  final String path;

  /// `meta.family` (D72): the trial counter is kept per family; null for an old file.
  final String? family;

  /// Hash of the file's content: the base of a save (`base_hash`); null in fixtures.
  final String? contentHash;
}

/// A strategy with its file (`GET /strategies/{id}`).
class StrategyDetail {
  const StrategyDetail({required this.summary, required this.yaml, required this.document});

  factory StrategyDetail.fromJson(Json j) => StrategyDetail(
    summary: StrategySummary.fromJson(j),
    yaml: j['yaml'] as String,
    document: j['document'] as Json,
  );

  final StrategySummary summary;

  /// The file as written, comments included.
  final String yaml;

  /// The file as JSON, shorthands written out (plain-string criteria as objects).
  final Json document;
}

/// Dates of a research period (D62), session dates at UTC midnight.
class DateRange {
  const DateRange(this.from, this.to);

  final DateTime from;
  final DateTime to;

  Json toJson() => {'from': _isoDate(from), 'to': _isoDate(to)};
}

/// Engine of a run: the three passes, or the minute-by-minute reference (ADR 0003).
enum EngineMode {
  fast('fast', 'Rapide (3 passes)'),
  reference('reference', 'Référence (minute par minute)');

  const EngineMode(this.wire, this.label);
  final String wire;
  final String label;
}

/// Body of `POST /runs`.
class RunRequest {
  const RunRequest({
    required this.strategyId,
    required this.strategyVersion,
    required this.capital,
    required this.costMultiplier,
    required this.engine,
    required this.warmupSessions,
    required this.train,
    required this.test,
    required this.validation,
    required this.includeTest,
    required this.unlockValidation,
  });

  final String strategyId;
  final String strategyVersion;
  final double capital;
  final double costMultiplier;
  final EngineMode engine;
  final int warmupSessions;
  final DateRange train;
  final DateRange test;
  final DateRange validation;

  /// The run goes on into the test period: it counts as a trial of the family (D62).
  final bool includeTest;

  /// The run also plays the validation period (`--unlock-validation`, logged).
  final bool unlockValidation;

  /// Periods the run touches, in order.
  List<ResearchPeriod> get touched => [
    ResearchPeriod.train,
    if (includeTest || unlockValidation) ResearchPeriod.test,
    if (unlockValidation) ResearchPeriod.validation,
  ];

  Json toJson() => {
    'strategy_id': strategyId,
    'strategy_version': strategyVersion,
    'capital': capital,
    'cost_multiplier': costMultiplier,
    'engine': engine.wire,
    'periods': {
      'warmup_sessions': warmupSessions,
      'train': train.toJson(),
      'test': test.toJson(),
      'validation': validation.toJson(),
    },
    'touched': [for (final p in touched) p.name],
    'unlock_validation': unlockValidation,
  };
}

/// Answer of `POST /runs`: the run and the job that computes it.
class LaunchedRun {
  const LaunchedRun({required this.runId, required this.jobId});

  factory LaunchedRun.fromJson(Json j) =>
      LaunchedRun(runId: j['run_id'] as String, jobId: j['job_id'] as String);

  final String runId;
  final String jobId;
}

enum PhaseState {
  waiting('en attente'),
  running('en cours'),
  done('terminée');

  const PhaseState(this.label);
  final String label;
}

/// A pass of the engine in a job's progress.
class PhaseProgress {
  const PhaseProgress({
    required this.key,
    required this.label,
    required this.state,
    required this.progress,
    required this.detail,
  });

  factory PhaseProgress.fromJson(Json j) => PhaseProgress(
    key: j['key'] as String,
    label: j['label'] as String,
    state: PhaseState.values.byName(j['state'] as String),
    progress: _double(j['progress']),
    detail: j['detail'] as String,
  );

  final String key;
  final String label;
  final PhaseState state;
  final double progress;
  final String detail;
}

/// A message of `WS /ws/jobs/{id}`: where the job stands.
class JobProgress {
  const JobProgress({
    required this.jobId,
    required this.runId,
    required this.status,
    required this.progress,
    required this.remaining,
    required this.phases,
    required this.counters,
    required this.equity,
    required this.log,
    this.error,
  });

  factory JobProgress.fromJson(Json j) => JobProgress(
    jobId: j['job_id'] as String,
    runId: j['run_id'] as String,
    status: RunStatus.values.byName(j['status'] as String),
    progress: _double(j['progress']),
    remaining: j['remaining_s'] == null
        ? null
        : Duration(seconds: (j['remaining_s'] as num).round()),
    phases: [for (final p in j['phases'] as List<Object?>) PhaseProgress.fromJson(p as Json)],
    counters: {for (final e in (j['counters'] as Json).entries) e.key: (e.value as num).toInt()},
    equity: [for (final v in j['equity'] as List<Object?>) _double(v)],
    log: [for (final l in j['log'] as List<Object?>) l as String],
    error: j['error'] as String?,
  );

  final String jobId;
  final String runId;
  final RunStatus status;
  final double progress;
  final Duration? remaining;
  final List<PhaseProgress> phases;

  /// `signals`, `trades`, `hard_rule_refusals`, `non_executions`.
  final Map<String, int> counters;

  /// Equity so far, one value per simulated session (for a sparkline).
  final List<double> equity;

  /// Log lines so far.
  final List<String> log;
  final String? error;

  bool get finished => status.finished;
}

extension RunStatusFinished on RunStatus {
  bool get finished => switch (this) {
    RunStatus.queued || RunStatus.running => false,
    _ => true,
  };
}

/// A remark of the strategy validator (schema, hard rules).
class StrategyIssue {
  const StrategyIssue({required this.level, required this.where, required this.message});

  factory StrategyIssue.fromJson(Json j) => StrategyIssue(
    level: j['level'] as String,
    where: j['where'] as String,
    message: j['message'] as String,
  );

  /// `error` or `warning`.
  final String level;
  final String where;
  final String message;

  bool get isError => level == 'error';
}

/// Answer of `POST /strategies/{id}/validate`: the file a save would write.
class StrategyCheck {
  const StrategyCheck({
    required this.ok,
    required this.changed,
    required this.version,
    required this.yaml,
    required this.issues,
  });

  factory StrategyCheck.fromJson(Json j) => StrategyCheck(
    ok: j['ok'] as bool,
    changed: j['changed'] as bool,
    version: j['version'] as String,
    yaml: j['yaml'] as String,
    issues: [for (final i in j['issues'] as List<Object?>) StrategyIssue.fromJson(i as Json)],
  );

  final bool ok;
  final bool changed;

  /// Version written (the next minor one unless `meta.version` was edited).
  final String version;

  /// The file, comments of the original kept.
  final String yaml;
  final List<StrategyIssue> issues;
}

/// Result of a rule (EXE-007): UNKNOWN on a mandatory filter blocks.
enum Verdict {
  isTrue('TRUE', 'VRAI'),
  isFalse('FALSE', 'FAUX'),
  unknown('UNKNOWN', 'INCONNU'),
  notApplicable('NOT_APPLICABLE', 'NON APPLICABLE');

  const Verdict(this.wire, this.label);
  final String wire;
  final String label;

  static Verdict parse(Object? v) => values.firstWhere((x) => x.wire == v);
}

/// A rule evaluated for a stock at a session, with its value.
class RuleCheck {
  const RuleCheck({
    required this.id,
    required this.label,
    required this.verdict,
    this.value,
    this.unit,
    this.when,
  });

  factory RuleCheck.fromJson(Json j) => RuleCheck(
    id: j['id'] as String,
    label: j['label'] as String,
    verdict: Verdict.parse(j['verdict']),
    value: j['value'],
    unit: j['unit'] as String?,
    when: j['when'] as String?,
  );

  final String id;
  final String label;
  final Verdict verdict;

  /// Number or text; [unit] says how to read a number (`%`, `ratio`, `séances`).
  final Object? value;
  final String? unit;

  /// The expression of the strategy, when given.
  final String? when;
}

/// Sessions with a funnel to show (`GET /market/sessions`).
class MarketSessions {
  const MarketSessions({required this.strategy, required this.dates, this.strategyCurrent = true});

  factory MarketSessions.fromJson(Json j) => MarketSessions(
    strategy: StrategyRef.partial(j['strategy'] as Json),
    dates: [for (final d in j['items'] as List<Object?>) _date(d)],
    strategyCurrent: j['strategy_current'] as bool? ?? true,
  );

  final StrategyRef strategy;
  final List<DateTime> dates;

  /// False when the pass A output comes from another version of the strategy.
  final bool strategyCurrent;
}

class RegimeSnapshot {
  const RegimeSnapshot({
    required this.sizeMultiplier,
    required this.unfavorable,
    required this.conditions,
    required this.vix,
    required this.vixMax,
    required this.indicesAbove,
    required this.indices,
    required this.extensionAtr,
    required this.extensionMax,
    this.nextMacro,
    this.blocked = false,
  });

  factory RegimeSnapshot.fromJson(Json j) => RegimeSnapshot(
    sizeMultiplier: _doubleOrNull(j['size_multiplier']),
    unfavorable: j['unfavorable'] as int?,
    conditions: j['conditions'] as int,
    vix: _doubleOrNull(j['vix']),
    vixMax: _doubleOrNull(j['vix_max']),
    indicesAbove: j['indices_above'] as int?,
    indices: [for (final i in j['indices'] as List<Object?>) i as String],
    extensionAtr: _doubleOrNull(j['extension_atr']),
    extensionMax: _doubleOrNull(j['extension_max']),
    blocked: j['blocked'] as bool? ?? false,
    nextMacro: j['next_macro'] == null ? null : MacroEvent.fromJson(j['next_macro'] as Json),
  );

  /// SA multiplier of the session's sizes; null in pass A (set minute by minute later).
  final double? sizeMultiplier;

  /// Unfavourable conditions read on D-1; null when one is unknown.
  final int? unfavorable;
  final int conditions;

  /// Null when unknown (blocks entries, D-1 regime).
  final double? vix;
  final double? vixMax;
  final int? indicesAbove;
  final List<String> indices;
  final double? extensionAtr;
  final double? extensionMax;
  final MacroEvent? nextMacro;

  /// Unknown regime that blocks the entries of the session.
  final bool blocked;
}

class MacroEvent {
  const MacroEvent({required this.event, required this.date, this.blockedSession, this.rule});

  factory MacroEvent.fromJson(Json j) => MacroEvent(
    event: j['event'] as String,
    date: _date(j['date']),
    blockedSession: j['blocked_session'] == null ? null : _date(j['blocked_session']),
    rule: j['rule'] as String?,
  );

  final String event;
  final DateTime date;
  final DateTime? blockedSession;
  final String? rule;
}

/// A stock removed by a step of the funnel, with the criteria it failed.
class Elimination {
  const Elimination({required this.symbol, required this.failed});

  factory Elimination.fromJson(Json j) => Elimination(
    symbol: j['symbol'] as String,
    failed: [for (final f in j['failed'] as List<Object?>) RuleCheck.fromJson(f as Json)],
  );

  final String symbol;
  final List<RuleCheck> failed;
}

class FunnelStage {
  const FunnelStage({
    required this.key,
    required this.label,
    required this.count,
    required this.note,
    required this.eliminated,
  });

  factory FunnelStage.fromJson(Json j) => FunnelStage(
    key: j['key'] as String,
    label: j['label'] as String,
    count: j['count'] as int,
    note: j['note'] as String,
    eliminated: [
      for (final e in (j['eliminated'] as List<Object?>?) ?? const [])
        Elimination.fromJson(e as Json),
    ],
  );

  final String key;
  final String label;
  final int count;
  final String note;

  /// A sample of the stocks this step removed (not all of them).
  final List<Elimination> eliminated;
}

class ActionableStock {
  const ActionableStock({
    required this.rank,
    required this.symbol,
    required this.instrumentId,
    required this.scans,
    required this.ext50,
    required this.adr20,
    required this.rs25,
    required this.pivot,
    required this.baseSessions,
    required this.baseDepthAdr,
    required this.checks,
    this.earningsDate,
    this.earningsForm,
  });

  factory ActionableStock.fromJson(Json j) {
    final earnings = j['earnings'] as Json?;
    return ActionableStock(
      rank: j['rank'] as int,
      symbol: j['symbol'] as String,
      instrumentId: j['instrument_id'] as String,
      scans: [for (final s in j['scans'] as List<Object?>) s as String],
      ext50: _doubleOrNull(j['ext50']),
      adr20: _doubleOrNull(j['adr20']),
      rs25: _doubleOrNull(j['rs25']),
      pivot: _doubleOrNull(j['pivot']),
      baseSessions: j['base_sessions'] as int?,
      baseDepthAdr: _doubleOrNull(j['base_depth_adr']),
      earningsDate: earnings == null ? null : _date(earnings['date']),
      earningsForm: earnings?['form'] as String?,
      checks: [for (final c in j['checks'] as List<Object?>) RuleCheck.fromJson(c as Json)],
    );
  }

  final int rank;
  final String symbol;
  final String instrumentId;
  final List<String> scans;

  /// Extension above the SMA50, in ATR (null when the values are not available).
  final double? ext50;

  /// Average daily range over 20 sessions, in percent.
  final double? adr20;

  /// Relative strength over 25 sessions, in points of percent (`RS25` of the language).
  final double? rs25;
  final double? pivot;
  final int? baseSessions;

  /// Depth of the base in ADR20.
  final double? baseDepthAdr;
  final DateTime? earningsDate;

  /// EDGAR form of the earnings date (8-K, 6-K).
  final String? earningsForm;

  /// Why it is retained (EXE-007).
  final List<RuleCheck> checks;
}

/// The funnel of a strategy at a session (`GET /market/sessions/{date}`).
class MarketSession {
  const MarketSession({
    required this.date,
    required this.strategy,
    required this.regime,
    required this.stages,
    required this.scanContributions,
    required this.actionable,
    this.strategyCurrent = true,
  });

  factory MarketSession.fromJson(Json j) => MarketSession(
    strategyCurrent: j['strategy_current'] as bool? ?? true,
    date: _date(j['date']),
    strategy: StrategyRef.partial(j['strategy'] as Json),
    regime: RegimeSnapshot.fromJson(j['regime'] as Json),
    stages: [for (final s in j['steps'] as List<Object?>) FunnelStage.fromJson(s as Json)],
    scanContributions: [
      for (final s in j['scan_contributions'] as List<Object?>)
        ((s as Json)['label'] as String, s['count'] as int),
    ],
    actionable: [
      for (final a in j['actionable'] as List<Object?>) ActionableStock.fromJson(a as Json),
    ],
  );

  final DateTime date;
  final StrategyRef strategy;
  final RegimeSnapshot regime;
  final List<FunnelStage> stages;
  final List<(String, int)> scanContributions;
  final List<ActionableStock> actionable;

  /// False when the pass A output comes from another version of the strategy.
  final bool strategyCurrent;
}

/// How strict each criterion is over a period, in counts only
/// (`GET /strategies/{id}/sensitivity`).
class CriterionSensitivity {
  const CriterionSensitivity({
    required this.id,
    required this.label,
    required this.threshold,
    required this.soleFailure,
    required this.actionableMedianRelaxed,
    this.note,
  });

  factory CriterionSensitivity.fromJson(Json j) => CriterionSensitivity(
    id: j['id'] as String,
    label: j['label'] as String,
    threshold: j['threshold'] as String,
    soleFailure: _double(j['sole_failure']),
    actionableMedianRelaxed: j['actionable_median_relaxed'] as int,
    note: j['note'] as String?,
  );

  final String id;
  final String label;
  final String threshold;

  /// Share of near misses where this criterion is the only one failed.
  final double soleFailure;

  /// Median ACTIONNABLE count per session if this criterion were dropped.
  final int actionableMedianRelaxed;
  final String? note;
}

class FunnelSensitivity {
  const FunnelSensitivity({
    required this.from,
    required this.to,
    required this.actionableMedian,
    required this.items,
  });

  factory FunnelSensitivity.fromJson(Json j) => FunnelSensitivity(
    from: _date(j['from']),
    to: _date(j['to']),
    actionableMedian: j['actionable_median'] as int,
    items: [for (final i in j['items'] as List<Object?>) CriterionSensitivity.fromJson(i as Json)],
  );

  final DateTime from;
  final DateTime to;
  final int actionableMedian;
  final List<CriterionSensitivity> items;
}

double _double(Object? v) => (v as num).toDouble();
double? _doubleOrNull(Object? v) => (v as num?)?.toDouble();

/// A session date `YYYY-MM-DD`, as a UTC midnight.
DateTime _date(Object? v) => DateTime.parse('${v as String}T00:00:00Z');
DateTime? _instantOrNull(Object? v) => v == null ? null : DateTime.parse(v as String);

String _isoDate(DateTime d) => d.toIso8601String().substring(0, 10);

// --- Données (`/data`) ---------------------------------------------------------------

/// Scale of the prices of a bar series (`GET /instruments/{id}/bars?prices=`).
///
/// A bar has a single raw value: as traded, at the scale of its session. The values
/// before the corrections of the data (D63) are listed in the instrument's card.
enum PriceScale {
  /// As traded, each session at its own scale, corrections applied and marked (ADR 0006).
  session('session', 'Bruts (tels que cotés)'),

  /// Split-adjusted to the scale of the last session, continuous (`daily_adj`, ADR 0009).
  adjusted('adjusted', 'Ajustés (continus)');

  const PriceScale(this.wire, this.label);
  final String wire;
  final String label;
}

/// An instrument found by the search (`GET /instruments?q=`).
class InstrumentRef {
  const InstrumentRef({
    required this.id,
    required this.symbol,
    required this.name,
    required this.exchange,
  });

  factory InstrumentRef.fromJson(Json j) => InstrumentRef(
    id: j['id'] as String,
    symbol: j['symbol'] as String,
    name: j['name'] as String,
    exchange: j['exchange'] as String,
  );

  final String id;
  final String symbol;
  final String name;
  final String exchange;
}

class SplitEvent {
  const SplitEvent({required this.date, required this.ratio});

  factory SplitEvent.fromJson(Json j) =>
      SplitEvent(date: _date(j['date']), ratio: j['ratio'] as String);

  /// First session at the new scale.
  final DateTime date;

  /// `10:1`: ten new shares for one.
  final String ratio;

  /// Price divisor of the split (`10:1` → 10).
  double get factor {
    final parts = ratio.split(':');
    return double.parse(parts[0]) / double.parse(parts[1]);
  }
}

class EarningsEvent {
  const EarningsEvent({required this.date, required this.form});

  factory EarningsEvent.fromJson(Json j) =>
      EarningsEvent(date: _date(j['date']), form: j['form'] as String);

  final DateTime date;
  final String form;
}

/// A value of the raw data replaced when the base was built (D63).
class DataCorrection {
  const DataCorrection({
    required this.date,
    required this.field,
    required this.raw,
    required this.corrected,
    required this.reason,
  });

  factory DataCorrection.fromJson(Json j) => DataCorrection(
    date: _date(j['date']),
    field: j['field'] as String,
    raw: _double(j['raw']),
    corrected: _double(j['corrected']),
    reason: j['reason'] as String,
  );

  final DateTime date;

  /// `open`, `high`, `low`, `close` or `volume`.
  final String field;
  final double raw;
  final double corrected;
  final String reason;

  String get fieldLabel => switch (field) {
    'open' => 'Open',
    'high' => 'High',
    'low' => 'Low',
    'close' => 'Close',
    _ => 'Volume',
  };
}

enum PresenceLevel {
  universe('universe', 'univers seulement'),
  watchlist('watchlist', 'watchlist'),
  actionable('actionable', 'ACTIONNABLE');

  const PresenceLevel(this.wire, this.label);
  final String wire;
  final String label;
}

/// Sessions during which the instrument stood at a level of the funnel.
class FunnelPresence {
  const FunnelPresence({required this.from, required this.to, required this.level});

  factory FunnelPresence.fromJson(Json j) => FunnelPresence(
    from: _date(j['from']),
    to: _date(j['to']),
    level: PresenceLevel.values.firstWhere((l) => l.wire == j['level']),
  );

  final DateTime from;
  final DateTime to;
  final PresenceLevel level;
}

/// Card of an instrument (`GET /instruments/{id}`).
class InstrumentDetail {
  const InstrumentDetail({
    required this.ref,
    required this.type,
    required this.listedSince,
    required this.listedBeforeData,
    required this.delistedAt,
    required this.sic,
    required this.dvol20,
    required this.splits,
    required this.earnings,
    required this.corrections,
    required this.coverage,
    required this.funnel,
  });

  factory InstrumentDetail.fromJson(Json j) => InstrumentDetail(
    ref: InstrumentRef.fromJson(j),
    type: j['type'] as String,
    listedSince: _date(j['listed_since']),
    listedBeforeData: j['listed_before_data'] as bool? ?? false,
    delistedAt: j['delisted_at'] == null ? null : _date(j['delisted_at']),
    sic: j['sic'] as String?,
    dvol20: j['dvol20'] == null ? null : _double(j['dvol20']),
    splits: [for (final s in j['splits'] as List<Object?>) SplitEvent.fromJson(s as Json)],
    earnings: [for (final e in j['earnings'] as List<Object?>) EarningsEvent.fromJson(e as Json)],
    corrections: [
      for (final c in j['corrections'] as List<Object?>) DataCorrection.fromJson(c as Json),
    ],
    coverage: {
      for (final e in (j['coverage'] as Json).entries)
        Timeframe.values.firstWhere((t) => t.wire == e.key): (
          from: _date((e.value as Json)['from']),
          to: _date((e.value as Json)['to']),
        ),
    },
    funnel: [for (final f in j['funnel'] as List<Object?>) FunnelPresence.fromJson(f as Json)],
  );

  final InstrumentRef ref;

  /// Security type (`CS` common stock, `ADRC` ADR…).
  final String type;
  final DateTime listedSince;

  /// Listed before the first session of the data.
  final bool listedBeforeData;
  final DateTime? delistedAt;
  final String? sic;

  /// Average traded value over 20 sessions, in dollars.
  final double? dvol20;
  final List<SplitEvent> splits;
  final List<EarningsEvent> earnings;
  final List<DataCorrection> corrections;

  /// Sessions with bars, by timeframe.
  final Map<Timeframe, ({DateTime from, DateTime to})> coverage;
  final List<FunnelPresence> funnel;

  /// Divisor from the scale of [time] to today's: product of the later splits.
  double divisorAt(DateTime time) => splitDivisor(time, splits);
}

/// Product of the factors of the splits after [time]: a price before a 10:1 split is
/// divided by 10 to read at today's scale (ADR 0009).
double splitDivisor(DateTime time, List<SplitEvent> splits) =>
    splits.where((s) => s.date.isAfter(time)).fold<double>(1, (f, s) => f * s.factor);

class IntegrityReport {
  const IntegrityReport({required this.ok, required this.checkedAt, required this.problems});

  factory IntegrityReport.fromJson(Json j) => IntegrityReport(
    ok: j['ok'] as bool,
    checkedAt: _instantOrNull(j['checked_at']),
    problems: [for (final p in j['problems'] as List<Object?>) p as String],
  );

  final bool ok;

  /// Null when DATA_ROOT was never checked.
  final DateTime? checkedAt;
  final List<String> problems;
}

class YearQuality {
  const YearQuality({
    required this.year,
    required this.sessions,
    required this.universePerSession,
    required this.minuteBars,
    required this.badTicksFixed,
    required this.earningsKnown,
    required this.jumpsExcluded,
  });

  factory YearQuality.fromJson(Json j) => YearQuality(
    year: j['year'] as int,
    sessions: j['sessions'] as int,
    universePerSession: j['universe_per_session'] as int,
    minuteBars: j['minute_bars'] as int,
    badTicksFixed: j['bad_ticks_fixed'] as int,
    earningsKnown: _double(j['earnings_known']),
    jumpsExcluded: j['jumps_excluded'] as int,
  );

  final int year;
  final int sessions;
  final int universePerSession;
  final int minuteBars;
  final int badTicksFixed;

  /// Share of the universe with a known next earnings date.
  final double earningsKnown;

  /// Split-like jumps without a validated split, excluded from the universe (ADR 0009).
  final int jumpsExcluded;
}

/// State of DATA_ROOT (`GET /data/status`).
class DataStatus {
  const DataStatus({
    required this.dataRoot,
    required this.updatedAt,
    required this.sessions,
    required this.from,
    required this.to,
    required this.minuteSizeGb,
    required this.minuteBars,
    required this.instruments,
    required this.delistedIncluded,
    required this.earnings,
    required this.earningsForms,
    required this.macroEvents,
    required this.macroTypes,
    required this.integrity,
    required this.quality,
  });

  factory DataStatus.fromJson(Json j) {
    final coverage = j['coverage'] as Json;
    final minute = j['minute'] as Json;
    final instruments = j['instruments'] as Json;
    final earnings = j['earnings'] as Json;
    final macro = j['macro'] as Json;
    return DataStatus(
      dataRoot: j['data_root'] as String,
      updatedAt: DateTime.parse(j['updated_at'] as String),
      sessions: coverage['sessions'] as int,
      from: _date(coverage['from']),
      to: _date(coverage['to']),
      minuteSizeGb: _double(minute['size_gb']),
      minuteBars: minute['bars'] as int,
      instruments: instruments['count'] as int,
      delistedIncluded: instruments['delisted_included'] as bool,
      earnings: earnings['count'] as int,
      earningsForms: [for (final f in earnings['forms'] as List<Object?>) f as String],
      macroEvents: macro['count'] as int,
      macroTypes: [for (final t in macro['types'] as List<Object?>) t as String],
      integrity: IntegrityReport.fromJson(j['integrity'] as Json),
      quality: [for (final q in j['quality'] as List<Object?>) YearQuality.fromJson(q as Json)],
    );
  }

  /// Where DATA_ROOT is, as the owner names it (`Disque N:`).
  final String dataRoot;
  final DateTime updatedAt;
  final int sessions;
  final DateTime from;
  final DateTime to;
  final double minuteSizeGb;
  final int minuteBars;
  final int instruments;
  final bool delistedIncluded;
  final int earnings;
  final List<String> earningsForms;
  final int macroEvents;
  final List<String> macroTypes;
  final IntegrityReport integrity;
  final List<YearQuality> quality;
}

// --- Diagnostic (`/runs/{id}/diagnostic`, P1-18, D65) ----------------------------------

/// Why a condition or a set-aside rule is not proposed as a variant (D65 guards).
enum Refusal {
  minTrades('min_trades'),
  sameSignYears('same_sign_years'),
  explanation('explanation'),

  /// A hard rule is measured, never relaxed from the diagnostic.
  hardRule('hard_rule');

  const Refusal(this.wire);
  final String wire;

  static Refusal fromWire(String w) => values.firstWhere((r) => r.wire == w);
}

/// Losses of one way out (`losses.kinds[]`).
class LossKind {
  const LossKind({
    required this.key,
    required this.label,
    required this.trades,
    required this.share,
    required this.avgR,
  });

  factory LossKind.fromJson(Json j) => LossKind(
    key: j['key'] as String,
    label: j['label'] as String,
    trades: j['trades'] as int,
    share: _double(j['share']),
    avgR: _double(j['avg_r']),
  );

  final String key;
  final String label;
  final int trades;

  /// Share of the losing trades.
  final double share;
  final double avgR;
}

/// Worst (MAE) and best (MFE) point of a trade, in R.
class Excursion {
  const Excursion({
    required this.tradeId,
    required this.maeR,
    required this.mfeR,
    required this.resultR,
  });

  factory Excursion.fromJson(Json j) => Excursion(
    tradeId: j['trade_id'] as String,
    maeR: _double(j['mae_r']),
    mfeR: _double(j['mfe_r']),
    resultR: _double(j['result_r']),
  );

  final String tradeId;
  final double maeR;
  final double mfeR;
  final double resultR;

  bool get isLoss => resultR <= 0;
}

/// A simple condition at the entry, tested on the losses (`conditions.items[]`).
class LossCondition {
  const LossCondition({
    required this.id,
    required this.label,
    required this.explanation,
    required this.trades,
    required this.expectancyWithR,
    required this.expectancyWithoutR,
    required this.yearsSameSign,
    required this.years,
    required this.pValue,
    required this.refused,
    required this.proposalId,
  });

  factory LossCondition.fromJson(Json j) => LossCondition(
    id: j['id'] as String,
    label: j['label'] as String,
    explanation: j['explanation'] as String?,
    trades: j['trades'] as int,
    expectancyWithR: _double(j['expectancy_with_r']),
    expectancyWithoutR: _double(j['expectancy_without_r']),
    yearsSameSign: j['years_same_sign'] as int,
    years: j['years'] as int,
    pValue: _double(j['p_value']),
    refused: [for (final r in j['refused'] as List<Object?>) Refusal.fromWire(r as String)],
    proposalId: j['proposal_id'] as String?,
  );

  final String id;
  final String label;

  /// The trading explanation written for the condition; null when none is.
  final String? explanation;

  /// Trades that meet the condition.
  final int trades;
  final double expectancyWithR;
  final double expectancyWithoutR;

  /// Years of the training where the condition's effect has the sign of the whole.
  final int yearsSameSign;
  final int years;

  /// Permutation test.
  final double pValue;
  final List<Refusal> refused;
  final String? proposalId;
}

/// Conditions tested and how many would look significant by chance alone.
class LossConditions {
  const LossConditions({
    required this.catalogVersion,
    required this.tested,
    required this.permutations,
    required this.alpha,
    required this.expectedByChance,
    required this.items,
  });

  factory LossConditions.fromJson(Json j) => LossConditions(
    catalogVersion: j['catalog_version'] as int,
    tested: j['tested'] as int,
    permutations: j['permutations'] as int,
    alpha: _double(j['alpha']),
    expectedByChance: _double(j['expected_by_chance']),
    items: [for (final i in j['items'] as List<Object?>) LossCondition.fromJson(i as Json)],
  );

  /// Version of the condition catalogue written beforehand (D74): adding a
  /// condition makes a new version, with a larger [tested].
  final int catalogVersion;

  /// Conditions of that catalogue version, all of them tested.
  final int tested;
  final int permutations;
  final double alpha;
  final double expectedByChance;
  final List<LossCondition> items;
}

enum PhantomKind { criterion, hardRule }

/// What the phantom trades say of the rule that set them aside.
enum PhantomReading {
  tooStrict('too_strict'),
  useful('useful'),
  unclear('unclear'),
  hardRuleCost('hard_rule_cost'),
  hardRuleProtects('hard_rule_protects');

  const PhantomReading(this.wire);
  final String wire;

  static PhantomReading fromWire(String w) => values.firstWhere((r) => r.wire == w);
}

/// Signals set aside by a single criterion or a hard rule, played anyway (`phantoms.items[]`).
class PhantomGroup {
  const PhantomGroup({
    required this.id,
    required this.label,
    required this.kind,
    required this.phantoms,
    required this.expectancyR,
    required this.deltaR,
    required this.yearsSameSign,
    required this.years,
    required this.reading,
    required this.refused,
    required this.proposalId,
  });

  factory PhantomGroup.fromJson(Json j) => PhantomGroup(
    id: j['id'] as String,
    label: j['label'] as String,
    kind: j['kind'] == 'hard_rule' ? PhantomKind.hardRule : PhantomKind.criterion,
    phantoms: j['phantoms'] as int,
    expectancyR: _double(j['expectancy_r']),
    deltaR: _double(j['delta_r']),
    yearsSameSign: j['years_same_sign'] as int,
    years: j['years'] as int,
    reading: PhantomReading.fromWire(j['reading'] as String),
    refused: [for (final r in j['refused'] as List<Object?>) Refusal.fromWire(r as String)],
    proposalId: j['proposal_id'] as String?,
  );

  final String id;
  final String label;
  final PhantomKind kind;
  final int phantoms;
  final double expectancyR;

  /// Expectancy of the phantoms minus that of the kept trades.
  final double deltaR;
  final int yearsSameSign;
  final int years;
  final PhantomReading reading;
  final List<Refusal> refused;
  final String? proposalId;
}

/// A tunable parameter (`research.tunable`) and the values tried around the current one.
class TunableAxis {
  const TunableAxis({
    required this.path,
    required this.label,
    required this.values,
    required this.current,
  });

  factory TunableAxis.fromJson(Json j) => TunableAxis(
    path: j['path'] as String,
    label: j['label'] as String,
    values: [for (final v in j['values'] as List<Object?>) v as String],
    current: j['current'] as int,
  );

  final String path;
  final String label;
  final List<String> values;

  /// Index of the current setting in [values].
  final int current;
}

class NeighbourCell {
  const NeighbourCell({
    required this.index,
    required this.expectancyR,
    required this.trades,
    required this.proposalId,
  });

  factory NeighbourCell.fromJson(Json j) => NeighbourCell(
    index: [for (final i in j['index'] as List<Object?>) i as int],
    expectancyR: _double(j['expectancy_r']),
    trades: j['trades'] as int,
    proposalId: j['proposal_id'] as String?,
  );

  /// One index per axis.
  final List<int> index;
  final double expectancyR;
  final int trades;
  final String? proposalId;
}

/// One or two tunable parameters crossed around the current setting.
class NeighbourGrid {
  const NeighbourGrid({required this.axes, required this.cells});

  factory NeighbourGrid.fromJson(Json j) => NeighbourGrid(
    axes: [for (final a in j['axes'] as List<Object?>) TunableAxis.fromJson(a as Json)],
    cells: [for (final c in j['cells'] as List<Object?>) NeighbourCell.fromJson(c as Json)],
  );

  final List<TunableAxis> axes;
  final List<NeighbourCell> cells;

  List<int> get current => [for (final a in axes) a.current];

  NeighbourCell? cell(List<int> index) =>
      cells.where((c) => sameCellIndex(c.index, index)).firstOrNull;
}

/// Same position in a [NeighbourGrid].
bool sameCellIndex(List<int> a, List<int> b) {
  if (a.length != b.length) return false;
  for (var k = 0; k < a.length; k++) {
    if (a[k] != b[k]) return false;
  }
  return true;
}

/// One change of the strategy file: [from] null adds [to] at [path], [to] null removes.
class StrategyChange {
  const StrategyChange({required this.path, required this.from, required this.to});

  factory StrategyChange.fromJson(Json j) =>
      StrategyChange(path: j['path'] as String, from: j['from'] as String?, to: j['to'] as String?);

  final String path;
  final String? from;
  final String? to;
}

/// A proposal: a single change (D65, no combination), played on the test as a variant.
class DiagnosticProposal {
  const DiagnosticProposal({
    required this.id,
    required this.label,
    required this.sources,
    required this.change,
  });

  factory DiagnosticProposal.fromJson(Json j) => DiagnosticProposal(
    id: j['id'] as String,
    label: j['label'] as String,
    sources: [for (final s in j['sources'] as List<Object?>) s as String],
    change: StrategyChange.fromJson(j['change'] as Json),
  );

  final String id;
  final String label;

  /// Sections that support it: `conditions`, `phantoms`, `neighbourhood`.
  final List<String> sources;
  final StrategyChange change;
}

class FamilyTrials {
  const FamilyTrials({required this.family, required this.used, required this.max});

  factory FamilyTrials.fromJson(Json j) =>
      FamilyTrials(family: j['family'] as String, used: j['used'] as int, max: j['max'] as int);

  final String family;
  final int used;
  final int max;
}

/// Diagnostic of a run on the training period only (`GET /runs/{id}/diagnostic`).
class RunDiagnostic {
  const RunDiagnostic({
    required this.runId,
    required this.strategy,
    required this.period,
    required this.trades,
    required this.expectancyR,
    required this.losingTrades,
    required this.lossKinds,
    required this.excursionThresholdR,
    required this.excursions,
    required this.conditions,
    required this.keptTrades,
    required this.keptExpectancyR,
    required this.phantoms,
    required this.neighbourhood,
    required this.proposals,
    required this.trials,
  });

  factory RunDiagnostic.fromJson(Json j) {
    final losses = j['losses'] as Json;
    final excursions = j['excursions'] as Json;
    final phantoms = j['phantoms'] as Json;
    final kept = phantoms['kept'] as Json;
    final period = j['period'] as Json;
    return RunDiagnostic(
      runId: j['run_id'] as String,
      strategy: StrategyRef.fromJson(j['strategy'] as Json),
      period: DateRange(_date(period['from']), _date(period['to'])),
      trades: j['trades'] as int,
      expectancyR: _double(j['expectancy_r']),
      losingTrades: losses['trades'] as int,
      lossKinds: [for (final k in losses['kinds'] as List<Object?>) LossKind.fromJson(k as Json)],
      excursionThresholdR: _double(excursions['threshold_r']),
      excursions: [
        for (final p in excursions['points'] as List<Object?>) Excursion.fromJson(p as Json),
      ],
      conditions: LossConditions.fromJson(j['conditions'] as Json),
      keptTrades: kept['trades'] as int,
      keptExpectancyR: _double(kept['expectancy_r']),
      phantoms: [
        for (final p in phantoms['items'] as List<Object?>) PhantomGroup.fromJson(p as Json),
      ],
      neighbourhood: [
        for (final g in j['neighbourhood'] as List<Object?>) NeighbourGrid.fromJson(g as Json),
      ],
      proposals: [
        for (final p in j['proposals'] as List<Object?>) DiagnosticProposal.fromJson(p as Json),
      ],
      trials: FamilyTrials.fromJson(j['trials'] as Json),
    );
  }

  final String runId;
  final StrategyRef strategy;

  /// The training part of the run: the only one read (D65).
  final DateRange period;
  final int trades;
  final double expectancyR;
  final int losingTrades;
  final List<LossKind> lossKinds;
  final double excursionThresholdR;
  final List<Excursion> excursions;
  final LossConditions conditions;
  final int keptTrades;
  final double keptExpectancyR;
  final List<PhantomGroup> phantoms;
  final List<NeighbourGrid> neighbourhood;
  final List<DiagnosticProposal> proposals;
  final FamilyTrials trials;

  DiagnosticProposal? proposal(String? id) => proposals.where((p) => p.id == id).firstOrNull;
}

/// A proposal turned into a strategy of the same family and launched on the test.
class LaunchedVariant {
  const LaunchedVariant({
    required this.proposalId,
    required this.strategyId,
    required this.runId,
    required this.jobId,
  });

  factory LaunchedVariant.fromJson(Json j) => LaunchedVariant(
    proposalId: j['proposal_id'] as String,
    strategyId: j['strategy_id'] as String,
    runId: j['run_id'] as String,
    jobId: j['job_id'] as String,
  );

  final String proposalId;
  final String strategyId;
  final String runId;
  final String jobId;
}

/// Answer of `POST /runs/{id}/diagnostic/variants`.
class LaunchedVariants {
  const LaunchedVariants({required this.variants, required this.trials});

  factory LaunchedVariants.fromJson(Json j) => LaunchedVariants(
    variants: [for (final v in j['variants'] as List<Object?>) LaunchedVariant.fromJson(v as Json)],
    trials: FamilyTrials.fromJson(j['trials'] as Json),
  );

  final List<LaunchedVariant> variants;

  /// The family's trials after the launch.
  final FamilyTrials trials;
}

// --- Verdict (`/verdict`, P1-17, D64, D67, ADR 0029) -------------------------------------

/// The ten criteria of D64, in their order. The verdict needs every one of them.
const verdictCriteria = [
  'trades',
  'expectancy',
  'interval_low',
  'profit_factor',
  'costs_x2',
  'without_best',
  'max_drawdown',
  'underwater',
  'random_entry',
  'test_expectancy',
];

/// Unit of a criterion, for its measured value and its threshold.
enum CriterionUnit { trades, r, ratio, fraction, months }

/// State of a criterion, and of the whole verdict.
enum VerdictStatus {
  met('met', 'Rempli'),
  notMet('not_met', 'Non rempli'),
  notEvaluated('not_evaluated', 'Non évalué');

  const VerdictStatus(this.wire, this.label);
  final String wire;
  final String label;

  static VerdictStatus parse(Object? wire) => values.firstWhere((s) => s.wire == wire);

  /// Met only when the ten criteria are there and all met: a missing one never helps.
  static VerdictStatus overall(List<VerdictCriterion> criteria) {
    if (criteria.any((c) => c.status == notMet)) return notMet;
    final ids = {
      for (final c in criteria)
        if (c.status == met) c.key,
    };
    return verdictCriteria.every(ids.contains) ? met : notEvaluated;
  }
}

/// A criterion of the verdict: a measured value against a threshold fixed beforehand.
class VerdictCriterion {
  const VerdictCriterion({
    required this.id,
    required this.key,
    required this.label,
    required this.unit,
    required this.operator,
    required this.threshold,
    required this.value,
    required this.status,
  });

  factory VerdictCriterion.fromJson(Json j) => VerdictCriterion(
    id: j['id'] as int,
    key: j['key'] as String,
    label: j['label'] as String,
    unit: CriterionUnit.values.byName(j['unit'] as String),
    operator: j['operator'] as String,
    threshold: _double(j['threshold']),
    value: _doubleOrNull(j['value']),
    status: VerdictStatus.parse(j['status']),
  );

  /// 1 to 10, the numbers of D64.
  final int id;
  final String key;
  final String label;
  final CriterionUnit unit;

  /// `>=`, `>` or `<=`: value [operator] [threshold].
  final String operator;
  final double threshold;

  /// Null when it could not be measured.
  final double? value;

  /// Decided by the backend on the unrounded value.
  final VerdictStatus status;

  /// The last criterion reads the test, the others the training.
  ResearchPeriod get period =>
      key == 'test_expectancy' ? ResearchPeriod.test : ResearchPeriod.train;
}

/// A set of random draws (D67): the expectancy of each one, in R.
class RandomDraws {
  const RandomDraws({
    required this.draws,
    required this.beaten,
    required this.medianR,
    required this.expectancies,
  });

  factory RandomDraws.fromJson(Json j) => RandomDraws(
    draws: j['draws'] as int,
    beaten: _doubleOrNull(j['beaten']),
    medianR: _double((j['quantiles_r'] as Json)['p50']),
    expectancies: [for (final v in j['expectancies_r'] as List<Object?>) _double(v)],
  );

  final int draws;

  /// Share of the draws strictly under the strategy.
  final double? beaten;
  final double medianR;
  final List<double> expectancies;
}

/// Result at multiplied costs: pass C replayed, and the trades of the run only repriced.
class CostStress {
  const CostStress({
    required this.multiplier,
    required this.trades,
    required this.expectancyR,
    required this.profitFactor,
    required this.sameTradesR,
  });

  factory CostStress.fromJson(Json j) => CostStress(
    multiplier: _double(j['multiplier']),
    trades: j['trades'] as int,
    expectancyR: _doubleOrNull(j['expectancy_r']),
    profitFactor: _doubleOrNull(j['profit_factor']),
    sameTradesR: _doubleOrNull((j['same_trades'] as Json)['expectancy_r']),
  );

  final double multiplier;
  final int trades;
  final double? expectancyR;
  final double? profitFactor;

  /// Expectancy of the same trades, for information.
  final double? sameTradesR;
}

/// The longest span of the equity below a previous peak, in calendar days.
class UnderwaterSpan {
  const UnderwaterSpan({
    required this.start,
    required this.end,
    required this.recovered,
    required this.days,
  });

  factory UnderwaterSpan.fromJson(Json j) => UnderwaterSpan(
    start: _date(j['start']),
    end: _date(j['end']),
    recovered: j['recovered'] as bool,
    days: j['days'] as int,
  );

  final DateTime start;

  /// Recovery of the peak, or the end of the training when [recovered] is false.
  final DateTime end;
  final bool recovered;
  final int days;
}

/// 95 % interval of the expectancy, in R.
typedef ExpectancyInterval = ({double low, double high});

/// Verdict of a run on the training (`GET /runs/{id}/verdict`), reference profile (D77).
class RunVerdict {
  const RunVerdict({
    required this.runId,
    required this.strategy,
    required this.period,
    required this.capital,
    required this.profile,
    required this.seed,
    required this.criteria,
    required this.trades,
    required this.expectancyR,
    required this.samples,
    required this.byTrade,
    required this.byMonth,
    required this.bestRemovedR,
    required this.withoutBestR,
    required this.underwater,
    required this.stress,
    required this.stopAtr,
    required this.validSessions,
    required this.randomOpen,
    required this.firstTrigger,
  });

  factory RunVerdict.fromJson(Json j) {
    ExpectancyInterval? interval(Object? v) =>
        v is Json ? (low: _double(v['low']), high: _double(v['high'])) : null;
    final period = j['period'] as Json;
    final metrics = j['metrics'] as Json;
    final intervals = j['interval'] as Json;
    final best = j['without_best'] as Json;
    final random = j['random_entry'] as Json;
    return RunVerdict(
      runId: j['run_id'] as String,
      strategy: StrategyRef.partial(j['strategy'] as Json),
      period: DateRange(_date(period['start']), _date(period['end'])),
      capital: _double(j['capital']),
      profile: RunProfile.parse(j['profile'])!,
      seed: j['seed'] as int,
      criteria: [
        for (final c in j['criteria'] as List<Object?>) VerdictCriterion.fromJson(c as Json),
      ],
      trades: metrics['trades'] as int,
      expectancyR: _double(metrics['expectancy_r']),
      samples: intervals['samples'] as int,
      byTrade: interval(intervals['by_trade']),
      byMonth: interval(intervals['by_month']),
      bestRemovedR: [for (final r in best['removed_r'] as List<Object?>) _double(r)],
      withoutBestR: _doubleOrNull(best['expectancy_r']),
      underwater: j['underwater'] == null ? null : UnderwaterSpan.fromJson(j['underwater'] as Json),
      stress: [for (final s in j['stress'] as List<Object?>) CostStress.fromJson(s as Json)],
      stopAtr: _double(random['k_atr']),
      validSessions: random['valid_sessions'] as int,
      randomOpen: RandomDraws.fromJson(random['random_open'] as Json),
      firstTrigger: RandomDraws.fromJson(random['first_trigger'] as Json),
    );
  }

  final String runId;

  /// Id, name and version.
  final StrategyRef strategy;
  final DateRange period;
  final double capital;
  final RunProfile profile;
  final int seed;
  final List<VerdictCriterion> criteria;
  final int trades;
  final double expectancyR;

  /// Draws of the bootstrap behind both intervals.
  final int samples;

  /// The interval read by criterion 3.
  final ExpectancyInterval? byTrade;

  /// Whole entry months drawn, for information.
  final ExpectancyInterval? byMonth;

  /// Results of the best trades left out, highest first.
  final List<double> bestRemovedR;
  final double? withoutBestR;

  /// Null when the equity never fell below a peak.
  final UnderwaterSpan? underwater;

  /// Costs × 1 (the run itself), × 2 and × 3.
  final List<CostStress> stress;

  /// Stop of the random entries, in ATR14 of D−1 (median of the trades of the run).
  final double stopAtr;

  /// Length of the window in which the day is drawn.
  final int validSessions;

  /// Criterion 9: entry at the Open of 09:35 on the day drawn.
  final RandomDraws randomOpen;

  /// For information: entry at the strategy's first trigger of the day drawn.
  final RandomDraws firstTrigger;

  VerdictStatus get outcome => VerdictStatus.overall(criteria);
}

// --- A trade in candles (ADR 0103) ---------------------------------------------------------

/// Events of a trade, as pass B names them (`engine/paths.py`).
enum ReplayEventKind {
  entry('entry', 'Entrée'),
  stopInitial('stop_initial', 'Stop initial touché', sale: true),
  stopBreakeven('stop_be', 'Stop au BE touché', sale: true),
  stopTrailing('stop_trailing', 'Stop suiveur touché', sale: true),
  stopDayLow('stop_day_low', 'Stop au plus bas du réexamen touché', sale: true),
  stopOpeningRange('stop_opening_range', 'Stop suiveur sous MM touché', sale: true),
  targetR('target_r', 'Vente partielle en R', sale: true),
  extension('extension', 'Vente sur extension', sale: true),
  reviewPartial('review_partial', 'Réexamen : vente partielle', sale: true),
  reviewExit('review_exit', 'Réexamen : sortie', sale: true),
  closeExit('close_exit', 'Sortie sur condition de clôture', sale: true),
  timeExit('time_exit', 'Sortie temporelle', sale: true),
  earningsExit('earnings_exit', 'Sortie avant résultats (HR-05)', sale: true),
  periodEnd('period_end', 'Fin de période', sale: true),
  dataEnd('data_end', 'Fin des données', sale: true),
  stopMove('stop_move', 'Stop remonté'),
  softStop('soft_stop', 'Stop logiciel posé'),
  free('free', 'Trade free (stops au BE ou plus haut)'),
  earningsHold('earnings_hold', 'Résultats : position gardée (HR-05)'),
  other('', 'Autre événement');

  const ReplayEventKind(this.wire, this.label, {this.sale = false});

  final String wire;
  final String label;

  /// Shares are sold.
  final bool sale;

  static ReplayEventKind parse(Object? v) =>
      values.firstWhere((k) => k.wire == v, orElse: () => other);
}

class ReplayEvent {
  const ReplayEvent({
    required this.time,
    required this.kind,
    required this.remaining,
    this.qty,
    this.price,
    this.stop,
    this.tranches = const [],
  });

  factory ReplayEvent.fromJson(Json j) => ReplayEvent(
    time: DateTime.parse(j['time'] as String),
    kind: ReplayEventKind.parse(j['kind']),
    remaining: j['remaining'] as int,
    qty: j['qty'] as int?,
    price: _doubleOrNull(j['price']),
    stop: _doubleOrNull(j['stop']),
    tranches: [...j['tranches'] as List<Object?>? ?? const []].cast<int>(),
  );

  /// UTC instant.
  final DateTime time;
  final ReplayEventKind kind;

  /// Shares held after the event.
  final int remaining;

  /// Shares bought, sold or covered by the stop that moves.
  final int? qty;

  /// Price really paid or received, slippage included.
  final double? price;

  /// Level of the stop hit, moved or set.
  final double? stop;

  /// Tranches concerned, 1 to 3 (MM-006).
  final List<int> tranches;
}

/// What put a stop where it is.
enum StopKind {
  initial('stop_initial', 'initial'),
  breakeven('stop_be', 'au BE'),
  trailing('stop_trailing', 'suiveur ATR'),
  dayLow('stop_day_low', 'plus bas du réexamen'),
  openingRange('stop_opening_range', 'sous la bougie d\'ouverture'),
  other('', 'autre');

  const StopKind(this.wire, this.label);

  final String wire;
  final String label;

  static StopKind parse(Object? v) => values.firstWhere((k) => k.wire == v, orElse: () => other);
}

/// A stop order between two instants, at one price and for one quantity (D80: the stops at
/// the same price are one order). The orders at the broker always cover the shares held; a
/// software stop stands over them and covers the whole position.
class StopOrder {
  const StopOrder({
    required this.from,
    required this.to,
    required this.price,
    required this.qty,
    required this.tranches,
    required this.kind,
    required this.software,
  });

  factory StopOrder.fromJson(Json j) => StopOrder(
    from: DateTime.parse(j['from'] as String),
    to: j['to'] == null ? null : DateTime.parse(j['to'] as String),
    price: _double(j['price']),
    qty: j['qty'] as int,
    tranches: [...j['tranches'] as List<Object?>].cast<int>(),
    kind: StopKind.parse(j['kind']),
    software: j['managed_by'] == 'software',
  );

  final DateTime from;

  /// Null when the order is still there at the end of the data.
  final DateTime? to;
  final double price;
  final int qty;
  final List<int> tranches;
  final StopKind kind;

  /// Held by the program, without any order at the broker (D80).
  final bool software;
}

/// What became of the software stop of a session (D80).
enum FollowOutcome {
  hit('hit', 'touché : sortie'),
  held('held', 'non touché : retour au BE à la clôture'),
  notSet('not_set', 'pas posé : les stops en place sont plus hauts');

  const FollowOutcome(this.wire, this.label);

  final String wire;
  final String label;

  static FollowOutcome parse(Object? v) =>
      values.firstWhere((o) => o.wire == v, orElse: () => notSet);
}

/// A session started after a close under the moving average, the trade being free (D80).
class FollowedSession {
  const FollowedSession({
    required this.session,
    required this.signalSession,
    required this.signalClose,
    required this.signalAverage,
    required this.openingLow,
    required this.stop,
    required this.outcome,
  });

  factory FollowedSession.fromJson(Json j) => FollowedSession(
    session: _date(j['session']),
    signalSession: _date(j['signal_session']),
    signalClose: _double(j['signal_close']),
    signalAverage: _double(j['signal_average']),
    openingLow: _doubleOrNull(j['opening_low']),
    stop: _doubleOrNull(j['stop']),
    outcome: FollowOutcome.parse(j['outcome']),
  );

  final DateTime session;

  /// The session before, whose close armed the stop.
  final DateTime signalSession;
  final double signalClose;
  final double signalAverage;

  /// Low of the opening range; null without any bar in it.
  final double? openingLow;

  /// Null when no software stop was set.
  final double? stop;
  final FollowOutcome outcome;
}

/// `GET /runs/{id}/trades/{trade_id}/replay`. Every price is at the scale of the entry
/// session (as in pass B), so that a split does not break the candles nor the stops.
class TradeReplay {
  const TradeReplay({
    required this.runId,
    required this.profile,
    required this.trade,
    required this.isShort,
    required this.rPrice,
    required this.averageLabel,
    required this.daily,
    required this.averages,
    required this.intraday,
    required this.events,
    required this.stops,
    required this.follow,
  });

  factory TradeReplay.fromJson(Json j) {
    List<T> list<T>(String key, T Function(Json) read) => [
      for (final x in j[key] as List<Object?>? ?? const []) read(x as Json),
    ];
    return TradeReplay(
      runId: j['run_id'] as String? ?? '',
      profile: RunProfile.parse(j['profile']) ?? RunProfile.constantRisk,
      trade: Trade.fromJson(j['trade'] as Json),
      isShort: j['direction'] == 'short',
      rPrice: _double(j['r_price']),
      averageLabel: (j['average'] as Json?)?['label'] as String?,
      daily: list('daily', Bar.fromJson),
      averages: list('daily', (b) => _doubleOrNull(b['average'])),
      intraday: list('intraday', Bar.fromJson),
      events: list('events', ReplayEvent.fromJson),
      stops: list('stops', StopOrder.fromJson),
      follow: list('follow', FollowedSession.fromJson),
    );
  }

  /// Empty for a trade simulated by the laboratory, outside any run (ADR 0104).
  final String runId;
  final RunProfile profile;
  final Trade trade;
  final bool isShort;

  /// Price distance of 1 R between the entry and the initial stop, positive.
  final double rPrice;

  /// Moving average the exit follows (`MM10`), null when the strategy has none.
  final String? averageLabel;

  /// Daily bars, from some sessions before the entry to some after the exit.
  final List<Bar> daily;

  /// The moving average at the close of each daily bar.
  final List<double?> averages;

  /// 5-minute bars of the sessions held, entry and exit sessions included.
  final List<Bar> intraday;
  final List<ReplayEvent> events;
  final List<StopOrder> stops;
  final List<FollowedSession> follow;

  double inR(double price) =>
      (isShort ? trade.entryPrice - price : price - trade.entryPrice) / rPrice;
}

// --- The regime over time (ADR 0103) -------------------------------------------------------

/// Regime of a session. The market values are those of the close of D−1, the only ones
/// known before the open.
class RegimePoint {
  const RegimePoint({
    required this.session,
    required this.close,
    required this.ma20,
    required this.ma50,
    required this.vix,
    required this.indicesAbove,
    required this.extensionAtr,
    required this.unfavorable,
    required this.unknown,
    required this.sizeMax,
    required this.entries,
    required this.sizeUsedMin,
    required this.sizeUsedMax,
  });

  factory RegimePoint.fromJson(Json j) => RegimePoint(
    session: _date(j['session']),
    close: _doubleOrNull(j['close']),
    ma20: _doubleOrNull(j['ma20']),
    ma50: _doubleOrNull(j['ma50']),
    vix: _doubleOrNull(j['vix']),
    indicesAbove: j['indices_above'] as int?,
    extensionAtr: _doubleOrNull(j['extension_atr']),
    unfavorable: j['unfavorable'] as int?,
    unknown: j['unknown'] as bool? ?? false,
    sizeMax: _doubleOrNull(j['size_max']),
    entries: j['entries'] as int? ?? 0,
    sizeUsedMin: _doubleOrNull(j['size_used_min']),
    sizeUsedMax: _doubleOrNull(j['size_used_max']),
  );

  final DateTime session;

  /// Reference index (SPY) and its moving averages.
  final double? close;
  final double? ma20;
  final double? ma50;
  final double? vix;
  final int? indicesAbove;
  final double? extensionAtr;

  /// Unfavourable conditions among the daily ones.
  final int? unfavorable;

  /// A daily value is missing: the entries of the session are blocked.
  final bool unknown;

  /// Largest size multiplier the daily part leaves possible; the session note can only
  /// lower it. Null when unknown.
  final double? sizeMax;

  /// Trades entered in the session, and the multipliers they took.
  final int entries;
  final double? sizeUsedMin;
  final double? sizeUsedMax;
}

/// `GET /runs/{id}/regime`.
class RunRegime {
  const RunRegime({
    required this.runId,
    required this.reference,
    required this.indices,
    required this.vixMax,
    required this.participationMin,
    required this.extensionMax,
    required this.points,
  });

  factory RunRegime.fromJson(Json j) => RunRegime(
    runId: j['run_id'] as String,
    reference: j['reference'] as String,
    indices: [...j['indices'] as List<Object?>? ?? const []].cast<String>(),
    vixMax: _doubleOrNull(j['vix_max']),
    participationMin: j['participation_min'] as int?,
    extensionMax: _doubleOrNull(j['extension_max']),
    points: [for (final p in j['points'] as List<Object?>) RegimePoint.fromJson(p as Json)],
  );

  final String runId;

  /// Symbol of the reference index.
  final String reference;
  final List<String> indices;

  /// VIX strictly above: unfavourable. Null when the strategy has no such condition.
  final double? vixMax;

  /// Fewer indices above their MM20: unfavourable.
  final int? participationMin;

  /// Extension of the reference index at or above, in ATR: unfavourable.
  final double? extensionMax;
  final List<RegimePoint> points;
}
