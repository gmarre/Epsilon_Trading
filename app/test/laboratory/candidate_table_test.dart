import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/lab/candidate_table.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/features/laboratory/domain/lab_stats.dart';

const _entered = (pivot: 'pivot5', signal: EntrySignal.entered, excludeFlagged: false);
const _first = (pivot: 'pivot5', signal: EntrySignal.first, excludeFlagged: false);
const _clean = (pivot: 'pivot5', signal: EntrySignal.entered, excludeFlagged: true);

Map<String, Object?> _column(String name, {String group = 'canal', String unit = 'ADR'}) => {
  'name': name,
  'group': group,
  'unit': unit,
  'text': name,
  'known_at': 'D-1',
};

/// 100 candidates whose measure `a` grows from 0 to 99, `b` is its opposite, `flag` is true on
/// the last quarter. The result is +1 R from 50 on, −1 R below; one row in five has no entry.
/// The rows of the sets carry a mark.
CandidateTable _table({
  Set<int> hr03 = const {},
  Set<int> macroUnknown = const {},
  Set<int> hr04 = const {},
  Set<int> atStop = const {},
  Set<int> flagged = const {},
}) {
  const n = 100;
  String session(int i) => i.isEven ? '2020-03-02' : '2021-06-01';
  double? result(int i) => i % 5 == 0 ? null : (i >= 50 ? 1.0 : -1.0);
  return CandidateTable({
    'version': 'test',
    'period': {'from': '2020-01-01', 'to': '2021-12-31'},
    'pivots': ['pivot5'],
    'reviewed_sessions': <Object?>[],
    'dictionary': [
      _column('session', group: 'identité'),
      _column('chan5_a'),
      _column('chan5_b'),
      _column('flag', unit: 'vrai/faux'),
      _column('pivot5_ent_r_net', group: 'pivot pivot5'),
    ],
    'sessions': {
      'session': ['2020-03-02', '2020-03-03', '2021-06-01'],
      'sa_d1': [1.0, 0.25, null],
    },
    'columns': {
      'session': [for (var i = 0; i < n; i++) session(i)],
      'instrument_id': [for (var i = 0; i < n; i++) 'tkr:S$i:2018-01-31'],
      'ticker': [for (var i = 0; i < n; i++) 'S$i'],
      'sa_d1': [for (var i = 0; i < n; i++) i < 10 ? 0.25 : 1.0],
      'chan5_a': [for (var i = 0; i < n; i++) i == 99 ? null : i],
      'chan5_b': [for (var i = 0; i < n; i++) -i],
      'flag': [for (var i = 0; i < n; i++) i >= 75],
      'hr03': [for (var i = 0; i < n; i++) macroUnknown.contains(i) ? null : hr03.contains(i)],
      for (final w in ['ent', 'sig']) ...{
        'pivot5_${w}_hr04': [for (var i = 0; i < n; i++) hr04.contains(i)],
        'pivot5_${w}_flagged': [for (var i = 0; i < n; i++) flagged.contains(i)],
        'pivot5_${w}_mfe_r': [for (var i = 0; i < n; i++) atStop.contains(i) ? null : 1.5],
      },
      'pivot5_signals': [for (var i = 0; i < n; i++) i % 10 == 0 ? 0 : 1],
      'pivot5_ent_r_net': [for (var i = 0; i < n; i++) result(i)],
      'pivot5_sig_r_net': [for (var i = 0; i < n; i++) i % 10 == 0 ? null : 0.5],
    },
  });
}

MeasureProfile _profile(String key, {TradeReading reading = _entered, int? year, double? sa}) =>
    MeasureProfile.fromJson(_table().measure(key, reading, year: year, sa: sa));

