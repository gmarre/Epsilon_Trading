import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/lab/measure_labels.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/features/laboratory/domain/lab_stats.dart';
import 'package:noam_app/features/replay/domain/replay_timeline.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final lab = FixtureNoamApi().lab;

  test('the dataset stays within the training', () async {
    final d = await lab.getDataset();
    expect(d.start.year, 2018);
    expect(d.end.isAfter(DateTime.utc(2022, 12, 31)), isFalse);
    expect(d.pivots, ['pivot3', 'pivot5', 'pivot_base']);
    for (final c in await lab.listCandidates(d.defaultReading)) {
      expect(c.session.isBefore(d.start) || c.session.isAfter(d.end), isFalse);
    }
  });

  test('every measure has a French name, and none is a result', () async {
    final d = await lab.getDataset();
    expect(d.measures.length, greaterThan(70));
    for (final m in d.measures) {
      expect(measureLabel(m.base), isNot(m.base), reason: '${m.key} has no label');
      expect(m.key, isNot(contains('r_net')));
      expect(m.key, isNot(startsWith('pivot')));
    }
    expect(d.measures.singleWhere((m) => m.atOpen).key, 'gap_pct');
    final chan = d.measures.singleWhere((m) => m.key == 'chan5_slope_adr');
    expect((chan.base, chan.window), ('chan_slope_adr', 5));
    // One per base, on the closest window.
    final ten = measuresAtWindow(d.measures, 10);
    expect(ten.map((m) => m.base).toSet(), hasLength(ten.length));
    expect(ten.map((m) => m.key), containsAll(['chan10_slope_adr', 'sma10_dist_adr', 'adr20']));
  });

  test('the review holds no bar of D nor after, and the pivot is the 5-day high', () async {
    final d = await lab.getDataset();
    expect(d.reviewedSessions, hasLength(5));
    for (final session in d.reviewedSessions) {
      final charts = await lab.getReview(session);
      expect(charts, hasLength(9));
      expect(charts.map((x) => x.symbol), [...charts.map((x) => x.symbol)]..sort());
      for (final x in charts) {
        expect(x.bars, hasLength(70));
        expect(x.bars.last.bar.time.isBefore(session), isTrue);
        final top = x.bars.skip(65).map((b) => b.bar.high).reduce((a, b) => a > b ? a : b);
        expect(x.pivot, top);
      }
    }
  });

  test('a bar of D in the answer of the backend is dropped', () {
    Map<String, Object?> bar(String day) => {
      'time': day,
      'open': 1,
      'high': 1,
      'low': 1,
      'close': 1,
      'volume': 1,
      'ma10': null,
      'ma20': null,
      'ma50': null,
    };
    final chart = SetupChart.fromJson({
      'instrument_id': 'x',
      'ticker': 'X',
      'session': '2022-11-14',
      'daily': [bar('2022-11-11'), bar('2022-11-14'), bar('2022-11-15')],
      'pivot': null,
      'rules': <Object?>[],
    });
    expect(chart.bars.single.bar.time, DateTime.utc(2022, 11, 11));
  });

  test('a drawn day agrees with its row and its simulated trade', () async {
    final d = await lab.getDataset();
    for (final session in d.reviewedSessions) {
      for (final c in await lab.listCandidates(d.defaultReading, session: session)) {
        final day = await lab.getDay(c.instrumentId, session, d.defaultReading);
        expect(day.status, c.status);
        expect(day.bars, hasLength(78));
        expect(day.threshold! > day.pivot! && day.threshold! > day.rangeHigh, isTrue);
        expect(day.signals.any((s) => s.entered), c.status == CandidateStatus.trade);
        expect(day.signals.isEmpty, c.status == CandidateStatus.noBreakout);
        for (final s in day.signals) {
          expect(sessionOf(s.time), session);
          expect(s.filters.every((f) => f.verdict.wire == 'TRUE'), s.entered);
        }
        expect(day.replay?.trade.resultR, c.resultR);
        // The whole trade stays within the training.
        expect(day.replay?.trade.exitTime.year ?? 2022, 2022);
      }
    }
  });

  test('a day without bars says which ones have some', () async {
    final d = await lab.getDataset();
    final other = (pivot: 'pivot3', signal: EntrySignal.first);
    final c = (await lab.listCandidates(d.defaultReading)).first;
    for (final reading in [d.defaultReading, other]) {
      await expectLater(
        lab.getDay(c.instrumentId, c.session, reading),
        throwsA(
          isA<NotFoundException>().having((e) => e.message, 'message', contains('illustration')),
        ),
      );
    }
  });

  test('a label seen with its rules never becomes blind again', () async {
    final lab = FixtureNoamApi().lab;
    final chart = (await lab.getReview(DateTime.utc(2022, 11, 14))).first;
    expect((await lab.saveLabel(chart, SetupAnswer.yes, rulesShown: true)).rulesShown, isTrue);
    final again = await lab.saveLabel(chart, SetupAnswer.no, rulesShown: false);
    expect((again.answer, again.rulesShown), (SetupAnswer.no, true));
    expect(await lab.listLabels(), hasLength(1));
    await lab.deleteLabel(chart);
    expect(await lab.listLabels(), isEmpty);
  });
}
