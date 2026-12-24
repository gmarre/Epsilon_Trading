import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/breakout_api.dart';

final breakoutApiProvider = Provider<BreakoutCheckApi>(
  (ref) => ref.watch(noamApiProvider).breakouts,
);

final breakoutListProvider = FutureProvider.autoDispose<List<BreakoutCheckItem>>(
  (ref) => ref.watch(breakoutApiProvider).listChecks(),
);

final breakoutCheckProvider = FutureProvider.autoDispose.family<BreakoutCheck, String>(
  (ref, id) => ref.watch(breakoutApiProvider).getCheck(id),
);

/// The next chart to judge after [id] in the order of the draw, else the first one left; null
/// once all are judged.
String? nextToJudge(List<BreakoutCheckItem> items, [String? id]) {
  final at = id == null ? -1 : items.indexWhere((i) => i.id == id);
  for (final i in [...items.skip(at + 1), ...items.take(at + 1)]) {
    if (i.verdict == null && i.id != id) return i.id;
  }
  return null;
}
