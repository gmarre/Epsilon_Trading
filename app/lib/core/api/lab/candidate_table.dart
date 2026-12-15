import 'dart:math' as math;

import '../models.dart';
import 'lab_models.dart';

/// The candidates of the fixtures, by column, and the views the backend will compute on
/// `DATA_ROOT/dataset/candidates_v1.parquet` (ADR 0104). Used by the fake API only: the
/// screens read the views.
class CandidateTable {
  CandidateTable(this.json) : _columns = json['columns'] as Json;

  final Json json;
  final Json _columns;

  late final List<String> _sessions = _column<String>('session');
  late final List<num?> _sa = _column<num?>('sa_d1');
  late final List<String> _measures = [
    for (final d in json['dictionary'] as List<Object?>)
      if (LabMeasure.fromColumn(d as Json) case final m?) m.key,
  ];

  int get length => _sessions.length;

  List<T> _column<T>(String name) => [..._columns[name] as List<Object?>].cast<T>();

  /// Net R of the simulated trades of a reading; null without a trade.
  List<num?> _results(TradeReading r) => _column('${r.pivot}_${r.signal.wire}_r_net');

  /// A measure as numbers: false is 0, true is 1.
  List<double?> _values(String key) => [
    for (final v in _columns[key] as List<Object?>)
      switch (v) {
        final bool b => b ? 1 : 0,
        final num n => n.toDouble(),
        _ => null,
      },
  ];

  Json dataset() => {
    for (final k in ['version', 'period', 'pivots', 'reviewed_sessions', 'dictionary']) k: json[k],
    'rows': length,
  };

  bool hasMeasure(String key) => _measures.contains(key);

  /// Ten bins of equal count over all the candidates; equal bounds are merged. A value on a
  /// bound belongs to the bin above it.
  Json measure(String key, TradeReading reading, {int? year, double? sa}) {
    final values = _values(key), resultsOf = _results(reading);
    final sorted = values.nonNulls.toList()..sort();
    final bounds = <double>[];
    for (var k = 1; k < 10; k++) {
      final b = sorted[sorted.length * k ~/ 10];
      if (b > sorted.first && (bounds.isEmpty || b > bounds.last)) bounds.add(b);
    }
    final candidates = List.filled(bounds.length + 1, 0);
    final results = [for (var i = 0; i <= bounds.length; i++) <double>[]];
    var missing = 0;
    for (var i = 0; i < length; i++) {
      if (year != null && !_sessions[i].startsWith('$year-')) continue;
      if (sa != null && _sa[i] != sa) continue;
      final v = values[i];
      if (v == null) {
        missing++;
        continue;
      }
      final bin = bounds.where((b) => v >= b).length;
      candidates[bin]++;
      if (resultsOf[i] case final r?) results[bin].add(r.toDouble());
    }
    return {
      'key': key,
      'year': year,
      'sa': sa,
      'missing': missing,
      'bins': [
        for (final (i, rs) in results.indexed)
          {
            'rank': i + 1,
            'from': i == 0 ? sorted.first : bounds[i - 1],
            'to': i == bounds.length ? sorted.last : bounds[i],
            'candidates': candidates[i],
            'trades': rs.length,
            'win_rate': rs.isEmpty ? null : rs.where((r) => r > 0).length / rs.length,
            'expectancy_r': rs.isEmpty ? null : _mean(rs),
            'expectancy_se': rs.length < 2 ? null : _deviation(rs) / math.sqrt(rs.length),
          },
      ],
    };
  }

  Json correlations() {
    final columns = [for (final k in _measures) _values(k)];
    final complete = [
      for (var i = 0; i < length; i++)
        if (columns.every((c) => c[i] != null)) i,
    ];
    // Spearman: Pearson on the ranks, centred and scaled once per column.
    final scaled = [
      for (final c in columns) _standardised(_ranks([for (final i in complete) c[i]!])),
    ];
    return {
      'method': 'spearman',
      'candidates': complete.length,
      'keys': _measures,
      'matrix': [
        for (final a in scaled)
          [
            for (final b in scaled)
              if (a == null || b == null) null else _dot(a, b),
          ],
      ],
    };
  }

