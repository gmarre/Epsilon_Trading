import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart' show FlutterError;

import 'models.dart';
import 'noam_api.dart';

/// [NoamApi] reading the JSON fixtures of `assets/fixtures/api/` (see the README there).
///
/// Data are illustrative. [latency] simulates the network so that loading states
/// show up in the app; tests leave it at zero.
class FixtureNoamApi implements NoamApi {
  FixtureNoamApi({AssetBundle? bundle, this.latency = Duration.zero})
    : _bundle = bundle ?? rootBundle;

  static const root = 'assets/fixtures/api';
  static final _validId = RegExp(r'^[A-Za-z0-9_.:-]+$');

  final AssetBundle _bundle;
  final Duration latency;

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
