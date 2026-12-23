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

  test('a ready setup needs its line and the last session', () async {
    var s = await api.next(id);
    s = await api.next(id);
    await expectLater(
      api.addMark(id, NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!)),
      throwsA(isA<RefusedException>()),
    );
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
    expect(s.marks.single.kind, ReplayMarkKind.consolidationStart);
    expect(s.marks.single.position, 2);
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

    // Drawn again on a later session: the earlier one stays, for what was in sight then.
    s = await api.next(id);
    s = await api.addMark(id, support(s, DrawnSlot.support, 3));
    expect(s.marks, hasLength(3));
    expect(s.supports, hasLength(2));
    expect(s.supports[DrawnSlot.support]!.$1.point.session, s.bars[s.bars.length - 3].bar.time);

    // The type of a line is that of its mark.
    await expectLater(
      api.addMark(id, support(s, DrawnSlot.resistance)),
      throwsA(isA<RefusedException>()),
    );
    s = await api.addMark(
      id,
      NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!, line: lineOf(s)),
    );
    expect(s.pendingSetup!.slot, DrawnSlot.resistance);
    expect(s.supports, hasLength(2));
  });

  test('the session after a ready setup comes in 5 minutes, one candle at a time', () async {
    var s = await api.next(id);
    for (var i = 0; i < 5; i++) {
      s = await api.next(id);
    }
    s = await api.addMark(
      id,
      NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!, line: lineOf(s)),
    );
    expect(s.pendingSetup, isNotNull);
    // Each end keeps its date, its price and what the magnet did.
    final (a, b) = s.pendingSetup!.line!;
    final drawn = lineOf(s);
    expect((a.point, a.snapped), (drawn.$1.point, true));
    expect((b.point, b.snapped), (drawn.$2.point, false));
    final before = s.revealed;
    s = await api.next(id);
    final day = s.intraday!;
    expect(day.bars, isEmpty);
    expect(day.session, s.nextSession);
    expect(s.revealed, before, reason: 'the daily candle of the session stays hidden');
    expect(s.openSetup!.kind, ReplayMarkKind.setupReady);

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

  test('a whole session undecided is refused, then « no entry » closes it', () async {
    var s = await api.next(id);
    s = await api.next(id);
    s = await api.addMark(
      id,
      NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!, line: lineOf(s)),
    );
    s = await api.next(id);
    for (var k = 0; k < s.intraday!.slots; k++) {
      s = await api.next(id);
    }
    expect(s.intraday!.complete, isTrue);
    final day = s.intraday!.bars;
    await expectLater(api.next(id), throwsA(isA<RefusedException>()));
    s = await api.decide(id, const IntradayDecision.noEntry());
    s = await api.next(id);
    final daily = s.bars.last.bar;
    expect(daily.close, day.last.close);
    expect(daily.high, day.map((b) => b.high).reduce(math.max));
    expect(daily.low, day.map((b) => b.low).reduce(math.min));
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
    s = await api.addMark(
      id,
      NewReplayMark(kind: ReplayMarkKind.setupReady, session: s.current!, line: lineOf(s)),
    );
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
