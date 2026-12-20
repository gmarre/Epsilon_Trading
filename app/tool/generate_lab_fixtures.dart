// Generates the fixtures of the laboratory (assets/fixtures/api/lab/) from fixed seeds.
//
// Run from app/, after generate_fixtures.dart (it reads the sessions and the situational
// awareness of run 125):  dart run tool/generate_lab_fixtures.dart
//
// Everything here is ILLUSTRATIVE: drawn candidates, drawn bars. The links between the
// measures and the results are planted, they say nothing of the market. The columns are those
// of the engine (tool/src/candidates_v1_colonnes.json, its own dictionary, ADR 0032), the
// views those proposed in ADR 0104.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:noam_app/core/time/new_york.dart';

import 'src/trade_replay.dart';

const _root = 'assets/fixtures/api/lab';
const _windows = [3, 5, 10, 15, 20];
const _pivots = ['pivot3', 'pivot5', 'pivot_base'];
const _rows = 1500;
const _perSession = 9;
const _capital = 28000.0;
const _tick = 0.01;

/// Sessions before a reviewed one: its history. Sessions after it: its simulated trade.
const _historyLength = 120, _room = 20;

/// Sessions before and after a reviewed one whose chart is drawn too (ADR 0105).
const _neighbours = 3;

/// What each chart of a session looks like, and what its day does. The order is drawn.
const _setups = [
  (_Shape.flag, ReplayScenario.movingAverage),
  (_Shape.flag, null),
  (_Shape.flat, ReplayScenario.stairs),
  (_Shape.flat, null),
  (_Shape.triangle, ReplayScenario.breakeven),
  (_Shape.triangle, null),
  (_Shape.wide, ReplayScenario.reviewLow),
  (_Shape.rounded, null),
  (_Shape.extended, null),
];

const _symbols = [
  'CELH', 'PLTR', 'VRT', 'ANF', 'APP', 'NVDA', 'SMCI', 'AXON', 'DUOL', 'ELF', //
  'CRWD', 'ONON', 'TOST', 'HIMS', 'ENPH', 'TSLA', 'MELI', 'DECK', 'FIX', 'POWL',
];

enum _Shape { flag, flat, triangle, wide, rounded, extended }

enum _Outcome { trade, rejected, none }

/// Trade simulated on a signal: net R, and what may set it aside.
typedef _Trade = ({double r, bool hr04, bool flagged, double? mfe});

/// Result of a pivot: signals of the day, then the trade of the first signal that passes the
/// filters (`ent`) and of the first signal whatever they say (`sig`).
typedef _Pivot = ({int signals, _Trade? ent, _Trade? sig});

const _Pivot _quiet = (signals: 0, ent: null, sig: null);

class _Candidate {
  _Candidate(this.symbol, this.session, this.measures, this.pivots);

  final String symbol;
  final DateTime session;

  /// Number, boolean or null, by name of the dictionary.
  final Map<String, Object?> measures;

  /// Null for a pivot that does not exist (`pivot_base` without a base).
  final Map<String, _Pivot?> pivots;
}

double _gauss(Random r) => sqrt(-2 * log(1 - r.nextDouble())) * cos(2 * pi * r.nextDouble());
double _cents(double v) => (v * 100).roundToDouble() / 100;
double _mean(Iterable<double> xs) => xs.fold(0.0, (s, x) => s + x) / xs.length;
double _digits(double v, int n) => double.parse(v.toStringAsPrecision(n));
Object? _short(Object? v) => v is double ? _digits(v, 3) : v;
String _date(DateTime d) => d.toIso8601String().substring(0, 10);
String _iso(DateTime d) => '${d.toIso8601String().substring(0, 19)}Z';
String _instrument(String symbol) => 'tkr:$symbol:2018-01-31';

/// 09:30 in New York, UTC.
DateTime _open(DateTime d) {
  final summer = d.add(const Duration(hours: 13, minutes: 30));
  return newYorkWallClock(summer).hour == 9 ? summer : summer.add(const Duration(hours: 1));
}

/// Stands for the draw of the engine: one session a year, from a fixed seed, two of them at
/// least with a situational awareness of 1 or more.
List<DateTime> _drawReviewed(List<DateTime> sessions, List<Map<String, Object?>> market) {
  final rnd = Random(83);
  while (true) {
    final picked = [
      for (var year = 2018; year <= 2022; year++)
        () {
          final all = [
            for (var i = _historyLength; i < sessions.length - _room; i++)
              if (sessions[i].year == year) i,
          ];
          return all[rnd.nextInt(all.length)];
        }(),
    ];
    if (picked.where((i) => (market[i]['sa_d1']! as double) >= 1).length >= 2) {
      return [for (final i in picked) sessions[i]];
    }
  }
}

