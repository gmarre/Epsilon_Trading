import 'dart:math' as math;

import '../../../core/api/models.dart';
import '../../../core/time/new_york.dart';

/// Width of a step of the replay.
enum ReplayStep { daily, intraday }

/// An instant of the replay: a whole session ([until] null), or a session up to [until].
///
/// Everything the screen shows is filtered by it, so that a step never tells what came
/// after.
class ReplayCursor {
  const ReplayCursor(this.session, [this.until]);

  /// New York date of the session.
  final DateTime session;

  /// End of the last bar seen, exclusive; null once the session is closed.
  final DateTime? until;

  /// Whether [instant] is already past.
  bool sees(DateTime instant) {
    final day = sessionOf(instant);
    if (day != session) return day.isBefore(session);
    final end = until;
    return end == null || instant.isBefore(end);
  }

  bool seesSession(DateTime day) => !day.isAfter(session);

  @override
  bool operator ==(Object other) =>
      other is ReplayCursor && other.session == session && other.until == until;

  @override
  int get hashCode => Object.hash(session, until);
}

/// New York date of a UTC instant.
DateTime sessionOf(DateTime instant) {
  final t = newYorkWallClock(instant);
  return DateTime.utc(t.year, t.month, t.day);
}

/// A stop order on the axis of a chart, cut at the cursor.
typedef StopSpan = ({StopOrder order, double from, double to, bool active});

/// The steps of a trade and its state at each of them. No drawing here.
class ReplayTimeline {
  ReplayTimeline(this.replay) {
    for (final b in replay.intraday) {
      _bySession.putIfAbsent(sessionOf(b.time), () => []).add(b);
    }
    final entry = replay.daily.indexWhere((b) => b.time == sessionOf(replay.trade.entryTime));
    firstShown = math.max(0, entry - sessionsBefore);
    // One session before the entry, to see what the decision was taken on.
    final first = math.max(0, entry - 1);
    daily = [for (final b in replay.daily.skip(first)) ReplayCursor(b.time)];
    intraday = [
      for (final day in _bySession.entries)
        for (var i = 0; i < day.value.length; i++)
          ReplayCursor(day.key, i + 1 < day.value.length ? day.value[i + 1].time : null),
    ];
  }

  static const barLength = Duration(minutes: 5);

  /// Daily bars drawn before the entry: the base that was broken, without squeezing the trade.
  static const sessionsBefore = 20;

  /// Index of the first daily bar drawn.
  late final int firstShown;

  final TradeReplay replay;
  final _bySession = <DateTime, List<Bar>>{};
  late final List<ReplayCursor> daily;
  late final List<ReplayCursor> intraday;

  List<ReplayCursor> steps(ReplayStep step) => step == ReplayStep.daily ? daily : intraday;

  /// Sessions held, entry session first.
  List<DateTime> get held => [..._bySession.keys];

  /// 5-minute bars of [session], empty when it has none.
  List<Bar> barsOf(DateTime session) => _bySession[session] ?? const [];

  /// Day of the trade (J1 is the entry session), null before the entry.
  int? dayOf(DateTime session) {
    final i = replay.daily.indexWhere((b) => b.time == session);
    final entry = replay.daily.indexWhere((b) => b.time == sessionOf(replay.trade.entryTime));
    return i < entry ? null : i - entry + 1;
  }

  /// First step of [step] that has seen [instant].
  int stepSeeing(ReplayStep step, DateTime instant) {
    final all = steps(step);
    final i = all.indexWhere((c) => c.sees(instant));
    return i < 0 ? all.length - 1 : i;
  }

  /// Step of [to] for the same moment as [cursor]: the close of its session in daily, the
  /// last 5-minute bar seen otherwise. Out of the sessions held: the nearest end.
  int convert(ReplayCursor cursor, ReplayStep to) {
    final all = steps(to);
    if (to == ReplayStep.daily) {
      return math.max(0, all.indexWhere((c) => c.session == cursor.session));
    }
    if (cursor.session.isBefore(all.first.session)) return 0;
    final i = all.indexOf(cursor);
    return i >= 0 ? i : all.length - 1;
  }

  // --- state at a cursor ----------------------------------------------------------------

  List<ReplayEvent> eventsAt(ReplayCursor c) => [
    for (final e in replay.events)
      if (c.sees(e.time)) e,
  ];

  /// Shares held.
  int heldAt(ReplayCursor c) => eventsAt(c).lastOrNull?.remaining ?? 0;

  /// Stop orders in force, highest price first.
  List<StopOrder> stopsAt(ReplayCursor c) => [
    for (final o in replay.stops)
      if (c.sees(o.from) && !(o.to != null && c.sees(o.to!))) o,
  ]..sort((a, b) => b.price.compareTo(a.price));

  List<FollowedSession> followAt(ReplayCursor c) => [
    for (final f in replay.follow)
      if (c.seesSession(f.session)) f,
  ];

  /// Result already taken by the sales, in R of the whole trade.
  double realizedAt(ReplayCursor c) {
    var sum = 0.0;
    for (final e in eventsAt(c)) {
      if (e.kind.sale && e.price != null) sum += e.qty! * replay.inR(e.price!);
    }
    return replay.trade.shares == 0 ? 0 : sum / replay.trade.shares;
  }

  /// Last price known.
  double? priceAt(ReplayCursor c) {
    final day = barsOf(c.session);
    if (c.until != null) return day.lastWhere((b) => c.sees(b.time)).close;
    return replay.daily.where((b) => b.time == c.session).firstOrNull?.close;
  }

  // --- places on the axis: bar i is centred on i, its width is 1 ----------------------------

  /// Place of [instant] on the daily axis: the fraction of its session already run.
  double dailyX(DateTime instant) {
    final day = sessionOf(instant);
    final i = replay.daily.indexWhere((b) => b.time == day);
    final bars = barsOf(day);
    if (bars.isEmpty) return i.toDouble();
    final open = bars.first.time, close = bars.last.time.add(barLength);
    final f = instant.difference(open).inSeconds / close.difference(open).inSeconds;
    return i - 0.5 + f.clamp(0.0, 1.0);
  }

  /// Place of [instant] on the axis of its session, in 5-minute bars.
  double intradayX(DateTime instant) =>
      instant.difference(barsOf(sessionOf(instant)).first.time).inSeconds / barLength.inSeconds -
      0.5;

  /// The stop orders seen at [c], cut at it, on the axis of [step]. In 5 minutes, only the
  /// part of the session of the cursor.
  List<StopSpan> spansAt(ReplayCursor c, ReplayStep step) {
    final out = <StopSpan>[];
    for (final o in replay.stops) {
      if (!c.sees(o.from)) continue;
      final ended = o.to != null && c.sees(o.to!);
      if (step == ReplayStep.daily) {
        final now = replay.daily.indexWhere((b) => b.time == c.session) + 0.5;
        out.add((order: o, from: dailyX(o.from), to: ended ? dailyX(o.to!) : now, active: !ended));
        continue;
      }
      if (ended && sessionOf(o.to!).isBefore(c.session)) continue;
      final count = barsOf(c.session).where((b) => c.sees(b.time)).length;
      out.add((
        order: o,
        from: sessionOf(o.from) == c.session ? intradayX(o.from) : -0.5,
        to: ended ? intradayX(o.to!) : count - 0.5,
        active: !ended,
      ));
    }
    return out;
  }
}
