import '../generated/noam_api_client.dart';
import '../models.dart';
import 'replay_api.dart';
import 'replay_models.dart';

/// [ReplayApi] against the backend (ADR 0107): every write gives back the whole state, as far as
/// the server has revealed it.
class HttpReplayApi implements ReplayApi {
  HttpReplayApi(this._client, this._guard);

  final NoamApiClient _client;
  final Future<T> Function<T>(Future<T> Function() call) _guard;

  Future<ReplayState> _state(Future<Object?> Function() call) =>
      _guard(() async => ReplayState.fromJson(await call() as Json));

  @override
  Future<List<ReplaySummary>> listReplays() => _guard(() async {
    final json = await _client.listReplays() as Json;
    return [for (final r in json['items'] as List<Object?>) ReplaySummary.fromJson(r as Json)];
  });

  @override
  Future<ReplayState> getReplay(String id) => _state(() => _client.getReplay(replayId: id));

  @override
  Future<ReplayState> next(String id) =>
      _state(() => _client.nextReplayStep(replayId: id, body: const <String, Object?>{}));

  @override
  Future<ReplayState> advance(String id) =>
      _state(() => _client.advanceReplay(replayId: id, body: const <String, Object?>{}));

  @override
  Future<ReplayState> disarm(String id, String alertId) =>
      _state(() => _client.disarmReplayAlert(replayId: id, alertId: int.parse(alertId)));

  @override
  Future<ReplayState> addMark(String id, NewReplayMark mark) =>
      _state(() => _client.addReplayMark(replayId: id, body: mark.toJson()));

  @override
  Future<ReplayState> deleteMark(String id, String markId) =>
      _state(() => _client.deleteReplayMark(replayId: id, markId: int.parse(markId)));

  @override
  Future<ReplayState> decide(String id, IntradayDecision decision) =>
      _state(() => _client.decideReplay(replayId: id, body: decision.toJson()));
}