void main() {
  final dictionary = (jsonDecode(
    File('tool/src/candidates_v1_colonnes.json').readAsStringSync(),
  ) as List<Object?>).cast<Map<String, Object?>>();
  final regime = jsonDecode(
    File('assets/fixtures/api/runs/125.regime.json').readAsStringSync(),
  ) as Map<String, Object?>;
  // The regime fixture has every weekday: the fixed holidays are no session.
  final points = [
    for (final p in (regime['points']! as List<Object?>).cast<Map<String, Object?>>())
      if (!const ['-01-01', '-07-04', '-12-25'].any((p['session']! as String).endsWith)) p,
  ];
  final sessions = [for (final p in points) DateTime.parse('${p['session']}T00:00:00Z')];
  final market = _market(points);
  final reviewed = _drawReviewed(sessions, market);

  final folder = Directory(_root);
  if (folder.existsSync()) folder.deleteSync(recursive: true);

  final candidates = _drawn(sessions, market, reviewed.toSet());
  for (final (n, session) in reviewed.indexed) {
    candidates.addAll(_reviewSession(n, sessions, sessions.indexOf(session), market));
  }
  candidates.sort((a, b) {
    final s = a.session.compareTo(b.session);
    return s != 0 ? s : a.symbol.compareTo(b.symbol);
  });

  final columns = <String, List<Object?>>{
    'session': [for (final c in candidates) _date(c.session)],
    'instrument_id': [for (final c in candidates) _instrument(c.symbol)],
    'ticker': [for (final c in candidates) c.symbol],
    for (final d in dictionary)
      if (_isMeasure(d))
        d['name']! as String: [for (final c in candidates) _short(_known(c.measures, d['name']!))],
    for (final p in _pivots) ...{
      '${p}_signals': [for (final c in candidates) c.pivots[p]?.signals ?? 0],
      for (final (w, trade) in [
        ('sig', (_Pivot? x) => x?.sig),
        ('ent', (_Pivot? x) => x?.ent),
      ]) ...{
        '${p}_${w}_hr04': [for (final c in candidates) trade(c.pivots[p])?.hr04],
        '${p}_${w}_flagged': [for (final c in candidates) trade(c.pivots[p])?.flagged],
        '${p}_${w}_r_net': [for (final c in candidates) trade(c.pivots[p])?.r],
        '${p}_${w}_mfe_r': [for (final c in candidates) trade(c.pivots[p])?.mfe],
      },
    },
  };
  _write('candidates_v1.json', {
    'version': 'candidates_v1',
    'period': {'from': _date(sessions.first), 'to': _date(sessions.last)},
    'pivots': _pivots,
    'reviewed_sessions': [for (final d in reviewed) _date(d)],
    // The file of the engine has more columns: prices, filters, exits.
    'dictionary': [
      for (final d in dictionary)
        if (columns.containsKey(d['name'])) d,
    ],
    'sessions': {
      'session': [for (final d in sessions) _date(d)],
      'sa_d1': [for (final m in market) m['sa_d1']],
    },
    'columns': columns,
  });
  stdout.writeln('${candidates.length} candidates -> $_root/');
  for (final p in _pivots) {
    for (final w in ['ent', 'sig']) {
      final results = columns['${p}_${w}_r_net']!.nonNulls.cast<double>().toList();
      stdout.writeln('$p $w: ${results.length} trades, ${_mean(results).toStringAsFixed(3)} R');
    }
  }
}

bool _isMeasure(Map<String, Object?> column) {
  final group = column['group']! as String;
  return group != 'identité' && !group.startsWith('pivot ');
}

Object? _known(Map<String, Object?> measures, Object name) => measures.containsKey(name)
    ? measures[name]
    : throw StateError('$name: a column of the dictionary the generator does not draw');

// --- market context of each session, known at D-1 -------------------------------------------

/// The columns of the groups `marché` and `séance D` (without the gap, drawn by stock).
List<Map<String, Object?>> _market(List<Map<String, Object?>> points) {
  final rnd = Random(4100);
  var note = 1.8, breadth = 0.5;
  return [
    for (final p in points)
      () {
        final proxies = (p['indices_above']! as num).toInt();
        final vix = (p['vix']! as num).toDouble();
        final extension = (p['extension_atr']! as num).toDouble();
        note = 0.6 * note + 0.4 * (0.6 + 0.75 * proxies) + 0.45 * _gauss(rnd);
        breadth = (0.9 * breadth + 0.1 * (0.2 + 0.17 * proxies) + 0.025 * _gauss(rnd))
            .clamp(0.05, 0.95)
            .toDouble();
        final rounded = (note * 4).round() / 4;
        final bad = [vix > 20, proxies < 2, extension >= 5, rounded < 1.5];
        final count = bad.where((b) => b).length;
        return <String, Object?>{
          'vix_close': vix,
          'proxies_up': proxies,
          'spy_extension': extension,
          'sa_vix': bad[0],
          'sa_participation': bad[1],
          'sa_extension': bad[2],
          'note_d1': rounded,
          'sa_note': bad[3],
          'sa_unfavourable': count,
          'sa_d1': switch (count) {
            0 => proxies == 3 && rounded >= 3 ? 1.5 : 1.0,
            1 => 0.5,
            _ => 0.25,
          },
          'breadth50': breadth,
          'hr03': rnd.nextDouble() < 0.05,
        };
      }(),
  ];
}

// --- candidates drawn as rows only ---------------------------------------------------------

/// Trade whose setup has the quality [edge].
_Trade _result(double edge, Random rnd) {
  final hr04 = rnd.nextDouble() < 0.04, flagged = rnd.nextDouble() < 0.03;
  // Filled at the stop or under it: the result is divided by the costs alone.
  if (rnd.nextDouble() < 0.015) {
    return (r: _cents(-2 - 5 * rnd.nextDouble()), hr04: hr04, flagged: flagged, mfe: null);
  }
  final win = rnd.nextDouble() < 1 / (1 + exp(1.4 - 0.6 * edge));
  final r = win
      ? 0.5 + -log(1 - rnd.nextDouble()) * (1.9 + 0.35 * edge)
      : switch (rnd.nextDouble()) {
          < 0.16 => 0.04 * _gauss(rnd),
          < 0.34 => -0.36 + 0.05 * _gauss(rnd),
          _ => -1.0 + 0.06 * _gauss(rnd),
        };
  final result = _cents(min(r, 14));
  final best = (max(result, 0) + 0.2 + 0.8 * rnd.nextDouble()).toStringAsFixed(1);
  return (r: result, hr04: hr04, flagged: flagged, mfe: double.parse(best));
}

