import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/lab/fabricated_replay_api.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/lab/replay_models.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/core/time/new_york.dart';

void main() {
  var clock = DateTime.utc(2026, 12, 21, 9);
  late FabricatedReplayApi api;
  late String id;

  setUp(() async {
    clock = DateTime.utc(2026, 12, 21, 9);
    api = FabricatedReplayApi(now: () => clock = clock.add(const Duration(seconds: 1)));
    id = (await api.listReplays()).first.id;
  });

  /// Nothing after the current session, and the context then the revealed candles only.
  void checkNoFuture(ReplayState s) {
    expect(s.bars.length, s.context + s.revealed);
    expect(s.context, FabricatedReplayApi.contextSessions);
    for (var i = 1; i < s.bars.length; i++) {
      expect(s.bars[i].bar.time.isAfter(s.bars[i - 1].bar.time), isTrue);
    }
    if (s.nextSession case final next?) {
      expect(s.bars.every((b) => b.bar.time.isBefore(next)), isTrue);
    }
    for (final m in s.marks) {
      expect(m.session.isAfter(s.current!), isFalse);
    }
  }

  (DrawnEnd, DrawnEnd) lineOf(ReplayState s) {
    final a = s.bars[s.bars.length - 5].bar, b = s.bars.last.bar;
    return (
      (point: (session: a.time, price: math.max(a.open, a.close)), snapped: true),
      (point: (session: b.time, price: b.high + 0.37), snapped: false),
    );
  }

  /// A flat line at [price], over the last five sessions.
  (DrawnEnd, DrawnEnd) flat(ReplayState s, double price) => (
    (point: (session: s.bars[s.bars.length - 5].bar.time, price: price), snapped: false),
    (point: (session: s.current!, price: price), snapped: false),
  );

  /// Far above any price of the replay: never crossed.
  double above(ReplayState s) => s.bars.map((b) => b.bar.high).reduce(math.max) * 3;

  Future<ReplayState> resistance(ReplayState s, (DrawnEnd, DrawnEnd) line) => api.addMark(
    id,
    NewReplayMark(kind: ReplayMarkKind.resistance, session: s.current!, line: line),
  );

  test('lists the replays, none started', () async {
    final all = await api.listReplays();
    expect(all, hasLength(6));
    expect(all.every((r) => r.status == ReplayStatus.fresh && r.revealed == 0), isTrue);
    expect(all.map((r) => r.id).toSet(), hasLength(6));
  });

  test('reveals one daily candle per step, never the future, to the end of the window', () async {
    var s = await api.getReplay(id);
    expect(s.revealed, 0);
    checkNoFuture(s);
    for (var i = 1; i <= FabricatedReplayApi.windowSessions; i++) {
      s = await api.next(id);
      expect(s.revealed, i);
      checkNoFuture(s);
    }
    expect(s.done, isTrue);
    await expectLater(api.next(id), throwsA(isA<RefusedException>()));
    expect((await api.listReplays()).first.status, ReplayStatus.done);
  });

  test('a ready setup is a judgment on the last session, without line; it opens nothing', () async {
    var s = await api.next(id);
    s = await api.next(id);
    await expectLater(
      api.addMark(
        id,
        NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!, line: lineOf(s)),
      ),
      throwsA(isA<RefusedException>()),
    );
    s = await api.addMark(id, NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!));
    expect(s.alerts, isEmpty);
    s = await api.next(id);
    expect(s.intraday, isNull);
    expect(s.revealed, 3);
    await expectLater(
      api.addMark(
        id,
        NewReplayMark(kind: ReplayMarkKind.missed, session: s.bars[s.bars.length - 2].bar.time),
      ),
      throwsA(isA<RefusedException>()),
    );
    s = await api.addMark(
      id,
      NewReplayMark(
        kind: ReplayMarkKind.consolidationStart,
        session: s.bars[s.bars.length - 2].bar.time,
      ),
    );
    expect(s.marks.last.kind, ReplayMarkKind.consolidationStart);
    expect(s.marks.last.position, 3);
  });

  test('a support is kept by role and session; the last one drawn is in force', () async {
    var s = await api.next(id);
    NewReplayMark support(ReplayState s, DrawnSlot slot, [int from = 5]) => NewReplayMark.support(
      session: s.current!,
      slot: slot,
      line: (
        (point: (session: s.bars[s.bars.length - from].bar.time, price: 10), snapped: true),
        (point: (session: s.current!, price: 11), snapped: false),
      ),
    );
    expect(support(s, DrawnSlot.support).toJson()['line'], {
      'kind': 'support',
      'role': 'consolidation_low',
      'start': isA<Map<String, Object?>>(),
      'end': isA<Map<String, Object?>>(),
    });
    await api.addMark(id, support(s, DrawnSlot.support, 7));
    await api.addMark(id, support(s, DrawnSlot.widerSupport));
    s = await api.addMark(id, support(s, DrawnSlot.support)); // replaces the first
    expect(s.marks.map((m) => m.slot), [DrawnSlot.widerSupport, DrawnSlot.support]);

    // Drawn again on a later session: the earlier one stays, for what was in sight then. The low
    // of the consolidation alone opens nothing in 5 minutes.
    s = await api.next(id);
    expect(s.intraday, isNull);
    s = await api.addMark(id, support(s, DrawnSlot.support, 3));
    expect(s.marks, hasLength(3));
    expect(s.supports, hasLength(2));
    expect(s.supports[DrawnSlot.support]!.$1.point.session, s.bars[s.bars.length - 3].bar.time);

    // The type of a line is that of its mark.
    await expectLater(
      api.addMark(id, support(s, DrawnSlot.resistance)),
      throwsA(isA<RefusedException>()),
    );
    s = await resistance(s, lineOf(s));
    expect(s.resistance!.slot, DrawnSlot.resistance);
    expect(s.supports, hasLength(2));
    // The low of the consolidation arms an alert, as the resistance: two armed.
    expect(s.alerts.map((a) => a.direction).toSet(), {AlertDirection.up, AlertDirection.down});
  });

  test('a resistance arms an alert: the next session comes in 5 minutes, empty', () async {
    var s = await api.next(id);
    for (var i = 0; i < 5; i++) {
      s = await api.next(id);
    }
    final drawn = lineOf(s);
    s = await resistance(s, drawn);
    // Each end keeps its date, its price and what the magnet did.
    final (a, b) = s.resistance!.line!;
    expect((a.point, a.snapped), (drawn.$1.point, true));
    expect((b.point, b.snapped), (drawn.$2.point, false));
    expect(s.watching, isTrue);
    // Never crossed below: drawn again far above, it replaces the first and its alert.
    s = await resistance(s, flat(s, above(s)));
    expect(s.marks.where((m) => m.kind == ReplayMarkKind.resistance), hasLength(1));
    expect(s.alerts.single.level, closeTo(above(s), 1e-9));
    expect(s.alerts.single.threshold, closeTo(above(s) + 0.01, 1e-9));
    final before = s.revealed;
    s = await api.next(id);
    final day = s.intraday!;
    expect(day.bars, isEmpty);
    expect(day.session, s.nextSession);
    expect(s.revealed, before, reason: 'the daily candle of the session stays hidden');
    expect(s.openSetup!.kind, ReplayMarkKind.resistance);
    expect(s.intraday!.alertId, s.alerts.single.id);

    s = await api.next(id);
    final first = s.intraday!.bars.single;
    final wall = newYorkWallClock(first.time);
    expect((wall.hour, wall.minute), (9, 30));
    for (var k = 2; k <= 6; k++) {
      s = await api.next(id);
      expect(s.intraday!.bars, hasLength(k));
      checkNoFuture(s);
    }

    // The setup of an open session stays.
    await expectLater(api.deleteMark(id, s.openSetup!.id), throwsA(isA<RefusedException>()));

    final bars = s.intraday!.bars;
    final entryBar = bars[3];
    await expectLater(
      api.decide(
        id,
        IntradayDecision.entry(time: entryBar.time, price: entryBar.high + 1, stop: entryBar.low),
      ),
      throwsA(isA<RefusedException>()),
    );
    final stop = s.intraday!.lowThrough(3)!;
    expect(stop, bars.take(4).map((b) => b.low).reduce(math.min));
    s = await api.decide(
      id,
      IntradayDecision.entry(time: entryBar.time, price: entryBar.high, stop: stop),
    );
    expect(s.intraday!.decision!.kind, DecisionKind.entry);
    expect(s.intraday!.decision!.revealed, 6);
    expect(s.intraday!.decision!.stop, stop);

    // Decided: the next step closes the session and gives its daily candle only.
    s = await api.next(id);
    expect(s.intraday, isNull);
    expect(s.revealed, before + 1);
    final daily = s.bars.last.bar;
    expect(daily.time, day.session);
    expect(daily.open, bars.first.open);
    expect(daily.high, greaterThanOrEqualTo(bars.map((b) => b.high).reduce(math.max)));
    expect(daily.low, lessThanOrEqualTo(bars.map((b) => b.low).reduce(math.min)));
    checkNoFuture(s);
  });

  test('a session without crossing ends by itself; the alert stays armed', () async {
    var s = await api.next(id);
    for (var i = 0; i < 4; i++) {
      s = await api.next(id);
    }
    s = await resistance(s, flat(s, above(s)));
    s = await api.next(id);
    for (var k = 0; k < s.intraday!.slots; k++) {
      s = await api.next(id);
    }
    expect(s.intraday!.complete, isTrue);
    final day = s.intraday!.bars;
    s = await api.next(id); // over: closed, its daily candle shown
    expect(s.intraday, isNull);
    final daily = s.bars.last.bar;
    expect(daily.close, day.last.close);
    expect(daily.high, day.map((b) => b.high).reduce(math.max));
    expect(daily.low, day.map((b) => b.low).reduce(math.min));
    expect(s.alerts, hasLength(1));
    // The next session opens in 5 minutes again; « avancer » runs it to its end.
    s = await api.next(id);
    expect(s.intraday!.bars, isEmpty);
    final before = s.revealed;
    s = await api.advance(id);
    expect(s.intraday, isNull);
    expect(s.revealed, before + 1);
    expect(s.alerts, hasLength(1));
  });

  test('advance stops on the crossing, never before 09:35, then E or N', () async {
    var s = await api.next(id);
    for (var i = 0; i < 4; i++) {
      s = await api.next(id);
    }
    s = await resistance(s, flat(s, 1)); // under every price: crossed at once
    s = await api.next(id);
    await expectLater(api.next(id).then((_) => api.advance(id)), completes);
    s = await api.getReplay(id);
    final day = s.intraday!;
    expect(day.bars, hasLength(2), reason: 'the 09:30 candle never triggers a resistance');
    expect(day.awaitingDecision, isTrue);
    expect(day.breakout!.time, day.bars[1].time);
    final wall = newYorkWallClock(day.breakout!.time!);
    expect((wall.hour, wall.minute), (9, 35));
    expect(s.alerts, isEmpty, reason: 'triggered');
    await expectLater(api.next(id), throwsA(isA<RefusedException>()));
    await expectLater(api.advance(id), throwsA(isA<RefusedException>()));
    s = await api.decide(id, const IntradayDecision.here());
    final d = s.intraday!.decision!;
    expect(d.time, day.bars[1].time);
    expect(d.price, day.bars[1].open, reason: 'opened above the line: at the open');
    expect(d.stop, day.lowThrough(1));
    expect(const IntradayDecision.here().toJson(), {'kind': 'entry'});
    s = await api.advance(id); // closes it: nothing more in 5 minutes
    expect(s.intraday, isNull);
  });

  test('the low of the consolidation alone: the daily candle, its break signalled', () async {
    var s = await api.next(id);
    for (var i = 0; i < 4; i++) {
      s = await api.next(id);
    }
    s = await api.addMark(
      id,
      NewReplayMark.support(session: s.current!, slot: DrawnSlot.support, line: flat(s, above(s))),
    );
    expect(s.watching, isFalse);
    final before = s.revealed;
    s = await api.next(id);
    expect(s.intraday, isNull);
    expect(s.revealed, before + 1);
    final cross = s.crossings.single;
    expect(cross.direction, AlertDirection.down);
    expect(cross.time, isNull);
    expect(s.alerts, isEmpty);
    s = await api.next(id);
    expect(s.crossings, isEmpty, reason: 'shown on its session only');
  });

  test('the break of the low of the consolidation is signalled; disarm', () async {
    var s = await api.next(id);
    for (var i = 0; i < 4; i++) {
      s = await api.next(id);
    }
    s = await resistance(s, flat(s, above(s)));
    s = await api.addMark(
      id,
      NewReplayMark.support(session: s.current!, slot: DrawnSlot.support, line: flat(s, above(s))),
    );
    s = await api.next(id);
    s = await api.advance(id); // a support over every price: broken at 09:30
    final day = s.intraday!;
    expect(day.bars, hasLength(1));
    expect(day.crossings.single.direction, AlertDirection.down);
    expect(day.awaitingDecision, isFalse);
    final up = s.alerts.single;
    expect(up.direction, AlertDirection.up);
    s = await api.disarm(id, up.id);
    expect(s.alerts, isEmpty);
    expect(s.resistance, isNotNull, reason: 'the line stays in sight');
    s = await api.advance(id);
    expect(s.intraday, isNull);
    s = await api.next(id);
    expect(s.intraday, isNull, reason: 'nothing armed any more');
  });

  test(
    'an anticipation: on the current session, stop under its close, entry at the next open',
    () async {
      var s = await api.next(id);
      s = await api.next(id);
      final close = s.bars.last.bar.close;
      await expectLater(
        api.addMark(id, NewReplayMark(kind: ReplayMarkKind.anticipation, session: s.current!)),
        throwsA(isA<RefusedException>()),
        reason: 'no stop',
      );
      await expectLater(
        api.addMark(id, NewReplayMark.anticipation(session: s.current!, stop: close + 0.01)),
        throwsA(isA<RefusedException>()),
        reason: 'a stop over the close',
      );
      await expectLater(
        api.addMark(
          id,
          NewReplayMark.anticipation(session: s.bars[s.bars.length - 2].bar.time, stop: close - 1),
        ),
        throwsA(isA<RefusedException>()),
        reason: 'not the current session',
      );
      s = await api.addMark(id, NewReplayMark.anticipation(session: s.current!, stop: close - 1));
      s = await api.addMark(id, NewReplayMark.anticipation(session: s.current!, stop: close - 0.5));
      final mark = s.marks.single;
      expect(mark.kind, ReplayMarkKind.anticipation);
      expect(mark.stop, close - 0.5, reason: 'the second replaces the first');
      expect(mark.entry, AnticipationEntry.nextOpen);
      expect(mark.position, 2);
      // Not a ready setup: the next step gives the daily candle, not 5 minutes.
      s = await api.next(id);
      expect(s.intraday, isNull);
      expect(s.revealed, 3);
    },
  );

  test('no entry, with or without a reason', () async {
    var s = await api.next(id);
    for (var i = 0; i < 4; i++) {
      s = await api.next(id);
    }
    s = await resistance(s, flat(s, above(s)));
    s = await api.next(id);
    s = await api.next(id);
    s = await api.decide(id, const IntradayDecision.noEntry());
    expect(s.intraday!.decision!.reason, isNull);
    s = await api.decide(id, const IntradayDecision.noEntry(reason: NoEntryReason.lowRvol));
    expect(s.intraday!.decision!.kind, DecisionKind.noEntry);
    expect(s.intraday!.decision!.reason, NoEntryReason.lowRvol);
    expect(const IntradayDecision.noEntry(reason: NoEntryReason.gapTooLarge).toJson(), {
      'kind': 'no_entry',
      'reason': 'gap_too_large',
    });
    expect(NoEntryReason.values.map((r) => r.wire), [
      'false_breakout',
      'low_rvol',
      'gap_too_large',
      'weak_market',
      'other',
    ]);
  });

  group('the models drop what the server should not have sent', () {
    Map<String, Object?> bar(String date, {String? revealedAt}) => {
      'time': date,
      'open': 1.0,
      'high': 2.0,
      'low': 0.5,
      'close': 1.5,
      'volume': 10,
      'ma10': null,
      'ma20': null,
      'ma50': null,
      'revealed_at': revealedAt,
    };

    test('candles past the revealed ones or on the next session', () {
      final s = ReplayState.fromJson({
        'id': 'x',
        'instrument_id': 'i',
        'ticker': 'T',
        'sessions': 40,
        'revealed': 1,
        'done': false,
        'next_session': '2019-01-04',
        'daily': [
          bar('2019-01-02'),
          bar('2019-01-03', revealedAt: '2026-12-21T09:00:00Z'),
          bar('2019-01-04', revealedAt: '2026-12-21T09:00:01Z'),
          bar('2019-01-07', revealedAt: '2026-12-21T09:00:02Z'),
        ],
        'marks': [
          {
            'id': 'm',
            'kind': 'missed',
            'session': '2019-01-07',
            'position': 3,
            'created_at': '2026-12-21T09:00:03Z',
          },
        ],
        'intraday': null,
      });
      expect(s.bars.map((b) => b.bar.time.day), [2, 3]);
      expect(s.revealed, 1);
      expect(s.marks, isEmpty);
    });
  });
}
