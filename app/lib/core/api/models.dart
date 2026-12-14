// Models of the backend API (provisional contract, assets/fixtures/README.md).
//
// Hand-written until P1-14 exports app/openapi.json; the generated client will then
// provide its own models, mapped to these in the data layer or replacing them.

typedef Json = Map<String, Object?>;

enum RunStatus {
  queued('En attente'),
  running('En cours'),
  succeeded('Terminé'),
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
    required this.familyHash,
  });

  /// Id, name and version only (screens that do not need the hashes).
  factory StrategyRef.partial(Json j) => StrategyRef(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    hash: '',
    familyHash: '',
  );

  factory StrategyRef.fromJson(Json j) => StrategyRef(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    hash: j['hash'] as String,
    familyHash: j['family_hash'] as String,
  );

  final String id;
  final String name;
  final String version;
  final String hash;
  final String familyHash;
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
  });

  factory RunSummary.fromJson(Json j) => RunSummary(
    id: j['id'] as String,
    status: RunStatus.values.byName(j['status'] as String),
    strategy: StrategyRef.fromJson(j['strategy'] as Json),
    gitCommit: j['git_commit'] as String,
    dataVersion: j['data_version'] as String,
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
  );

  final String id;
  final RunStatus status;
  final StrategyRef strategy;
  final String gitCommit;
  final String dataVersion;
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
    maxDrawdownDate: _date(j['max_drawdown_date']),
    maxUnderwaterSessions: j['max_underwater_sessions'] as int,
    sharpe: _double(j['sharpe']),
    sortino: _double(j['sortino']),
    exposure: _double(j['exposure']),
    avgHoldingSessions: _double(j['avg_holding_sessions']),
    costPerTrade: _double(j['cost_per_trade']),
    nonExecutions: j['non_executions'] as int,
    benchmark: Benchmark.fromJson(j['benchmark'] as Json),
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
  final DateTime maxDrawdownDate;
  final int maxUnderwaterSessions;
  final double sharpe;
  final double sortino;
  final double exposure;
  final double avgHoldingSessions;
  final double costPerTrade;
  final int nonExecutions;
  final Benchmark benchmark;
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

/// A run with its full results (`metrics` and breakdowns only once it succeeded).
class RunDetail {
  const RunDetail({
    required this.summary,
    required this.metrics,
    required this.byYear,
    required this.byRegime,
  });

  factory RunDetail.fromJson(Json j) => RunDetail(
    summary: RunSummary.fromJson(j),
    metrics: j['metrics'] == null ? null : RunMetrics.fromJson(j['metrics'] as Json),
    byYear: [
      for (final y in (j['by_year'] as List<Object?>?) ?? const []) YearStats.fromJson(y as Json),
    ],
    byRegime: [
      for (final r in (j['by_regime'] as List<Object?>?) ?? const [])
        RegimeStats.fromJson(r as Json),
    ],
  );

  final RunSummary summary;
  final RunMetrics? metrics;
  final List<YearStats> byYear;
  final List<RegimeStats> byRegime;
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
    exitPrice: _double(j['exit_price']),
    exitReason: j['exit_reason'] as String,
    holdingSessions: j['holding_sessions'] as int,
    shares: j['shares'] as int,
    sizeMultiplier: _double(j['size_multiplier']),
    resultR: _double(j['result_r']),
    pnl: _double(j['pnl']),
  );

  final String tradeId;
  final String instrumentId;
  final String symbol;
  final String setup;

  /// UTC instants.
  final DateTime entryTime;
  final DateTime exitTime;
  final double entryPrice;
  final double initialStop;
  final double exitPrice;
  final String exitReason;
  final int holdingSessions;
  final int shares;
  final double sizeMultiplier;
  final double resultR;
  final double pnl;
}

class EquityPoint {
  const EquityPoint({
    required this.date,
    required this.equity,
    required this.drawdown,
    required this.benchmark,
  });

  factory EquityPoint.fromJson(Json j) => EquityPoint(
    date: _date(j['date']),
    equity: _double(j['equity']),
    drawdown: _double(j['drawdown']),
    benchmark: _double(j['benchmark']),
  );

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
    );
  }

  /// Session date (daily bars) or UTC instant of the bar open (intraday).
  final DateTime time;
  final double open;
  final double high;
  final double low;
  final double close;
  final int volume;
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
    this.familyHash,
  });

  factory StrategySummary.fromJson(Json j) => StrategySummary(
    id: j['id'] as String,
    name: j['name'] as String,
    version: j['version'] as String,
    status: j['status'] as String,
    direction: j['direction'] as String,
    scope: j['scope'] as String,
    path: j['path'] as String,
    familyHash: j['family_hash'] as String?,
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

  /// Family of the strategy for the trial counter (D62), when it has runs.
  final String? familyHash;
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

  bool get finished =>
      status == RunStatus.succeeded || status == RunStatus.failed || status == RunStatus.cancelled;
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
  const MarketSessions({required this.strategy, required this.dates});

  factory MarketSessions.fromJson(Json j) => MarketSessions(
    strategy: StrategyRef.partial(j['strategy'] as Json),
    dates: [for (final d in j['items'] as List<Object?>) _date(d)],
  );

  final StrategyRef strategy;
  final List<DateTime> dates;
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
  });

  factory RegimeSnapshot.fromJson(Json j) => RegimeSnapshot(
    sizeMultiplier: _double(j['size_multiplier']),
    unfavorable: j['unfavorable'] as int,
    conditions: j['conditions'] as int,
    vix: _doubleOrNull(j['vix']),
    vixMax: _double(j['vix_max']),
    indicesAbove: j['indices_above'] as int,
    indices: [for (final i in j['indices'] as List<Object?>) i as String],
    extensionAtr: _doubleOrNull(j['extension_atr']),
    extensionMax: _double(j['extension_max']),
    nextMacro: j['next_macro'] == null ? null : MacroEvent.fromJson(j['next_macro'] as Json),
  );

  /// SA multiplier of the session's sizes.
  final double sizeMultiplier;
  final int unfavorable;
  final int conditions;

  /// Null when unknown (blocks entries, D-1 regime).
  final double? vix;
  final double vixMax;
  final int indicesAbove;
  final List<String> indices;
  final double? extensionAtr;
  final double extensionMax;
  final MacroEvent? nextMacro;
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
      ext50: _double(j['ext50']),
      adr20: _double(j['adr20']),
      rs25: _double(j['rs25']),
      pivot: _double(j['pivot']),
      baseSessions: j['base_sessions'] as int,
      baseDepthAdr: _double(j['base_depth_adr']),
      earningsDate: earnings == null ? null : _date(earnings['date']),
      earningsForm: earnings?['form'] as String?,
      checks: [for (final c in j['checks'] as List<Object?>) RuleCheck.fromJson(c as Json)],
    );
  }

  final int rank;
  final String symbol;
  final String instrumentId;
  final List<String> scans;

  /// Extension above the SMA50, in ATR.
  final double ext50;

  /// Average daily range over 20 sessions, in percent.
  final double adr20;

  /// Relative strength over 25 sessions, as a ratio.
  final double rs25;
  final double pivot;
  final int baseSessions;

  /// Depth of the base in ADR20.
  final double baseDepthAdr;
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
  });

  factory MarketSession.fromJson(Json j) => MarketSession(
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