List<_Candidate> _drawn(
  List<DateTime> sessions,
  List<Map<String, Object?>> market,
  Set<DateTime> reviewed,
) {
  final rnd = Random(4101);
  final out = <_Candidate>[];
  final seen = <String>{};
  while (out.length < _rows) {
    final i = rnd.nextInt(sessions.length);
    if (reviewed.contains(sessions[i])) continue;
    final symbol = _symbols[rnd.nextInt(_symbols.length)];
    if (!seen.add('$i $symbol')) continue;
    // Latent qualities of the setup; the measures read them with noise.
    final tight = _gauss(rnd), push = _gauss(rnd), dry = _gauss(rnd), lean = _gauss(rnd);
    final height = exp(1.75 + 0.32 * push), ext = 3 + 1.2 * push + 0.7 * _gauss(rnd);
    final near = exp(-0.5 - 0.35 * tight + 0.4 * _gauss(rnd));
    final hasBase = rnd.nextDouble() < 0.4 + 0.12 * tight;
    final values = <String, Object?>{
      ...market[i],
      'nr4': rnd.nextDouble() < 0.25 + 0.07 * tight,
      'nr7': rnd.nextDouble() < 0.14 + 0.05 * tight,
      'inside_bar': rnd.nextDouble() < 0.13 + 0.04 * tight,
      'high3_dist_adr': near * 0.8,
      'high5_dist_adr': near * (1 + 0.15 * rnd.nextDouble()),
      'high20_dist_adr': near * 1.15 + max(0, 0.4 - 0.4 * lean + 0.3 * _gauss(rnd)),
      'sma10_dist_adr': 0.2 + 0.35 * lean + 0.3 * _gauss(rnd),
      'sma20_dist_adr': 1 + 0.4 * lean + 0.4 * push + 0.3 * _gauss(rnd),
      'sma50_dist_adr': ext * 0.95 + 0.2 * _gauss(rnd),
      'rs25': 14 + 9 * push + 6 * _gauss(rnd),
      'ext50': ext,
      'adr20': exp(1.6 + 0.3 * _gauss(rnd)),
      'mom_rating': (90 + 4 * push + 3 * _gauss(rnd)).clamp(70, 99.9).toDouble(),
      'base_len': hasBase ? (8 + 2 * tight + 4 * _gauss(rnd)).round().clamp(5, 25) : 0,
      'gap_pct': 0.3 + 1.6 * _gauss(rnd),
    };
    var slope = _gauss(rnd), width = _gauss(rnd), vol = _gauss(rnd);
    for (final (k, w) in _windows.indexed) {
      slope = 0.75 * slope + 0.66 * _gauss(rnd);
      width = 0.8 * width + 0.6 * _gauss(rnd);
      vol = 0.75 * vol + 0.66 * _gauss(rnd);
      final calm = exp(-0.3 + 0.02 * w - 0.16 * tight + 0.08 * width);
      final dried = exp(-0.5 + 0.015 * w - 0.2 * dry + 0.1 * vol);
      values['imp${w}_rise_adr'] = height * (0.7 + 0.13 * k) * exp(0.1 * _gauss(rnd));
      values['imp${w}_days'] =
          (5 + 3.0 * k + 2 * push + 2 * _gauss(rnd)).clamp(2, 40).round() * 1.0;
      values['imp${w}_age'] = (4 + 2.0 * k + 3 * _gauss(rnd)).clamp(2, 40).round() * 1.0;
      values['imp${w}_top_dist_adr'] = near * 1.1 - 0.5 * lean + 0.3 * _gauss(rnd);
      values['chan${w}_slope_adr'] = (0.12 * lean + 0.12 * slope) * sqrt(5 / w);
      values['chan${w}_width_adr'] = exp(-1.2 + 0.03 * w - 0.4 * tight + 0.18 * width);
      values['range${w}_to_imp'] = calm;
      values['body${w}_to_imp'] = calm * exp(-0.05 + 0.2 * _gauss(rnd));
      values['vol${w}_slope'] = (-0.03 * dry + 0.035 * vol) * 4 / w;
      values['vol${w}_to_imp'] = dried;
      values['vol${w}_to_avg50'] = dried * exp(0.3 + 0.12 * _gauss(rnd));
    }
    // A young listing has no 50-day average.
    if (rnd.nextDouble() < 0.02) {
      for (final k in ['sma50_dist_adr', 'ext50', for (final w in _windows) 'vol${w}_to_avg50']) {
        values[k] = null;
      }
    }
    // Planted link: a tight base, dry volume and a good market help; nothing else does.
    final sa = market[i]['sa_d1']! as double;
    final edge = 0.45 * tight + 0.25 * dry + 0.5 * (min(sa, 1.0) - 0.6);
    final u = rnd.nextDouble();
    final broken = u < 0.66, passed = u < 0.42 + 0.03 * tight;
    final five = !broken ? _quiet : _entry(passed ? _result(edge, rnd) : null, edge, rnd);
    out.add(
      _Candidate(symbol, sessions[i], values, {
        // A lower pivot breaks more often; a higher one less.
        'pivot3': broken
            ? (rnd.nextDouble() < 0.6 ? five : _entry(_maybe(edge, 0.6, rnd), edge, rnd))
            : (rnd.nextDouble() < 0.35 ? _entry(_maybe(edge, 0.6, rnd), edge, rnd) : _quiet),
        'pivot5': five,
        'pivot_base': !hasBase
            ? null
            : broken && rnd.nextDouble() < 0.75
            ? (rnd.nextDouble() < 0.6 ? five : _entry(_maybe(edge, 0.6, rnd), edge, rnd))
            : _quiet,
      }),
    );
  }
  return out;
}

_Trade? _maybe(double edge, double chance, Random rnd) =>
    rnd.nextDouble() < chance ? _result(edge, rnd) : null;

