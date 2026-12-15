import '../../../core/api/models.dart';
import '../../../core/format/fr_format.dart';

/// A succeeded run with what the comparison reads of it, on one of its profiles (D77).
class ComparedRun {
  const ComparedRun({
    required this.summary,
    required this.metrics,
    required this.equity,
    required this.trades,
  });

  final RunSummary summary;
  final RunMetrics metrics;
  final List<EquityPoint> equity;
  final List<Trade> trades;

  String get id => summary.id;
  String get label => '#$id';
}

/// Days covered by every run, or null when two runs do not overlap.
({DateTime from, DateTime to})? commonPeriod(List<RunSummary> runs) {
  var from = runs.first.period.start;
  var to = runs.first.period.end;
  for (final r in runs.skip(1)) {
    if (r.period.start.isAfter(from)) from = r.period.start;
    if (r.period.end.isBefore(to)) to = r.period.end;
  }
  return from.isAfter(to) ? null : (from: from, to: to);
}

/// Trades of two runs over the days both cover, matched on the instrument and the entry
/// instant: the engine is deterministic, so the same signal gives the same entry.
class TradeOverlap {
  TradeOverlap._(this.onlyA, this.common, this.onlyB, this.from, this.to);

  factory TradeOverlap.of(ComparedRun a, ComparedRun b) {
    final period = commonPeriod([a.summary, b.summary]);
    if (period == null) return TradeOverlap._(const [], const [], const [], null, null);
    final end = period.to.add(const Duration(days: 1));
    bool inside(Trade t) => !t.entryTime.isBefore(period.from) && t.entryTime.isBefore(end);
    String key(Trade t) => '${t.instrumentId}|${t.entryTime.toIso8601String()}';
    final ta = a.trades.where(inside).toList();
    final tb = {for (final t in b.trades.where(inside)) key(t): t};
    final onlyA = <Trade>[];
    final common = <(Trade, Trade)>[];
    for (final t in ta) {
      final match = tb.remove(key(t));
      if (match == null) {
        onlyA.add(t);
      } else {
        common.add((t, match));
      }
    }
    return TradeOverlap._(onlyA, common, tb.values.toList(), period.from, period.to);
  }

  final List<Trade> onlyA;

  /// Pairs (trade of A, same trade in B).
  final List<(Trade, Trade)> common;
  final List<Trade> onlyB;
  final DateTime? from;
  final DateTime? to;

  bool get overlaps => from != null;

  static double? expectancy(Iterable<Trade> trades) {
    if (trades.isEmpty) return null;
    return trades.fold<double>(0, (s, t) => s + t.resultR) / trades.length;
  }

  /// Mean of (result in B − result in A) on the common trades, or null.
  double? get commonResultGap {
    if (common.isEmpty) return null;
    return common.fold<double>(0, (s, p) => s + p.$2.resultR - p.$1.resultR) / common.length;
  }
}

/// Which way an indicator is better, to colour a gap (gain blue, loss orange).
enum Better { higher, lower, neutral }

/// A row of the indicator table: how to read, show and compare a metric.
class Indicator {
  const Indicator(this.label, this.value, this.format, this.gap, {this.better = Better.higher});

  final String label;
  final double Function(RunMetrics m) value;
  final String Function(double v) format;

  /// Gap B − A, always signed.
  final String Function(double gap) gap;
  final Better better;

  /// +1 when B is better than A, −1 when worse, 0 when equal or neutral.
  int verdict(double gap) {
    if (better == Better.neutral || gap.abs() < 1e-9) return 0;
    final up = gap > 0;
    return (better == Better.higher) == up ? 1 : -1;
  }
}

String _pts(double gap) => '${Fr.number(gap * 100, decimals: 1, signed: true)}${Fr.nbsp}pts';

/// Indicators compared, in the order of the mock-up.
final indicators = <Indicator>[
  Indicator(
    'Trades',
    (m) => m.trades.toDouble(),
    (v) => Fr.number(v),
    (g) => Fr.number(g, signed: true),
    better: Better.neutral,
  ),
  Indicator(
    'Trades par mois',
    (m) => m.tradesPerMonth,
    (v) => Fr.number(v, decimals: 1),
    (g) => Fr.number(g, decimals: 1, signed: true),
    better: Better.neutral,
  ),
  Indicator('Espérance', (m) => m.expectancyR, Fr.r, Fr.r),
  Indicator('Taux de réussite', (m) => m.winRate, (v) => Fr.percent(v, decimals: 0), _pts),
  Indicator(
    'Profit factor',
    (m) => m.profitFactor,
    Fr.profitFactor,
    (g) => Fr.number(g, decimals: 2, signed: true),
  ),
  Indicator('CAGR', (m) => m.cagr, (v) => Fr.percent(v, signed: true), _pts),
  Indicator('Drawdown max', (m) => m.maxDrawdown, (v) => Fr.percent(v, signed: true), _pts),
  Indicator(
    'Plus longue période sous l\'eau',
    (m) => m.maxUnderwaterSessions.toDouble(),
    (v) => '${Fr.number(v)}${Fr.nbsp}séances',
    (g) => Fr.number(g, signed: true),
    better: Better.lower,
  ),
  Indicator(
    'Sharpe',
    (m) => m.sharpe,
    (v) => Fr.number(v, decimals: 2),
    (g) => Fr.number(g, decimals: 2, signed: true),
  ),
  Indicator(
    'Coût moyen par trade',
    (m) => m.costPerTrade,
    (v) => Fr.usd(v, decimals: 2),
    (g) => '${Fr.number(g, decimals: 2, signed: true)}${Fr.nbsp}\$',
    better: Better.lower,
  ),
];

/// A setting of the run that may differ between runs (the seed is left out: it only
/// changes random draws, never the signals).
class RunSetting {
  const RunSetting(this.label, this.value);

  final String label;
  final String Function(RunSummary r) value;
}

final runSettings = <RunSetting>[
  RunSetting('Stratégie', (r) => r.strategy.name),
  RunSetting('Version', (r) => r.strategy.version),
  RunSetting('Empreinte', (r) => r.strategy.hash.replaceFirst('sha256:', '').substring(0, 8)),
  RunSetting('Période', (r) => '${Fr.date(r.period.start)} → ${Fr.date(r.period.end)}'),
  RunSetting('Périodes D62', (r) => r.period.touched.map((p) => p.label.toLowerCase()).join(', ')),
  RunSetting('Coûts', (r) => '×${Fr.nbsp}${Fr.compact(r.costMultiplier)}'),
  RunSetting('Capital', (r) => Fr.usd(r.capital)),
  RunSetting('Données', (r) => r.dataVersion ?? 'inconnue'),
  RunSetting('Commit', (r) => r.gitCommit ?? 'inconnu'),
];

/// Settings split into those that differ between [runs] and those shared by all.
({List<RunSetting> differ, List<(RunSetting, String)> same}) splitSettings(List<RunSummary> runs) {
  final differ = <RunSetting>[];
  final same = <(RunSetting, String)>[];
  for (final s in runSettings) {
    final values = runs.map(s.value).toSet();
    if (values.length > 1) {
      differ.add(s);
    } else {
      same.add((s, values.single));
    }
  }
  return (differ: differ, same: same);
}
