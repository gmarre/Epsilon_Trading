import '../noam_api.dart';
import 'replay_models.dart';

/// The replay review (`/lab/replays`, D88, ADR 0106), on the training only. The server holds the
/// position and times each reveal: every write gives back the whole state. Refusals come as
/// [RefusedException], an unknown replay as [NotFoundException].
abstract interface class ReplayApi {
  /// `GET /lab/replays`.
  Future<List<ReplaySummary>> listReplays();

  /// `GET /lab/replays/{id}`.
  Future<ReplayState> getReplay(String id);

  /// `POST /lab/replays/{id}/next`: one more candle, daily or of 5 minutes.
  Future<ReplayState> next(String id);

  /// `POST /lab/replays/{id}/advance`: « avancer jusqu'à l'alerte » in the open session in 5
  /// minutes, up to the first crossing, else to its end.
  Future<ReplayState> advance(String id);

  /// `POST /lab/replays/{id}/alerts/{alert_id}/disarm`.
  Future<ReplayState> disarm(String id, String alertId);

  /// `POST /lab/replays/{id}/marks`.
  Future<ReplayState> addMark(String id, NewReplayMark mark);

  /// `DELETE /lab/replays/{id}/marks/{mark_id}`.
  Future<ReplayState> deleteMark(String id, String markId);

  /// `PUT /lab/replays/{id}/decision`, on the open intraday session.
  Future<ReplayState> decide(String id, IntradayDecision decision);
}

/// Until the engine serves the replay (ADR 0106).
class UnservedReplayApi implements ReplayApi {
  const UnservedReplayApi();

  static const _message =
      'La revue en rejeu n\'est pas encore servie par l\'API (ADR 0106) : seule l\'API factice '
      'la montre, sur des données fabriquées.';

  Never _refuse() => throw const NotServedException(_message);

  @override
  Future<List<ReplaySummary>> listReplays() async => _refuse();

  @override
  Future<ReplayState> getReplay(String id) async => _refuse();

  @override
  Future<ReplayState> next(String id) async => _refuse();

  @override
  Future<ReplayState> advance(String id) async => _refuse();

  @override
  Future<ReplayState> disarm(String id, String alertId) async => _refuse();

  @override
  Future<ReplayState> addMark(String id, NewReplayMark mark) async => _refuse();

  @override
  Future<ReplayState> deleteMark(String id, String markId) async => _refuse();

  @override
  Future<ReplayState> decide(String id, IntradayDecision decision) async => _refuse();
}