/// The day of a pivot that broke: [ent] is the accepted entry, if any. The first signal is
/// often the same trade, and a refused one does a little worse.
_Pivot _entry(_Trade? ent, double edge, Random rnd) {
  final same = ent != null && rnd.nextDouble() < 0.75;
  return (
    signals: same ? 1 + rnd.nextInt(2) : 1 + rnd.nextInt(3) + (ent == null ? 0 : 1),
    ent: ent,
    sig: same ? ent : _maybe(edge - 0.3, 0.92, rnd),
  );
}

// --- sessions drawn bar by bar -------------------------------------------------------------

List<_Candidate> _reviewSession(
  int n,
  List<DateTime> sessions,
  int index,
  List<Map<String, Object?>> market,
) {
  final rnd = Random(5200 + n);
  final session = sessions[index], sa = market[index]['sa_d1']! as double;
  final symbols = ([..._symbols]..shuffle(rnd)).take(_perSession).toList()..sort();
  final setups = [..._setups]..shuffle(rnd);
  final out = <_Candidate>[];
  final review = <Map<String, Object?>>[], around = <Map<String, Object?>>[];
  for (final (i, symbol) in symbols.indexed) {
    final (shape, scenario) = setups[i];
    final adrPct = 4 + 3 * rnd.nextDouble();
    final price = 60 + 160 * rnd.nextDouble();
    final history = _history(shape, sessions, index, price, price * adrPct / 100, rnd);
    final bars = [for (final h in history) h.$2];
    // pivot5: the recent resistance, not the top of the pole (plan v2).
    final pivot = bars.skip(bars.length - 5).map((b) => b.high).reduce(max);
    final measures = _measure(bars, rnd);
    final day = _day(
      symbol: symbol,
      scenario: scenario,
      // Two of the five others break out with too little volume.
      rejected: scenario == null && i.isEven,
      pivot: pivot,
      adr: measures['adr20']! / 100 * bars.last.close,
      sessions: sessions,
      index: index,
      history: history,
      sa: sa,
      rnd: rnd,
    );
    _write('days/${_date(session)}_$symbol.json', {
      'instrument_id': _instrument(symbol),
      'ticker': symbol,
      'session': _date(session),
      'sa_d1': sa,
      'pivot': {'key': 'pivot5', 'price': pivot},
      ...day.json,
    });
    final base = _baseLength(bars, 25, min(2.5 * measures['adr20']!, 35));
    final columns = <String, Object?>{
      ...market[index],
      ...measures,
      'nr4': _narrow(bars, 4),
      'nr7': _narrow(bars, 7),
      'inside_bar':
          bars.last.high <= bars[bars.length - 2].high &&
          bars.last.low >= bars[bars.length - 2].low,
      'base_len': base,
      'gap_pct': (day.open / bars.last.close - 1) * 100,
    };
    review.add({
      'instrument_id': _instrument(symbol),
      'ticker': symbol,
      'session': _date(session),
      ..._sides(sessions, index),
      'daily': _daily(history),
      'pivot': pivot,
      'measures': {
        for (final name in [...measures.keys, 'nr4', 'nr7', 'inside_bar'])
          if (_reviewGroups.hasMatch(name)) name: _short(columns[name]),
      },
      'verdicts': _verdicts(bars, measures['adr20']!),
    });
    around.add(_around(symbol, sessions, index, history, day.json, 5300 + 100 * n + i));
    final result = day.result;
    final _Trade? trade = result == null
        ? null
        : (
            r: result,
            hr04: false,
            flagged: false,
            mfe: double.parse((max(result, 0) + 0.5).toStringAsFixed(1)),
          );
    // Only pivot5 is drawn bar by bar: the others share its day.
    final _Pivot entry = (
      signals: (day.json['signals']! as List<Object?>).length,
      ent: trade,
      sig: trade,
    );
    out.add(
      _Candidate(symbol, session, columns, {
        'pivot3': entry,
        'pivot5': entry,
        'pivot_base': base == 0 ? null : entry,
      }),
    );
  }
  _write('review/${_date(session)}.json', {'session': _date(session), 'items': review});
  _write('charts/${_date(session)}.json', {'items': around});
  return out;
}

Map<String, Object?> _sides(List<DateTime> sessions, int index) => {
  'previous_session': _date(sessions[index - 1]),
  'next_session': _date(sessions[index + 1]),
};

/// The resistance lines of `GET /lab/lines`, by the method of ADR 0033: least squares through
/// the tops of the bodies from the top of the impulse to D-1, moved up until no body is above,
/// prolonged to D.
List<Map<String, Object?>> _lines(List<(DateTime, DayBar)> history) {
  final bars = [for (final x in history) x.$2], n = bars.length;
  final adr = _mean(bars.sublist(n - 20).map((b) => b.high / b.low - 1)) * bars.last.close;
  return [
    for (final scale in const [5, 10])
      if (_leg(bars, scale) case (_, final top)?)
        () {
          final bodies = [for (var i = top; i < n; i++) max(bars[i].open, bars[i].close)];
          final (slope, _) = _regression(bodies);
          final middle = (bodies.length - 1) / 2, mean = _mean(bodies);
          double fitted(num i) => mean + slope * (i - middle);
          final up = [for (final (i, y) in bodies.indexed) y - fitted(i)].reduce(max);
          Map<String, Object?> point(int i) => {
            'date': _date(history[top + i].$1),
            'price': _cents(fitted(i) + up),
          };
          return {
            'key': 'pivot_line$scale',
            'scale': scale,
            'start': point(0),
            'end': point(bodies.length - 1),
            'value': _cents(fitted(bodies.length) + up),
            'slope_adr': _digits(slope / adr, 3),
            'touches': [
              for (final (i, y) in bodies.indexed)
                if (fitted(i) + up - y <= 0.1 * adr) i,
            ].length,
          };
        }(),
    ?_envelope(history, adr),
  ];
}

