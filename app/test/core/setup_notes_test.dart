import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/features/laboratory/domain/resistance.dart';
import 'package:noam_app/features/laboratory/domain/seen_charts.dart';

const _id = 'tkr:CROX:2018-01-31';
DateTime _day(int d) => DateTime.utc(2019, 1, d);

SetupBar _bar(int day, double open, double close) => (
  bar: Bar(time: _day(day), open: open, high: 99, low: 1, close: close, volume: 1),
  ma10: null,
  ma20: null,
  ma50: null,
);

Json _json(Map<String, Object?> more) => {
  'instrument_id': _id,
  'ticker': 'CROX',
  'session': '2019-01-08',
  'daily': [
    for (final d in ['04', '07', '08'])
      {'time': '2019-01-$d', 'open': 10, 'high': 12, 'low': 9, 'close': 11, 'volume': 5},
  ],
  'measures': <String, Object?>{},
  'verdicts': <Object?>[],
  ...more,
};

void main() {
  test('a line is straight by session, not by calendar day, and goes to D', () {
    // Friday, then Monday: one session apart.
    final bars = [_bar(3, 10, 9), _bar(4, 8, 12), _bar(7, 11, 11), _bar(8, 9, 10)];
    expect(bars.map(bodyTop), [10, 12, 11, 10]);
    final from = (session: _day(4), price: 12.0), to = (session: _day(7), price: 11.0);
    expect(lineAt(bars, from, to, 3), 10);
    expect(lineAtD(bars, from, to), 9);
    expect(lineAtD(bars, to, from), 9);
    expect(lineAtD(bars, from, from), isNull);
    expect(lineAtD(bars, (session: _day(2), price: 12), to), isNull);
  });

  test('the horizontal pivots are read on the last bars up to D−1', () {
    final bars = [
      for (final (i, body) in [20.0, 12.0, 14.0, 11.0, 13.0, 10.0].indexed)
        (
          bar: Bar(time: _day(i + 1), open: 9, high: 30.0 - i, low: 8, close: body, volume: 1),
          ma10: null,
          ma20: null,
          ma50: null,
        ),
    ];
    expect(
      {for (final p in SetupPivot.values) p: p.of(bars)},
      {
        SetupPivot.wicks3: 27,
        SetupPivot.bodies3: 13,
        SetupPivot.wicks5: 29,
        SetupPivot.bodies5: 14,
      },
    );
    expect(SetupPivot.bodies5.of(bars.sublist(4)), 13); // a young stock
  });

  test('a chart tells the sessions beside, and drops the bar of D', () {
    final chart = SetupChart.fromJson(_json({'previous_session': '2019-01-07'}));
    expect((chart.previousSession, chart.nextSession), (_day(7), null));
    expect(chart.bars.last.bar.time, _day(7));
  });

  test('a note goes to the backend and back', () {
    final note = SetupNote(
      session: _day(8),
      instrumentId: _id,
      symbol: 'CROX',
      comment: ' drapeau net ',
      tags: const {SetupTag.other, SetupTag.ascendingFlag},
      timing: (seen: SeenWhen.tooEarly, sessions: 3),
    );
    final body = note.toJson();
    expect(body, {
      'symbol': 'CROX',
      'comment': 'drapeau net',
      'tags': ['ascending_flag', 'other'],
      'timing': {'seen': 'too_early', 'sessions': 3},
    });
    final back = SetupNote.fromJson(
      jsonDecode(
        jsonEncode({...body, 'session': '2019-01-08', 'instrument_id': _id, 'blind': true}),
      ) as Json,
    );
    expect(back.toJson(), body);
    expect(back.blind, isTrue);
    expect(back.withComment('net').blind, isNull, reason: 'an edit is not saved yet');
    expect(back.withBlind(false).blind, isFalse);
    expect((back.session, back.isEmpty), (_day(8), false));
    final bare = back.withComment('  ').withTags({}).withTiming(null);
    expect(bare.isEmpty, isTrue);
  });

  test('a chart is no longer blind once its details or its own day were seen', () {
    final seen = SeenCharts(), chart = SetupChart.fromJson(_json({}));
    seen.showBars(chart);
    expect(seen.isBlind(_day(8), _id), isTrue); // its chart ends the day before
    expect(seen.isBlind(_day(7), _id), isFalse); // the bar of the 7th is on it
    expect(seen.isBlind(_day(7), 'tkr:DECK:2018-01-31'), isTrue);
    expect(seen.isBlind(_day(2), _id), isTrue); // before the first bar
    seen.showDetails(_day(8), _id);
    expect(seen.isBlind(_day(8), _id), isFalse);
  });
}
