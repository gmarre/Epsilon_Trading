import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import 'api_base.dart';
import 'generated/noam_api_client.dart';
import 'lab/breakout_api.dart';
import 'lab/http_lab_api.dart';
import 'lab/http_replay_api.dart';
import 'lab/replay_api.dart';
import 'models.dart';
import 'noam_api.dart';

/// [NoamApi] against the backend (`noam serve`; http://127.0.0.1:8000 by default, `/api` on
/// the VPS: see `api_base.dart`).
///
/// Requests go through [NoamApiClient], generated from `app/openapi.json`; answers are
/// read by the models of `models.dart`. The rules (D62 lock, trial counter, hard
/// rules) are applied by the backend: its refusals come back as [RefusedException]
/// with its message.
class HttpNoamApi implements NoamApi {
  HttpNoamApi(this.baseUri, {http.Client? client, WebSocketConnector? connect})
    : _client = NoamApiClient(baseUri, client: client),
      _connect = connect ?? WebSocketChannel.connect;

  final Uri baseUri;
  final NoamApiClient _client;
  final WebSocketConnector _connect;

  @override
  String get sourceLabel => isLoopback(baseUri)
      ? 'API locale · ${baseUri.authority}'
      : 'API · ${baseUri.authority}${baseUri.path}';

  @override
  bool get isIllustrative => false;

  @override
  late final HttpLabApi lab = HttpLabApi(_client, _guard);

  /// The replay review, served by the engine (ADR 0107).
  @override
  late final ReplayApi replay = HttpReplayApi(_client, _guard);

  /// The confirmation of the breakouts of the inventory (ADR 0108).
  @override
  late final BreakoutCheckApi breakouts = HttpBreakoutCheckApi(_client, _guard);