/// v1 (D86, ADR 0033): the last segment of the upper envelope of the bodies of the last 20
/// sessions up to D-1. The envelope is the same in prices as in ADR around the close of D-1.
Map<String, Object?>? _envelope(List<(DateTime, DayBar)> history, double adr) {
  const window = 20;
  final n = history.length, first = n - window;
  if (first < 0) return null;
  final y = [for (var i = first; i < n; i++) max(history[i].$2.open, history[i].$2.close)];
  final hull = <int>[];
  for (var i = 0; i < y.length; i++) {
    while (hull.length >= 2) {
      final a = hull[hull.length - 2], b = hull.last;
      if ((y[b] - y[a]) * (i - a) <= (y[i] - y[a]) * (b - a)) {
        hull.removeLast();
      } else {
        break;
      }
    }
    hull.add(i);
  }
  final a = hull[hull.length - 2], b = hull.last, slope = (y[b] - y[a]) / (b - a);
  double at(int i) => y[a] + slope * (i - a);
  return {
    'key': 'pivot_line_v1',
    'scale': window,
    'start': {'date': _date(history[first + a].$1), 'price': _cents(at(a))},
    'end': {'date': _date(history.last.$1), 'price': _cents(at(y.length - 1))},
    'value': _cents(at(y.length)),
    'slope_adr': _digits(slope / adr, 3),
    'touches': [
      for (var i = a; i < y.length; i++)
        if ((at(i) - y[i]).abs() <= 0.1 * adr) i,
    ].length,
  };
}

/// The same stock a few sessions earlier and later. The bars are written once; what depends on
/// the day is by day. The bars from D on are those of its day, then of its trade, then drawn.
Map<String, Object?> _around(
  String symbol,
  List<DateTime> sessions,
  int index,
  List<(DateTime, DayBar)> history,
  Map<String, Object?> day,
  int seed,
) {
  final rnd = Random(seed);
  DayBar read(Map<String, Object?> b) => DayBar(
    b['open']! as double,
    b['high']! as double,
    b['low']! as double,
    b['close']! as double,
    b['volume']! as int,
  );
  final replay = day['replay'] as Map<String, Object?>?;
  final followed = {
    for (final b in (replay?['daily'] as List<Object?>? ?? const []).cast<Map<String, Object?>>())
      b['time']! as String: read(b),
  };
  final intraday = (day['intraday']! as List<Object?>).cast<Map<String, Object?>>().map(read);
  final all = [...history];
  for (var i = index; i < index + _neighbours; i++) {
    final last = all.last.$2, move = 0.6 * (last.high - last.low);
    final close = last.close + move * _gauss(rnd);
    final drawn = i == index
        ? DayBar(
            intraday.first.open,
            intraday.map((b) => b.high).reduce(max),
            intraday.map((b) => b.low).reduce(min),
            intraday.last.close,
            intraday.map((b) => b.volume).reduce((a, b) => a + b),
          )
        : DayBar(
            last.close,
            _cents(max(last.close, close) + move / 2),
            _cents(min(last.close, close) - move / 2),
            _cents(close),
            last.volume,
          );
    all.add((sessions[i], followed[_date(sessions[i])] ?? drawn));
  }
  return {
    'instrument_id': _instrument(symbol),
    'ticker': symbol,
    'daily': _daily(all, 70 + _neighbours),
    'lines': {
      for (var i = index - _neighbours; i <= index + _neighbours; i++)
        _date(sessions[i]): _lines([
          for (final x in all)
            if (x.$1.isBefore(sessions[i])) x,
        ]),
    },
    'days': [
      for (var i = index - _neighbours; i <= index + _neighbours; i++)
        if (i != index)
          () {
            final known = [
              for (final x in all)
                if (x.$1.isBefore(sessions[i])) x,
            ];
            final bars = [for (final x in known) x.$2], measures = _measure(bars, rnd);
            return {
              'session': _date(sessions[i]),
              ..._sides(sessions, i),
              'pivot': bars.skip(bars.length - 5).map((b) => b.high).reduce(max),
              'measures': {
                for (final e in measures.entries)
                  if (_reviewGroups.hasMatch(e.key)) e.key: _short(e.value),
              },
              'verdicts': _verdicts(bars, measures['adr20']!),
            };
          }(),
    ],
  };
}

bool _narrow(List<DayBar> bars, int n) {
  double range(DayBar b) => b.high - b.low;
  final tail = bars.sublist(bars.length - n);
  return tail.take(n - 1).every((b) => range(tail.last) < range(b));
}

