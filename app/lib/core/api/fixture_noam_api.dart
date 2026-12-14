import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart' show FlutterError;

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
  Future<List<RunSummary>> listRuns() async {
    final json = await _get('runs.json');
    final runs = [for (final r in json['items'] as List<Object?>) RunSummary.fromJson(r as Json)];
    return runs..sort((a, b) => b.createdAt.compareTo(a.createdAt));
  }

  @override
  Future<RunDetail> getRun(String runId) async =>
      RunDetail.fromJson(await _get('runs/${_id(runId)}.json'));

  @override
  Future<List<Trade>> getRunTrades(String runId) async {
    final json = await _get('runs/${_id(runId)}.trades.json');
    return [for (final t in json['items'] as List<Object?>) Trade.fromJson(t as Json)];
  }

  @override
  Future<List<EquityPoint>> getRunEquity(String runId) async {
    final json = await _get('runs/${_id(runId)}.equity.json');
    return [for (final p in json['points'] as List<Object?>) EquityPoint.fromJson(p as Json)];
  }

  @override
  Future<FunnelStats> getRunFunnel(String runId) async =>
      FunnelStats.fromJson(await _get('runs/${_id(runId)}.funnel.json'));

  @override
  Future<BarSeries> getBars(String instrumentId, {required Timeframe tf}) async =>
      BarSeries.fromJson(await _get('instruments/${_id(instrumentId)}.bars_${tf.wire}.json'));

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