void main() {
  test('ten bins of equal count, results of their trades only', () {
    final p = _profile('chan5_a');
    expect(p.bins, hasLength(10));
    expect(p.missing, 1);
    expect(p.candidates, 99);
    expect(p.trades, 79); // one row in five has no entry, and one value is missing
    expect(p.bins.first.expectancyR, -1);
    expect(p.bins.first.winRate, 0);
    expect(p.bins.last.expectancyR, 1);
    expect(p.bins.last.winRate, 1);
    expect(spread(p)!.value, 2);
  });

  test('a decile is the same range of values whatever the filter', () {
    List<(double, double)> bounds(MeasureProfile p) => [for (final b in p.bins) (b.from, b.to)];
    final all = bounds(_profile('chan5_a'));
    expect(bounds(_profile('chan5_a', year: 2021)), all);
    final reduced = _profile('chan5_a', sa: 0.25);
    expect(bounds(reduced), all);
    expect(reduced.candidates, 10);
    expect(reduced.bins.last.trades, 0);
    expect(reduced.bins.last.expectancyR, isNull);
    expect(spread(reduced), isNull);
  });

  test('a flag has two bins', () {
    final p = _profile('flag');
    expect([for (final b in p.bins) b.candidates], [75, 25]);
    expect([for (final b in p.bins) b.from], [0, 1]);
  });

  test('the first signal and the accepted one are two results', () {
    expect(LabSummary.ofProfile(_profile('chan5_b')).trades, 80);
    final first = LabSummary.ofProfile(_profile('chan5_b', reading: _first));
    expect(first.trades, 90);
    expect(first.expectancyR, 0.5);
  });

  test('status of a candidate, and filters of the list', () {
    final items = [
      for (final c in _table().candidates(_entered)['items'] as List<Object?>)
        LabCandidate.fromJson(c as Map<String, Object?>),
    ];
    expect(items[0].status, CandidateStatus.noBreakout); // no signal at all
    expect(items[5].status, CandidateStatus.rejected); // a signal, no entry
    expect(items[7].status, CandidateStatus.trade);
    final month = _table().candidates(_entered, month: '2021-06', status: 'trade');
    expect(month['items'], hasLength(40));
  });

  group('what the results leave out', () {
    // Row 4 carries two marks and is counted once, for the hard rule.
    final table = _table(hr03: {1}, macroUnknown: {2}, hr04: {3, 4}, atStop: {4, 6}, flagged: {7});
    MeasureProfile profile(TradeReading r) => MeasureProfile.fromJson(table.measure('chan5_b', r));
    (int, int, int) out(MeasureProfile p) =>
        (p.setAside.hardRules, p.setAside.atStop, p.setAside.flagged);

    test('accepted signal: hard rules, an unknown calendar and fills at the stop', () {
      final p = profile(_entered);
      expect(out(p), (4, 1, 0));
      expect(p.setAside.total, 5);
      expect((p.trades, p.flagged), (75, 1)); // 80 trades, the one marked D63 counts
      expect(p.candidates, 100);
    });

    test('marked D63: out on demand only', () {
      final p = profile(_clean);
      expect(out(p), (4, 1, 1));
      expect((p.trades, p.flagged), (74, 0));
    });

    test('signal without filter: the hard rules keep their trades', () {
      final p = profile(_first);
      expect(out(p), (0, 2, 0));
      expect(p.trades, 88);
    });

    test('they stay in the list, marked, and out of the sums', () {
      final items = [
        for (final c in table.candidates(_entered, status: 'trade')['items'] as List<Object?>)
          LabCandidate.fromJson(c as Map<String, Object?>),
      ];
      expect(items, hasLength(80));
      LabCandidate at(int i) => items.singleWhere((c) => c.symbol == 'S$i');
      expect(at(4).marks, [TradeMark.hr04, TradeMark.atStop]);
      expect(at(7).marks, [TradeMark.flagged]);
      expect(at(8).marks, isEmpty);
      expect(
        [
          for (final i in [4, 7, 8]) at(i).counted,
        ],
        [false, true, true],
      );
      expect(LabSummary.ofTrades(items).trades, 75);
      final months = [
        for (final m in table.months(_entered)['months'] as List<Object?>)
          LabMonth.fromJson(m as Map<String, Object?>),
      ];
      expect(months.fold(0, (s, m) => s + m.trades), 75);
      expect(months.fold(0, (s, m) => s + m.setAside), 5);
    });
  });

  test('rank correlations', () {
    final c = MeasureCorrelations.fromJson(_table().correlations());
    expect(c.keys, ['chan5_a', 'chan5_b', 'flag']);
    expect(c.matrix[0][0], closeTo(1, 1e-9));
    expect(c.matrix[0][1], closeTo(-1, 1e-9));
    expect(c.matrix[0][2], inExclusiveRange(0.5, 1.0));
    expect(c.strongest('chan5_a', count: 1).single.key, 'chan5_b');
    expect(subset(c, ['flag', 'unknown', 'chan5_a']).keys, ['flag', 'chan5_a']);
  });

  test('months count the sessions by size, an unknown size apart', () {
    final months = [
      for (final m in _table().months(_entered)['months'] as List<Object?>)
        LabMonth.fromJson(m as Map<String, Object?>),
    ];
    expect([for (final m in months) m.month], [DateTime.utc(2020, 3), DateTime.utc(2021, 6)]);
    expect(months.first.sessionsBySize, {1.0: 1, 0.25: 1});
    expect(months.first.blocked, 0);
    expect(months.last.sessionsBySize, isEmpty);
    expect(months.last.blocked, 1);
    expect(months.first.trades + months.last.trades, 80);
  });
}