/// 120 daily bars up to D-1, of the given shape, the last close near [price].
List<(DateTime, DayBar)> _history(
  _Shape shape,
  List<DateTime> sessions,
  int index,
  double price,
  double adr,
  Random rnd,
) {
  const count = 120;
  final (base, height, rise) = switch (shape) {
    _Shape.flag => (8, 8.0, 12),
    _Shape.flat => (15, 6.5, 16),
    _Shape.triangle => (13, 7.0, 14),
    _Shape.wide => (18, 6.0, 18),
    _Shape.rounded => (24, 5.0, 14),
    _Shape.extended => (1, 10.0, 18),
  };
  // Close in ADR above the last one, [left] sessions before the end.
  double level(int left) {
    if (left < base) {
      final x = left / base; // 1 at the top of the impulse, 0 at D-1
      return switch (shape) {
        _Shape.flag => 1.0 * x,
        _Shape.flat => 0.25 * x,
        _Shape.triangle => 0.35 * x + 0.75 * x * sin(left * 1.5),
        _Shape.wide => 0.5 * x + 1.5 * sin(left * 0.75),
        _Shape.rounded => 0.8 * x - 2.6 * sin(pi * x),
        _Shape.extended => 0,
      };
    }
    final top = switch (shape) {
      _Shape.flag => 1.0,
      _Shape.wide => 0.5,
      _Shape.rounded => 0.8,
      _ => 0.3,
    };
    if (left < base + rise) return top - height * (left - base) / rise;
    return top - height - 0.03 * (left - base - rise) + 0.6 * sin(left * 0.35);
  }

  var close = price + level(count) * adr;
  final out = <(DateTime, DayBar)>[];
  for (var left = count - 1; left >= 0; left--) {
    final resting = left < base;
    final x = left / base;
    // Bars get smaller and volume dries up in a good base.
    final quiet = !resting
        ? 1.0
        : switch (shape) {
            _Shape.wide => 1.05,
            _Shape.rounded => 0.85,
            _Shape.extended => 1.1,
            _ => 0.45 + 0.4 * x,
          };
    final open = close + _gauss(rnd) * 0.12 * adr * quiet;
    close = price + level(left) * adr + _gauss(rnd) * 0.16 * adr * quiet;
    final wick = adr * quiet * (0.18 + 0.22 * rnd.nextDouble());
    final rising = left >= base && left < base + rise;
    final volume =
        1.1e6 *
        (rising ? 1.9 : (resting ? (shape == _Shape.wide ? 1.3 : 0.55 + 0.6 * x) : 1.0)) *
        exp(0.22 * _gauss(rnd));
    out.add((
      sessions[index - 1 - left],
      DayBar(
        _cents(open),
        _cents(max(open, close) + wick),
        _cents(min(open, close) - wick * (0.7 + 0.5 * rnd.nextDouble())),
        _cents(close),
        volume.round(),
      ),
    ));
  }
  return out;
}

/// Last [count] bars with their averages; for a review, the caller gives bars up to D-1 only.
List<Map<String, Object?>> _daily(List<(DateTime, DayBar)> history, [int count = 70]) {
  double average(int i, int n) =>
      _cents(_mean([for (var j = i - n + 1; j <= i; j++) history[j].$2.close]));
  return [
    for (var i = history.length - count; i < history.length; i++)
      {
        'time': _date(history[i].$1),
        'open': history[i].$2.open,
        'high': history[i].$2.high,
        'low': history[i].$2.low,
        'close': history[i].$2.close,
        'volume': history[i].$2.volume,
        'ma10': average(i, 10),
        'ma20': average(i, 20),
        'ma50': average(i, 50),
      },
  ];
}

/// Slope by session of the least squares line, and the spread of the values around it.
(double, double) _regression(List<double> ys) {
  final mx = (ys.length - 1) / 2, my = _mean(ys);
  var sxy = 0.0, sxx = 0.0;
  for (final (x, y) in ys.indexed) {
    sxy += (x - mx) * (y - my);
    sxx += (x - mx) * (x - mx);
  }
  final slope = sxy / sxx;
  final residuals = [for (final (x, y) in ys.indexed) pow(y - my - slope * (x - mx), 2) * 1.0];
  return (slope, sqrt(_mean(residuals)));
}

/// Last leg « pivot low -> pivot high »: beyond the [scale] sessions before, confirmed in two.
(int, int)? _leg(List<DayBar> bars, int scale) {
  final n = bars.length;
  bool pivot(int c, double Function(DayBar) f) =>
      c >= scale &&
      c + 2 < n &&
      [for (var k = 1; k <= scale; k++) c - k, c + 1, c + 2].every((i) => f(bars[c]) > f(bars[i]));
  for (var top = n - 3; top >= scale; top--) {
    if (!pivot(top, (b) => b.high)) continue;
    for (var low = top - 1; low >= scale; low--) {
      if (pivot(low, (b) => -b.low)) return (low, top);
    }
  }
  return null;
}

/// The measures of a stock on bars up to D-1, by the definitions of the dictionary; the two
/// that need the universe are drawn.
Map<String, double?> _measure(List<DayBar> bars, Random rnd) {
  final n = bars.length, close = bars.last.close;
  List<DayBar> tail(int k) => bars.sublist(n - k);
  double average(int k) => _mean(tail(k).map((b) => b.close));
  double range(DayBar b) => 100 * (b.high / b.low - 1);
  double body(DayBar b) => 100 * (b.close / b.open - 1).abs();
  double volume(DayBar b) => b.volume.toDouble();
  final adr = _mean(tail(20).map(range));
  var atr = 0.0;
  for (var i = n - 14; i < n; i++) {
    final before = bars[i - 1].close;
    atr += (max(bars[i].high, before) - min(bars[i].low, before)) / 14;
  }

  final reference = _leg(bars, 10);
  double? against(int w, double Function(DayBar) f) => reference == null
      ? null
      : _mean(tail(w).map(f)) / _mean(bars.sublist(reference.$1 + 1, reference.$2 + 1).map(f));

  final out = <String, double?>{
    for (final w in [3, 5, 20])
      'high${w}_dist_adr': 100 * (tail(w).map((b) => b.high).reduce(max) / close - 1) / adr,
    for (final w in [10, 20, 50]) 'sma${w}_dist_adr': 100 * (close / average(w) - 1) / adr,
    'rs25': 100 * (close / bars[n - 26].close - 1) - 2,
    'ext50': (close - average(50)) / atr,
    'adr20': adr,
    'mom_rating': 85 + 14 * rnd.nextDouble(),
  };
  for (final w in _windows) {
    final (slope, spread) = _regression([for (final b in tail(w)) 100 * (b.close / close - 1)]);
    final found = _leg(bars, w);
    out['imp${w}_rise_adr'] = found == null
        ? null
        : 100 * (bars[found.$2].high / bars[found.$1].low - 1) / adr;
    out['imp${w}_days'] = found == null ? null : 1.0 * (found.$2 - found.$1);
    out['imp${w}_age'] = found == null ? null : 1.0 * (n - 1 - found.$2);
    out['imp${w}_top_dist_adr'] = found == null
        ? null
        : 100 * (bars[found.$2].high / close - 1) / adr;
    out['chan${w}_slope_adr'] = slope / adr;
    out['chan${w}_width_adr'] = spread / adr;
    out['range${w}_to_imp'] = against(w, range);
    out['body${w}_to_imp'] = against(w, body);
    final volumes = tail(w).map(volume).toList();
    out['vol${w}_slope'] = _regression(volumes).$1 / _mean(volumes);
    out['vol${w}_to_imp'] = against(w, volume);
    out['vol${w}_to_avg50'] = _mean(volumes) / _mean(tail(50).map(volume));
  }
  return out;
}

