import '../../../core/api/models.dart';

/// Consecutive sessions with the same state; [value] null when it is unknown.
typedef StateSpan<T> = ({T? value, DateTime from, DateTime to});

/// A span ends where the next one starts, so that a strip has no gap.
List<StateSpan<T>> spansOf<T extends Object>(
  List<RegimePoint> points,
  T? Function(RegimePoint) state,
) {
  final out = <StateSpan<T>>[];
  for (final p in points) {
    final value = state(p);
    if (out.isNotEmpty) {
      final last = out.removeLast();
      out.add((value: last.value, from: last.from, to: p.session));
      if (last.value == value) continue;
    }
    out.add((value: value, from: p.session, to: p.session));
  }
  return out;
}

/// What a period says of the regime. The three conditions are those the strategy has: a
/// missing threshold leaves its count null.
class RegimeSummary {
  RegimeSummary(RunRegime regime, this.points)
    : highVix = _count(regime.vixMax, points, (p, t) => (p.vix ?? t) > t),
      lowParticipation = _count(
        regime.participationMin,
        points,
        (p, t) => (p.indicesAbove ?? t) < t,
      ),
      extended = _count(regime.extensionMax, points, (p, t) => (p.extensionAtr ?? t - 1) >= t) {
    for (final p in points) {
      bySize.update(p.sizeMax, (n) => n + 1, ifAbsent: () => 1);
      entries += p.entries;
      if (p.entries > 0) {
        entrySessions++;
        final low = p.sizeUsedMin, max = p.sizeMax;
        if (low != null && max != null && low < max) loweredSessions++;
      }
    }
  }

  static int? _count<T extends num>(
    T? threshold,
    List<RegimePoint> points,
    bool Function(RegimePoint, T) test,
  ) => threshold == null ? null : points.where((p) => test(p, threshold)).length;

  final List<RegimePoint> points;

  /// Sessions per largest size; the null key counts the blocked ones.
  final bySize = <double?, int>{};

  /// Sessions with each unfavourable condition. They can add up in the same session.
  final int? highVix;
  final int? lowParticipation;
  final int? extended;

  int entries = 0;
  int entrySessions = 0;

  /// Sessions with entries where the session note lowered at least one size.
  int loweredSessions = 0;

  int get sessions => points.length;

  double share(int count) => points.isEmpty ? 0 : count / points.length;

  /// Sessions whose largest size passes [test]; blocked sessions never do.
  int sessionsWhere(bool Function(double size) test) =>
      bySize.entries.fold(0, (s, e) => s + (e.key != null && test(e.key!) ? e.value : 0));
}

/// One summary per calendar year, oldest first.
Map<int, RegimeSummary> regimeByYear(RunRegime regime) {
  final years = <int, List<RegimePoint>>{};
  for (final p in regime.points) {
    years.putIfAbsent(p.session.year, () => []).add(p);
  }
  return {for (final y in years.keys.toList()..sort()) y: RegimeSummary(regime, years[y]!)};
}
