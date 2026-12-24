import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart' show FlutterError;

import 'lab/breakout_api.dart';
import 'lab/fabricated_replay_api.dart';
import 'lab/fixture_lab_api.dart';
import 'models.dart';
import 'noam_api.dart';
import 'simulated_job.dart';

/// [NoamApi] reading the JSON fixtures of `assets/fixtures/api/` (see the README there).
///
/// Data are illustrative. [latency] simulates the network so that loading states
/// show up in the app; tests leave it at zero.
class FixtureNoamApi implements NoamApi {
  FixtureNoamApi({
    AssetBundle? bundle,
    this.latency = Duration.zero,
    this.jobTick = const Duration(milliseconds: 250),
  }) : _bundle = bundle ?? rootBundle;

  static const root = 'assets/fixtures/api';
  static final _validId = RegExp(r'^[A-Za-z0-9_.:-]+$');

  final AssetBundle _bundle;
  final Duration latency;

  /// Interval between two messages of a simulated job (60 messages per job).
  final Duration jobTick;

  final _jobs = <String, SimulatedJob>{};

  @override
  String get sourceLabel => 'API factice · données d\'illustration';

  @override
  bool get isIllustrative => true;

  @override
  late final FixtureLabApi lab = FixtureLabApi(_get);

  @override
  late final FabricatedReplayApi replay = FabricatedReplayApi(latency: latency);

  @override
  late final BreakoutCheckApi breakouts = FabricatedBreakoutCheckApi(latency: latency);

  @override
  Future<List<RunSummary>> listRuns() async {
    final json = await _get('runs.json');
    final runs = [for (final r in json['items'] as List<Object?>) RunSummary.fromJson(r as Json)];
    return runs..sort((a, b) => b.createdAt.compareTo(a.createdAt));
  }

  @override
  Future<RunDetail> getRun(String runId) async =>
      RunDetail.fromJson(await _get('runs/${_id(runId)}.json'));

  @override
  Future<RunComparison> compareRuns(List<String> runIds) async {
    final runs = <RunDetail>[];
    final skipped = <({String id, String reason})>[];
    for (final id in {...runIds}) {
      try {
        final run = await getRun(id);
        if (run.reference == null) {
          skipped.add((id: id, reason: 'pas de résultats chiffrés (${run.summary.status.name})'));
        } else {
          runs.add(run);
        }
      } on NotFoundException {
        skipped.add((id: id, reason: 'run introuvable'));
      }
    }
    return RunComparison(runs: runs, skipped: skipped);
  }

  @override
  Future<List<Trade>> getRunTrades(String runId, {RunProfile? profile}) async {
    final json = await _get('runs/${_id(runId)}${_suffix(profile)}.trades.json');
    return [for (final t in json['items'] as List<Object?>) Trade.fromJson(t as Json)];
  }

  @override
  Future<List<EquityPoint>> getRunEquity(String runId, {RunProfile? profile}) async {
    final json = await _get('runs/${_id(runId)}${_suffix(profile)}.equity.json');
    return [for (final p in json['points'] as List<Object?>) EquityPoint.fromJson(p as Json)];
  }

  @override
  Future<TradeReplay> getTradeReplay(String runId, String tradeId, {RunProfile? profile}) async {
    try {
      return TradeReplay.fromJson(
        await _get('runs/${_id(runId)}${_suffix(profile)}.trade_${_id(tradeId)}.replay.json'),
      );
    } on NotFoundException {
      throw NotFoundException(
        'Pas de bougies pour le trade $tradeId du run #$runId. Données d\'illustration : trades '
        '${replayFixtures.join(', ')} des runs #125 et #128, en risque constant.',
      );
    }
  }

  /// Trades of the fixtures with a replay, the MM10 follow-up of D80 first.
  static const replayFixtures = ['0042', '0013', '0026', '0035'];

  @override
  Future<RunRegime> getRunRegime(String runId) async {
    try {
      return RunRegime.fromJson(await _get('runs/${_id(runId)}.regime.json'));
    } on NotFoundException {
      throw NotFoundException(
        'Pas de régime pour le run #$runId (données d\'illustration : runs #125 et #128).',
      );
    }
  }

  @override
  Future<FunnelStats> getRunFunnel(String runId) async =>
      FunnelStats.fromJson(await _get('runs/${_id(runId)}.funnel.json'));

  @override
  Future<BarSeries> getBars(
    String instrumentId, {
    required Timeframe tf,
    PriceScale prices = PriceScale.session,
    DateTime? from, // the fixtures hold a few sessions: all are returned
  }) async {
    final json = await _get('instruments/${_id(instrumentId)}.bars_${tf.wire}.json');
    final series = BarSeries.fromJson(json);
    // Files marked `raw` keep the vendor values: the scales are derived here, as the
    // backend does from daily_raw, the corrections (D63) and the splits (ADR 0009).
    if (json['prices'] != 'raw') return series;
    final detail = await getInstrument(instrumentId);
    return BarSeries(
      instrumentId: series.instrumentId,
      symbol: series.symbol,
      timeframe: series.timeframe,
      bars: [
        for (final b in series.bars)
          rescale(
            correct(b, detail.corrections),
            prices == PriceScale.adjusted ? splitDivisor(b.time, detail.splits) : 1,
          ),
      ],
    );
  }