/// The measures shown with the answer: impulse, channel, tightening, volume.
final _reviewGroups = RegExp(r'^(imp|chan|range|body|vol)\d+_|^nr|^inside');

/// Longest run of 5 to [most] sessions up to D-1 whose range stays within [limit] %; 0 without.
/// A short version of `base_len`, enough for drawn bars.
int _baseLength(List<DayBar> bars, int most, double limit) {
  for (var n = most; n >= 5; n--) {
    final tail = bars.sublist(bars.length - n);
    final top = tail.map((b) => b.high).reduce(max), low = tail.map((b) => b.low).reduce(min);
    if (100 * (top / low - 1) <= limit) return n;
  }
  return 0;
}

/// What the two earlier definitions of a base say of this chart, on their main rules only.
List<Map<String, Object?>> _verdicts(List<DayBar> bars, double adr) {
  Map<String, Object?> check(String id, String label, Object? value, String unit, bool? ok) => {
    'id': id,
    'label': label,
    'verdict': switch (ok) {
      null => 'UNKNOWN',
      true => 'TRUE',
      false => 'FALSE',
    },
    'value': _short(value),
    'unit': unit,
  };
  Map<String, Object?> verdict(String key, String label, List<Map<String, Object?>> checks) => {
    'key': key,
    'label': label,
    'verdict': checks.any((c) => c['verdict'] == 'FALSE')
        ? 'FALSE'
        : (checks.any((c) => c['verdict'] == 'UNKNOWN') ? 'UNKNOWN' : 'TRUE'),
    'checks': checks,
  };
  final wide = _baseLength(bars, 25, min(2.5 * adr, 35)), strict = _baseLength(bars, 20, 15);
  double? ratio(double Function(DayBar) of) {
    if (strict == 0) return null;
    final start = bars.length - strict;
    return _mean(bars.sublist(start).map(of)) / _mean(bars.sublist(start - 20, start).map(of));
  }

  final range = ratio((b) => b.high - b.low), volume = ratio((b) => b.volume.toDouble());
  return [
    verdict('v2_base', 'Base de la V2', [check('CON-001', 'Base', wide, 'séances', wide >= 5)]),
    verdict('v0.7.1', 'Version 0.7.1', [
      check('CON-001', 'Base', strict, 'séances', strict >= 5),
      check('CON-002', 'Contraction', range, 'rapport', range == null ? null : range <= 0.75),
      check(
        'CON-003',
        'Assèchement du volume',
        volume,
        'rapport',
        volume == null ? null : volume <= 0.7,
      ),
    ]),
  ];
}

typedef _Day = ({double? result, double open, Map<String, Object?> json});

