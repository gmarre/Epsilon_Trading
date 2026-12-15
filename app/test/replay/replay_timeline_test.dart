import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/features/replay/domain/replay_timeline.dart';
import 'package:noam_app/features/replay/presentation/replay_chart.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final api = FixtureNoamApi();

  group('every replay fixture', () {
    for (final run in ['125', '128']) {
      for (final id in FixtureNoamApi.replayFixtures) {
        test('$run/$id: coherent at every step', () async {
          final replay = await api.getTradeReplay(run, id);
          final t = ReplayTimeline(replay);
          final listed = (await api.getRunTrades(run)).singleWhere((x) => x.tradeId == id);
          expect(replay.trade.resultR, listed.resultR);
          expect(replay.trade.exitReason, listed.exitReason);
          expect(sessionOf(replay.trade.entryTime), t.held.first);
          expect(sessionOf(replay.trade.exitTime), t.held.last);

          for (final step in ReplayStep.values) {
            for (final c in t.steps(step)) {
              // Nothing of the future.
              expect(t.eventsAt(c).every((e) => c.sees(e.time)), isTrue);
              expect(t.stopsAt(c).every((o) => c.sees(o.from)), isTrue);
              // The broker's orders cover exactly the shares held (D80).
              final covered = t.stopsAt(c).where((o) => !o.software).fold(0, (s, o) => s + o.qty);
              expect(covered, t.heldAt(c), reason: '${c.session} ${c.until}');
              // Orders at the same price are one order.
              final prices = [
                for (final o in t.stopsAt(c))
                  if (!o.software) o.price,
              ];
              expect(prices.toSet().length, prices.length);
              for (final s in t.spansAt(c, step)) {
                expect(s.to, greaterThanOrEqualTo(s.from));
              }
            }
            expect(t.heldAt(t.steps(step).last), 0);
            expect(t.eventsAt(t.steps(step).last).length, replay.events.length);
          }
        });
      }
    }
  });

  test('the first daily step is before the entry and shows none of the trade', () async {
    final t = ReplayTimeline(await api.getTradeReplay('128', '0042'));
    final c = t.daily.first;
    expect(t.dayOf(c.session), isNull);
    expect(t.dayOf(t.daily[1].session), 1);
    expect(t.eventsAt(c), isEmpty);
    expect(t.stopsAt(c), isEmpty);
    expect(t.spansAt(c, ReplayStep.daily), isEmpty);
  });

  test('the software stop of D80 starts at 09:35 and ends at the close', () async {
    final replay = await api.getTradeReplay('128', '0042');
    final t = ReplayTimeline(replay);
    expect(replay.follow.map((f) => f.outcome), [FollowOutcome.held, FollowOutcome.hit]);
    final followed = replay.follow.first;
    final order = replay.stops.firstWhere((o) => o.software);
    expect(order.price, closeTo(followed.openingLow! - 0.01, 1e-9));
    final open = t.barsOf(followed.session).first.time;
    expect(order.from.difference(open), const Duration(minutes: 5));
    // Seen during the session, gone at its close; the broker's order stays.
    final during = t.intraday.firstWhere(
      (c) => c.session == followed.session && c.sees(order.from),
    );
    expect(t.stopsAt(during).any((o) => o.software), isTrue);
    final close = t.intraday.lastWhere((c) => c.session == followed.session);
    expect(t.stopsAt(close).map((o) => o.software), [false]);
  });

  test('one staircase per tranche, the broker orders only', () async {
    final replay = await api.getTradeReplay('128', '0013');
    final t = ReplayTimeline(replay);
    final paths = ReplayChart.staircases(t.spansAt(t.daily.last, ReplayStep.daily));
    expect(paths, hasLength(3));
  });

  test('changing the step keeps the moment', () async {
    final t = ReplayTimeline(await api.getTradeReplay('128', '0042'));
    final i = t.convert(t.daily[3], ReplayStep.intraday);
    expect(t.intraday[i], t.daily[3]);
    expect(t.convert(t.intraday[i - 10], ReplayStep.daily), 3);
    expect(t.convert(t.daily.first, ReplayStep.intraday), 0);
  });

  test('R of a short: a lower price is a gain', () async {
    final long = await api.getTradeReplay('128', '0042');
    final short = TradeReplay(
      runId: long.runId,
      profile: long.profile,
      trade: long.trade,
      isShort: true,
      rPrice: long.rPrice,
      averageLabel: null,
      daily: long.daily,
      averages: long.averages,
      intraday: long.intraday,
      events: const [],
      stops: const [],
      follow: const [],
    );
    expect(short.inR(long.trade.entryPrice - long.rPrice), closeTo(1, 1e-9));
    expect(long.inR(long.trade.entryPrice - long.rPrice), closeTo(-1, 1e-9));
  });
}