  /// [bar] with the corrections of its session applied.
  static Bar correct(Bar bar, List<DataCorrection> corrections) {
    final day = DateTime.utc(bar.time.year, bar.time.month, bar.time.day);
    var b = bar;
    for (final c in corrections.where((c) => c.date == day)) {
      b = Bar(
        time: b.time,
        open: c.field == 'open' ? c.corrected : b.open,
        high: c.field == 'high' ? c.corrected : b.high,
        low: c.field == 'low' ? c.corrected : b.low,
        close: c.field == 'close' ? c.corrected : b.close,
        volume: c.field == 'volume' ? c.corrected.round() : b.volume,
        corrected: true, // marked, as the backend does (D63)
      );
    }
    return b;
  }

  static Bar rescale(Bar b, double divisor) => divisor == 1
      ? b
      : Bar(
          time: b.time,
          open: _cents(b.open / divisor),
          high: _cents(b.high / divisor),
          low: _cents(b.low / divisor),
          close: _cents(b.close / divisor),
          volume: (b.volume * divisor).round(),
          corrected: b.corrected,
        );

  static double _cents(double v) => (v * 100).roundToDouble() / 100;

  @override
  Future<List<InstrumentRef>> searchInstruments(String query) async {
    final json = await _get('instruments.json');
    final q = query.trim().toLowerCase();
    return [
      for (final i in json['items'] as List<Object?>)
        if (q.isEmpty ||
            ((i as Json)['symbol'] as String).toLowerCase().contains(q) ||
            (i['name'] as String).toLowerCase().contains(q))
          InstrumentRef.fromJson(i as Json),
    ];
  }

  @override
  Future<InstrumentDetail> getInstrument(String instrumentId) async =>
      InstrumentDetail.fromJson(await _get('instruments/${_id(instrumentId)}.json'));

  @override
  Future<DataStatus> getDataStatus() async {
    final status = DataStatus.fromJson(await _get('data/status.json'));
    final check = _lastCheck;
    if (check == null) return status;
    return DataStatus(
      dataRoot: status.dataRoot,
      updatedAt: status.updatedAt,
      sessions: status.sessions,
      from: status.from,
      to: status.to,
      minuteSizeGb: status.minuteSizeGb,
      minuteBars: status.minuteBars,
      instruments: status.instruments,
      delistedIncluded: status.delistedIncluded,
      earnings: status.earnings,
      earningsForms: status.earningsForms,
      macroEvents: status.macroEvents,
      macroTypes: status.macroTypes,
      integrity: check,
      quality: status.quality,
    );
  }

  IntegrityReport? _lastCheck;

  @override
  Future<IntegrityReport> verifyData() async {
    // A few ticks of work, then the same verdict as the last real check.
    await Future<void>.delayed(jobTick * 6);
    final status = DataStatus.fromJson(await _get('data/status.json'));
    return _lastCheck = IntegrityReport(
      ok: status.integrity.ok,
      checkedAt: DateTime.now().toUtc(),
      problems: status.integrity.problems,
    );
  }

  @override
  Future<List<StrategySummary>> listStrategies() async {
    final json = await _get('strategies.json');
    return [for (final s in json['items'] as List<Object?>) StrategySummary.fromJson(s as Json)];
  }

  @override
  Future<StrategyDetail> getStrategy(String strategyId) async =>
      StrategyDetail.fromJson(await _get('strategies/${_id(strategyId)}.json'));

  @override
  Future<Json> getStrategySchema() => _get('strategy_schema.json');

  @override
  bool get canSaveStrategies => false;

  static const _readOnly = NoamApiException(
    'L\'API factice n\'enregistre pas les stratégies : lancer `noam serve`.',
  );