  /// Runs [call], turning the errors of the client into the exceptions of [NoamApi].
  Future<T> _guard<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on ApiResponseException catch (e) {
      throw switch (e.statusCode) {
        404 => NotFoundException(e.detail),
        403 || 409 || 422 => RefusedException(e.detail, statusCode: e.statusCode),
        _ => NoamApiException('Erreur ${e.statusCode} de l\'API : ${e.detail}'),
      };
    } on http.ClientException catch (e) {
      throw NoamApiException(
        isLoopback(baseUri)
            ? 'API locale injoignable (${baseUri.authority}) : lancer `noam serve`. ${e.message}'
            : 'API injoignable ($baseUri) : vérifier la connexion Tailscale et le service noam-api. ${e.message}',
      );
    }
  }

  @override
  Future<List<RunSummary>> listRuns() => _guard(() async {
    final json = await _client.listRuns() as Json;
    return [for (final r in json['items'] as List<Object?>) RunSummary.fromJson(r as Json)];
  });

  @override
  Future<RunDetail> getRun(String runId) =>
      _guard(() async => RunDetail.fromJson(await _client.getRun(runId: runId) as Json));

  @override
  Future<List<Trade>> getRunTrades(String runId, {RunProfile? profile}) => _guard(() async {
    final json = await _client.getRunTrades(runId: runId, profile: profile?.wire) as Json;
    return [for (final t in json['items'] as List<Object?>) Trade.fromJson(t as Json)];
  });

  @override
  Future<List<EquityPoint>> getRunEquity(String runId, {RunProfile? profile}) => _guard(() async {
    final json = await _client.getRunEquity(runId: runId, profile: profile?.wire) as Json;
    return [for (final p in json['points'] as List<Object?>) EquityPoint.fromJson(p as Json)];
  });

  @override
  Future<FunnelStats> getRunFunnel(String runId) =>
      _guard(() async => FunnelStats.fromJson(await _client.getRunFunnel(runId: runId) as Json));

  @override
  Future<List<StrategySummary>> listStrategies() => _guard(() async {
    final json = await _client.listStrategies() as Json;
    return [for (final s in json['items'] as List<Object?>) StrategySummary.fromJson(s as Json)];
  });

  @override
  Future<StrategyDetail> getStrategy(String strategyId) => _guard(
    () async => StrategyDetail.fromJson(await _client.getStrategy(strategyId: strategyId) as Json),
  );

  @override
  Future<Json> getStrategySchema() => _guard(() async => await _client.getStrategySchema() as Json);

  @override
  bool get canSaveStrategies => true;

  @override
  Future<StrategyCheck> checkStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  }) => _guard(() async {
    final json = await _client.validateStrategy(
      strategyId: strategyId,
      body: {'base_hash': baseHash, 'document': document},
    );
    return StrategyCheck.fromJson(json as Json);
  });

  @override
  Future<StrategyDetail> saveStrategy(
    String strategyId, {
    required String baseHash,
    required Json document,
  }) => _written(
    () => _client.saveStrategy(
      strategyId: strategyId,
      body: {'base_hash': baseHash, 'document': document},
    ),
  );

  @override
  Future<StrategyDetail> createStrategy(
    String sourceId, {
    required String baseHash,
    required Json document,
    required String readme,
  }) => _written(
    () => _client.createNewStrategy(
      body: {'source_id': sourceId, 'base_hash': baseHash, 'document': document, 'readme': readme},
    ),
  );

  /// A strategy written by the backend; a 422 carries the validator's issues.
  Future<StrategyDetail> _written(Future<Object?> Function() call) async {
    try {
      final json = await call();
      return StrategyDetail.fromJson((json as Json)['strategy'] as Json);
    } on ApiResponseException catch (e) {
      final body = e.body;
      if (e.statusCode == 422 && body is Json && body.containsKey('issues')) {
        final check = StrategyCheck.fromJson(body);
        final errors = check.issues.where((i) => i.isError).toList();
        throw StrategyRejectedException(
          errors.isEmpty
              ? 'Stratégie refusée par le validateur.'
              : errors.map((i) => '${i.where} : ${i.message}').join('\n'),
          check: check,
        );
      }
      return _guard(() => Future<StrategyDetail>.error(e));
    }
  }

  @override
  Future<String> downloadStrategyFile(String strategyId) =>
      _guard(() => _client.downloadStrategy(strategyId: strategyId));

  @override
  Future<LaunchedRun> createRun(RunRequest request) => _guard(() async {
    final json = await _client.createRun(body: request.toJson()) as Json;
    return LaunchedRun.fromJson(json);
  });

  @override
  Stream<JobProgress> watchJob(String jobId) async* {
    final uri = socketUri(baseUri, '/ws/jobs/${Uri.encodeComponent(jobId)}');
    final channel = _connect(uri);
    try {
      await channel.ready;
    } on Object catch (e) {
      throw NoamApiException('Suivi du job $jobId impossible : $e');
    }
    try {
      await for (final message in channel.stream) {
        yield JobProgress.fromJson(jsonDecode(message as String) as Json);
      }
      if (channel.closeCode == 4404) throw NotFoundException('job inconnu : $jobId');
    } finally {
      await channel.sink.close();
    }
  }

  @override
  Future<void> cancelJob(String jobId) => _guard(() => _client.cancelJob(jobId: jobId));

  @override
  Future<RunComparison> compareRuns(List<String> runIds) => _guard(
    () async => RunComparison.fromJson(await _client.compareRuns(ids: runIds.join(',')) as Json),
  );

  // --- market, instruments, data (read-only views of the engine outputs, ADR 0020) ------

  @override
  Future<BarSeries> getBars(
    String instrumentId, {
    required Timeframe tf,
    PriceScale prices = PriceScale.session,
    DateTime? from,
  }) => _guard(
    () async => BarSeries.fromJson(
      await _client.getBars(
        instrumentId: instrumentId,
        tf: tf.wire,
        prices: prices.wire,
        from: tf == Timeframe.d1 || from == null ? null : _isoDay(from),
      ) as Json,
    ),
  );

  @override
  Future<List<InstrumentRef>> searchInstruments(String query) => _guard(() async {
    final json = await _client.searchInstruments(q: query.trim()) as Json;
    return [for (final i in json['items'] as List<Object?>) InstrumentRef.fromJson(i as Json)];
  });

  @override
  Future<InstrumentDetail> getInstrument(String instrumentId) => _guard(
    () async =>
        InstrumentDetail.fromJson(await _client.getInstrument(instrumentId: instrumentId) as Json),
  );

  @override
  Future<DataStatus> getDataStatus() =>
      _guard(() async => DataStatus.fromJson(await _client.getDataStatus() as Json));

  @override
  Future<IntegrityReport> verifyData() =>
      _guard(() async => IntegrityReport.fromJson(await _client.verifyData() as Json));

  @override
  Future<MarketSessions> listMarketSessions() =>
      _guard(() async => MarketSessions.fromJson(await _client.listMarketSessions() as Json));

  @override
  Future<MarketSession> getMarketSession(DateTime date) => _guard(
    () async => MarketSession.fromJson(await _client.getMarketSession(day: _isoDay(date)) as Json),
  );

  @override
  Future<FunnelSensitivity> getFunnelSensitivity(String strategyId) => _guard(
    () async => FunnelSensitivity.fromJson(
      await _client.getStrategySensitivity(strategyId: strategyId) as Json,
    ),
  );

  @override
  Future<RunVerdict> getRunVerdict(String runId) =>
      _guard(() async => RunVerdict.fromJson(await _client.getRunVerdict(runId: runId) as Json));

  // Proposed by the app, computed later by the engine session: the contracts are in
  // assets/fixtures/README.md (ADR 0103).
  @override
  Future<TradeReplay> getTradeReplay(String runId, String tradeId, {RunProfile? profile}) async =>
      throw const NotServedException(
        'Trade en bougies : pas encore servi par l\'API locale (contrat proposé, ADR 0103).',
      );

  @override
  Future<RunRegime> getRunRegime(String runId) async => throw const NotServedException(
    'Régime dans le temps : pas encore servi par l\'API locale (contrat proposé, ADR 0103).',
  );

  // The diagnostic is computed after P1-17: the contract is in assets/fixtures/README.md.
  @override
  Future<RunDiagnostic> getRunDiagnostic(String runId) async => throw const NotServedException(
    'Diagnostic : pas encore servi par l\'API locale (P1-18, après le premier verdict P1-17).',
  );

  @override
  Future<LaunchedVariants> launchDiagnosticVariants(String runId, List<String> proposalIds) async =>
      throw const NotServedException(
        'Variantes du diagnostic : pas encore servies par l\'API locale (P1-18).',
      );
}

String _isoDay(DateTime d) => d.toIso8601String().substring(0, 10);

/// Opens a WebSocket (injected in tests).
typedef WebSocketConnector = WebSocketChannel Function(Uri uri);
