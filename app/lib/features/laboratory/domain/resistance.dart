import 'dart:math' as math;

import '../../../core/api/lab/lab_models.dart';

/// Where a resistance leans: the top of the body of a candle, not its wick (D84).
double bodyTop(SetupBar b) => math.max(b.bar.open, b.bar.close);

/// Where a support leans: the bottom of the body of a candle, not its wick.
double bodyBottom(SetupBar b) => math.min(b.bar.open, b.bar.close);

/// Position of [session] in the chart; its length for D, the session after the last bar.
int? indexOf(List<SetupBar> bars, DateTime session) {
  final i = bars.indexWhere((b) => b.bar.time == session);
  return i < 0 ? null : i;
}

/// Price at position [index] of the line through two points, straight by session (not by
/// calendar day); null when a point is out of the chart or both are on the same session.
double? lineAt(List<SetupBar> bars, LinePoint from, LinePoint to, int index) {
  final a = indexOf(bars, from.session), b = indexOf(bars, to.session);
  if (a == null || b == null || a == b) return null;
  return from.price + (to.price - from.price) * (index - a) / (b - a);
}

/// Price of the line at D.
double? lineAtD(List<SetupBar> bars, LinePoint from, LinePoint to) =>
    lineAt(bars, from, to, bars.length);

/// Horizontal pivot: the highest wick or body of the last sessions (ADR 0032 and 0033).
enum SetupPivot {
  wicks3(3, 'mèches'),
  bodies3(3, 'corps'),
  wicks5(5, 'mèches'),
  bodies5(5, 'corps');

  const SetupPivot(this.sessions, this.side);
  final int sessions;
  final String side;

  bool get onBodies => this == bodies3 || this == bodies5;
  String get label => '$sessions séances, $side';
  String get shortLabel => '$sessions $side';

  /// On bars up to D−1, as the engine does.
  double of(List<SetupBar> bars) => bars
      .skip(math.max(0, bars.length - sessions))
      .map((b) => onBodies ? bodyTop(b) : b.bar.high)
      .reduce(math.max);
}