  @override
  Future<StrategyCheck> checkStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  }) async => throw _readOnly;

  @override
  Future<StrategyDetail> saveStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  }) async => throw _readOnly;

  @override
  Future<StrategyDetail> createStrategy(
    String sourceId, {
    required String baseHash,
    required Json document,
    required String readme,
  }) async => throw _readOnly;

  @override
  Future<String> downloadStrategyFile(String strategyId) async =>
      (await getStrategy(strategyId)).yaml;

  @override
  Future<LaunchedRun> createRun(RunRequest request) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    final ranges = [request.train, request.test, request.validation];
    for (var i = 0; i < ranges.length; i++) {
      if (ranges[i].from.isAfter(ranges[i].to) ||
          (i > 0 && !ranges[i - 1].to.isBefore(ranges[i].from))) {
        throw const NoamApiException(
          'Périodes invalides : entraînement, test et validation doivent se suivre sans se '
          'chevaucher.',
        );
      }
    }
    if (request.touched.contains(ResearchPeriod.validation) && !request.unlockValidation) {
      throw const NoamApiException('Validation verrouillée : --unlock-validation requis.');
    }
    final runs = await listRuns();
    final next =
        runs.map((r) => int.tryParse(r.id) ?? 0).fold(0, (a, b) => a > b ? a : b) +
        1 +
        _jobs.length;
    final runId = '$next';
    final job = SimulatedJob(request: request, runId: runId, jobId: 'job-$runId');
    _jobs[job.jobId] = job;
    return LaunchedRun(runId: runId, jobId: job.jobId);
  }

  @override
  Stream<JobProgress> watchJob(String jobId) {
    final job = _jobs[jobId];
    if (job == null) return Stream.error(NotFoundException('job inconnu : $jobId'));
    return job.run(jobTick);
  }

  @override
  Future<void> cancelJob(String jobId) async => _jobs[jobId]?.cancel();

  @override
  Future<MarketSessions> listMarketSessions() async =>
      MarketSessions.fromJson(await _get('market/sessions.json'));

  @override
  Future<MarketSession> getMarketSession(DateTime date) async => MarketSession.fromJson(
    await _get('market/sessions/${date.toIso8601String().substring(0, 10)}.json'),
  );

  @override
  Future<FunnelSensitivity> getFunnelSensitivity(String strategyId) async =>
      FunnelSensitivity.fromJson(await _get('strategies/${_id(strategyId)}.sensitivity.json'));

  @override
  Future<RunVerdict> getRunVerdict(String runId) async {
    try {
      return RunVerdict.fromJson(await _get('runs/${_id(runId)}.verdict.json'));
    } on NotFoundException {
      throw NotFoundException(
        'Pas de verdict pour le run #$runId (données d\'illustration : run #125 seulement).',
      );
    }
  }

  @override
  Future<RunDiagnostic> getRunDiagnostic(String runId) async {
    final path = 'runs/${_id(runId)}.diagnostic.json';
    try {
      return RunDiagnostic.fromJson(await _get(path));
    } on NotFoundException {
      throw NotFoundException(
        'Pas de diagnostic pour le run #$runId (données d\'illustration : run #125 seulement).',
      );
    }
  }

  /// Trials of the family taken by the variants launched here (the fixtures do not change).
  int _variantTrials = 0;

  @override
  Future<LaunchedVariants> launchDiagnosticVariants(String runId, List<String> proposalIds) async {
    final d = await getRunDiagnostic(runId);
    final ids = proposalIds.toSet();
    for (final id in ids) {
      if (d.proposal(id) == null) throw NotFoundException('proposition inconnue : $id');
    }
    final used = d.trials.used + _variantTrials;
    if (ids.isEmpty || used + ids.length > d.trials.max) {
      throw RefusedException(
        'Budget d\'essais de la famille ${d.trials.family} : $used / ${d.trials.max} utilisés, '
        '${ids.length} demandés.',
        statusCode: 409,
      );
    }
    final variants = <LaunchedVariant>[];
    for (final (i, id) in ids.indexed) {
      final launched = await createRun(
        RunRequest(
          strategyId: '${d.strategy.id}_d${d.runId}_${i + 1}',
          strategyVersion: '1.0.0',
          capital: 28000, // D76: reference capital
          costMultiplier: 1,
          engine: EngineMode.fast,
          warmupSessions: 252,
          train: DateRange(DateTime.utc(2018), DateTime.utc(2022, 12, 31)),
          test: DateRange(DateTime.utc(2023), DateTime.utc(2024, 12, 31)),
          validation: DateRange(DateTime.utc(2025), DateTime.utc(2026, 12, 31)),
          includeTest: true,
          unlockValidation: false,
        ),
      );
      variants.add(
        LaunchedVariant(
          proposalId: id,
          strategyId: '${d.strategy.id}_d${d.runId}_${i + 1}',
          runId: launched.runId,
          jobId: launched.jobId,
        ),
      );
    }
    _variantTrials += ids.length;
    return LaunchedVariants(
      variants: variants,
      trials: FamilyTrials(family: d.trials.family, used: used + ids.length, max: d.trials.max),
    );
  }

  /// The fixture runs have constant risk as their reference profile (D77).
  static String _suffix(RunProfile? profile) => switch (profile) {
    null || RunProfile.constantRisk => '',
    RunProfile.defensive => '.defensive',
  };

  /// Ids become file names: refuse anything but a plain identifier, map `:` to `_`.
  String _id(String id) {
    if (!_validId.hasMatch(id)) throw NotFoundException('identifiant invalide : $id');
    return id.replaceAll(':', '_');
  }

  Future<Json> _get(String path) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    final ByteData bytes;
    try {
      // load + decode rather than loadString: no background isolate for large files.
      bytes = await _bundle.load('$root/$path');
    } on FlutterError {
      throw NotFoundException('ressource introuvable : $path');
    }
    return jsonDecode(
      utf8.decode(bytes.buffer.asUint8List(bytes.offsetInBytes, bytes.lengthInBytes)),
    ) as Json;
  }
}
