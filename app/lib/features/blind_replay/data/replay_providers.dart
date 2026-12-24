import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/replay_api.dart';
import '../../../core/api/lab/replay_models.dart';
import '../../../core/api/noam_api.dart';

final replayApiProvider = Provider<ReplayApi>((ref) => ref.watch(noamApiProvider).replay);

final replayListProvider = FutureProvider.autoDispose<List<ReplaySummary>>(
  (ref) => ref.watch(replayApiProvider).listReplays(),
);

/// One replay as the server has revealed it. Every gesture goes to the server, one at a time, and
/// the state it gives back replaces the shown one: the application never moves on by itself.
final replayProvider = AsyncNotifierProvider.autoDispose
    .family<ReplayController, ReplayState, String>(ReplayController.new);

class ReplayController extends AsyncNotifier<ReplayState> {
  ReplayController(this.id);

  final String id;

  /// The last refusal, shown until the next gesture. With [busy], read by the screen after each
  /// call: neither changes the state.
  String? error;

  /// True while a request is out: a key held down sends one step, not ten.
  bool busy = false;

  @override
  Future<ReplayState> build() => ref.watch(replayApiProvider).getReplay(id);

  Future<bool> _send(Future<ReplayState> Function(ReplayApi api) call) async {
    if (busy || !state.hasValue) return false;
    busy = true;
    error = null;
    try {
      final next = await call(ref.read(replayApiProvider));
      if (!ref.mounted) return false;
      state = AsyncData(next);
      ref.invalidate(replayListProvider);
      return true;
    } on NoamApiException catch (e) {
      if (!ref.mounted) return false;
      error = e.message;
      return false;
    } finally {
      busy = false;
    }
  }

  /// One more candle, daily or of 5 minutes.
  Future<bool> next() => _send((api) => api.next(id));

  /// To the first crossing of an armed alert, else to the end of the session.
  Future<bool> advance() => _send((api) => api.advance(id));

  Future<bool> disarm(String alertId) => _send((api) => api.disarm(id, alertId));

  Future<bool> mark(NewReplayMark mark) => _send((api) => api.addMark(id, mark));

  Future<bool> unmark(String markId) => _send((api) => api.deleteMark(id, markId));

  Future<bool> decide(IntradayDecision decision) => _send((api) => api.decide(id, decision));
}