  Json months(TradeReading reading) {
    final resultsOf = _results(reading);
    final sessions = json['sessions'] as Json;
    final days = [...sessions['session'] as List<Object?>].cast<String>();
    final sizes = [...sessions['sa_d1'] as List<Object?>].cast<num?>();
    final bySize = <String, Map<String, int>>{};
    final blocked = <String, int>{};
    for (final (i, d) in days.indexed) {
      final counts = bySize.putIfAbsent(d.substring(0, 7), () => {});
      if (sizes[i] case final size?) {
        counts.update('$size', (n) => n + 1, ifAbsent: () => 1);
      } else {
        blocked.update(d.substring(0, 7), (n) => n + 1, ifAbsent: () => 1);
      }
    }
    final results = <String, List<double>>{};
    for (var i = 0; i < length; i++) {
      if (resultsOf[i] case final r?) {
        results.putIfAbsent(_sessions[i].substring(0, 7), () => []).add(r.toDouble());
      }
    }
    return {
      'months': [
        for (final m in bySize.keys.toList()..sort())
          {
            'month': m,
            'sessions_by_size': bySize[m],
            'blocked': blocked[m] ?? 0,
            'trades': results[m]?.length ?? 0,
            'expectancy_r': results[m] == null ? null : _mean(results[m]!),
          },
      ],
    };
  }

  Json candidates(TradeReading reading, {String? session, String? month, String? status}) {
    final ids = _column<String>('instrument_id'), tickers = _column<String>('ticker');
    final signals = _column<int>('${reading.pivot}_signals'), resultsOf = _results(reading);
    String statusOf(int i) =>
        resultsOf[i] != null ? 'trade' : (signals[i] > 0 ? 'rejected' : 'no_breakout');
    return {
      'items': [
        for (var i = 0; i < length; i++)
          if ((session == null || _sessions[i] == session) &&
              (month == null || _sessions[i].startsWith(month)) &&
              (status == null || statusOf(i) == status))
            {
              'instrument_id': ids[i],
              'ticker': tickers[i],
              'session': _sessions[i],
              'sa_d1': _sa[i],
              'status': statusOf(i),
              'r_net': resultsOf[i],
            },
      ],
    };
  }

  static double _mean(List<double> xs) => xs.fold(0.0, (s, x) => s + x) / xs.length;

  static double _deviation(List<double> xs) {
    final m = _mean(xs);
    return math.sqrt(xs.fold(0.0, (s, x) => s + (x - m) * (x - m)) / (xs.length - 1));
  }

  /// Average rank of each value, ties sharing theirs.
  static List<double> _ranks(List<double> xs) {
    final order = [for (var i = 0; i < xs.length; i++) i]..sort((a, b) => xs[a].compareTo(xs[b]));
    final out = List.filled(xs.length, 0.0);
    for (var i = 0; i < order.length;) {
      var j = i;
      while (j + 1 < order.length && xs[order[j + 1]] == xs[order[i]]) {
        j++;
      }
      for (var k = i; k <= j; k++) {
        out[order[k]] = (i + j) / 2;
      }
      i = j + 1;
    }
    return out;
  }

  /// Centred, of norm 1; null for a constant column.
  static List<double>? _standardised(List<double> xs) {
    if (xs.isEmpty) return null;
    final m = _mean(xs);
    final norm = math.sqrt(xs.fold(0.0, (s, x) => s + (x - m) * (x - m)));
    return norm == 0 ? null : [for (final x in xs) (x - m) / norm];
  }

  static double _dot(List<double> a, List<double> b) {
    var s = 0.0;
    for (var i = 0; i < a.length; i++) {
      s += a[i] * b[i];
    }
    return s.clamp(-1.0, 1.0);
  }
}