_Day _day({
  required String symbol,
  required ReplayScenario? scenario,
  required bool rejected,
  required double pivot,
  required double adr,
  required List<DateTime> sessions,
  required int index,
  required List<(DateTime, DayBar)> history,
  required double sa,
  required Random rnd,
}) {
  final session = sessions[index], start = _open(session);
  DateTime at(int bar, [int minutes = 0]) => start.add(Duration(minutes: 5 * bar + minutes));
  List<Map<String, Object?>> bars(List<DayBar> day) => [
    for (final (b, x) in day.indexed)
      {
        'time': _iso(at(b)),
        'open': x.open,
        'high': x.high,
        'low': x.low,
        'close': x.close,
        'volume': x.volume,
      },
  ];
  Map<String, Object?> signal(
    DateTime time,
    double price,
    double stopRatio, {
    required bool entered,
  }) {
    final minutes = time.difference(start).inMinutes;
    final need = minutes < 10 ? 20 : (minutes < 30 ? 40 : 60);
    final rvol = entered ? need * (1.3 + rnd.nextDouble()) : need * (0.35 + 0.5 * rnd.nextDouble());
    return {
      'time': _iso(time),
      'price': price,
      'entered': entered,
      'filters': [
        {
          'id': 'ENT-002',
          'label': 'RVOL du jour selon l\'heure',
          'verdict': entered ? 'TRUE' : 'FALSE',
          'value': rvol.roundToDouble(),
          'unit': '%',
          'when': '> $need %',
        },
        {
          'id': 'ENT-003',
          'label': 'Distance au stop en ATR',
          'verdict': 'TRUE',
          'value': _cents(stopRatio),
          'unit': 'ATR',
          'when': '≤ 0,60',
        },
      ],
    };
  }

  Map<String, Object?> day(
    List<Map<String, Object?>> intraday,
    double threshold,
    List<Map<String, Object?>> signals, {
    required _Outcome outcome,
    Map<String, Object?>? replay,
  }) => {
    'status': switch (outcome) {
      _Outcome.trade => 'trade',
      _Outcome.rejected => 'rejected',
      _Outcome.none => 'no_breakout',
    },
    'opening_range': {'minutes': 5, 'high': intraday.first['high'], 'low': intraday.first['low']},
    'threshold': threshold,
    'intraday_tf': '5m',
    'intraday': intraday,
    'signals': signals,
    'replay': replay,
  };

  final unit = _cents(adr * (0.4 + 0.12 * rnd.nextDouble()));
  if (scenario != null) {
    final (r, length, first, width) = switch (scenario) {
      ReplayScenario.movingAverage => (3.07, 11, 12, 18),
      ReplayScenario.stairs => (-0.98, 3, 3, 8),
      ReplayScenario.breakeven => (-0.04, 2, 3, 25),
      ReplayScenario.reviewLow => (-0.98, 5, 4, 30),
    };
    final entry = _cents(pivot + 2 * _tick), stop = _cents(entry - unit);
    final bar = first + rnd.nextInt(width);
    final shares = min(_capital * 0.01 * sa / unit, _capital * 0.2 / entry).floor();
    final entryTime = at(bar, 1);
    // The result must fit the way points: the rules refuse it otherwise.
    Replay? replay;
    var result = r;
    for (var attempt = 0; replay == null; attempt++) {
      if (attempt == 60) throw StateError('$symbol $session: no replay for $scenario');
      result = _cents(r + 0.1 * _gauss(rnd) * attempt / 10);
      try {
        replay = buildReplay(
          scenario: scenario,
          entry: entry,
          stop: stop,
          shares: shares,
          r: result,
          entryTime: entryTime,
          sessions: sessions,
          entryIndex: index,
          exitIndex: index + length - 1,
          open: _open,
          history: history,
        );
      } on StateError {
        continue;
      }
    }
    final events = (replay.json['events']! as List<Object?>).cast<Map<String, Object?>>();
    final intraday = [
      for (final b in (replay.json['intraday']! as List<Object?>).cast<Map<String, Object?>>())
        if ((b['time']! as String).startsWith(_date(session))) b,
    ];
    final high = intraday.first['high']! as double;
    return (
      result: result,
      open: intraday.first['open']! as double,
      json: day(
        intraday,
        _cents(max(high, pivot) + _tick),
        [signal(at(bar), entry, unit / adr, entered: true)],
        outcome: _Outcome.trade,
        replay: {
          'trade': {
            'trade_id': '${_date(session)}-$symbol',
            'instrument_id': _instrument(symbol),
            'symbol': symbol,
            'setup': 'opening_range_breakout',
            'entry_time': _iso(entryTime),
            'entry_price': entry,
            'initial_stop': stop,
            'exit_time': _iso(replay.exitTime),
            'exit_price': events.last['price'],
            'exit_reason': switch (scenario) {
              ReplayScenario.movingAverage => 'stop suiveur sous MM',
              ReplayScenario.stairs => 'stop initial',
              ReplayScenario.breakeven => 'stop au BE',
              ReplayScenario.reviewLow => 'stop au plus bas du réexamen',
            },
            'holding_sessions': length,
            'shares': shares,
            'size_multiplier': sa,
            'result_r': result,
            'pnl': _cents(result * shares * unit),
            'shadow': false,
            'fill_price': null,
            'slippage_bps': null,
          },
          ...replay.json,
        },
      ),
    );
  }

  // No trade: the day stays under its threshold, or breaks it with too little volume.
  final cross = 8 + rnd.nextInt(30);
  final path = rejected
      ? SessionPath(-0.5, [
          (cross - 1, -0.1),
          (cross, 0.15),
          (cross + 5, 0.3),
          (cross + 12, -0.25),
          (77, -0.6),
        ])
      : SessionPath(-0.4, [(15, -0.25), (40, -0.6), (77, -0.45)], ceil: -0.06);
  final drawn = sessionBars(
    path,
    price: pivot,
    unit: unit,
    rnd: rnd,
    bounds: (b) => rejected && b < cross ? (double.negativeInfinity, -0.02) : null,
    busy: (_) => false,
  );
  final threshold = _cents(max(drawn.first.high, pivot) + _tick);
  final signals = <Map<String, Object?>>[];
  var low = drawn.first.low, below = true;
  for (final (b, x) in drawn.indexed.skip(1)) {
    if (below && x.high >= threshold) {
      signals.add(signal(at(b, 2), threshold, (threshold - low) / adr / 2, entered: false));
    }
    below = x.close < threshold;
    low = min(low, x.low);
  }
  final outcome = signals.isEmpty ? _Outcome.none : _Outcome.rejected;
  return (
    result: null,
    open: drawn.first.open,
    json: day(bars(drawn), threshold, signals, outcome: outcome),
  );
}

/// Indented at the first level; one line per object or per column below.
void _write(String relative, Map<String, Object?> json) {
  final parts = <String>[];
  for (final MapEntry(:key, :value) in json.entries) {
    if (value is List && value.isNotEmpty && value.first is Map) {
      final lines = [for (final x in value) '    ${jsonEncode(x)}'].join(',\n');
      parts.add('  "$key": [\n$lines\n  ]');
    } else if (value is Map && value.values.any((x) => x is List)) {
      final lines = [for (final e in value.entries) '    "${e.key}": ${jsonEncode(e.value)}']
          .join(',\n');
      parts.add('  "$key": {\n$lines\n  }');
    } else {
      parts.add('  "$key": ${jsonEncode(value)}');
    }
  }
  File('$_root/$relative')
    ..createSync(recursive: true)
    ..writeAsStringSync('{\n${parts.join(',\n')}\n}\n');
}
