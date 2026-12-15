import 'dart:math' as math;

import '../../../core/api/lab/lab_models.dart';

/// Trades under which a bar is drawn faded: too few to read anything (display only).
const fewTrades = 30;

/// Result over several bins or trades.
class LabSummary {
  const LabSummary({required this.trades, required this.winRate, required this.expectancyR});

  factory LabSummary.ofProfile(MeasureProfile p) {
    final n = p.trades;
    double total(double? Function(MeasureBin) v) =>
        p.bins.fold(0.0, (s, b) => s + (v(b) ?? 0) * b.trades);
    return LabSummary(
      trades: n,
      winRate: n == 0 ? null : total((b) => b.winRate) / n,
      expectancyR: n == 0 ? null : total((b) => b.expectancyR) / n,
    );
  }

  /// Over the trades that the results count.
  factory LabSummary.ofTrades(Iterable<LabCandidate> candidates) {
    final results = [
      for (final c in candidates)
        if (c.counted) c.resultR!,
    ];
    final n = results.length;
    return LabSummary(
      trades: n,
      winRate: n == 0 ? null : results.where((r) => r > 0).length / n,
      expectancyR: n == 0 ? null : results.fold(0.0, (s, r) => s + r) / n,
    );
  }

  final int trades;

  /// Null without a trade.
  final double? winRate;
  final double? expectancyR;
}

/// Expectancy of the highest bin minus that of the lowest one, with its 95 % margin; null when
/// one of them has no margin.
({double value, double margin})? spread(MeasureProfile p) {
  if (p.bins.length < 2) return null;
  final low = p.bins.first, high = p.bins.last;
  final (a, b) = (low.margin, high.margin);
  if (a == null || b == null) return null;
  return (value: high.expectancyR! - low.expectancyR!, margin: math.sqrt(a * a + b * b));
}

/// One measure per base: on the window the closest to [window] when it has several.
List<LabMeasure> measuresAtWindow(List<LabMeasure> measures, int window) {
  final chosen = <String, LabMeasure>{};
  for (final m in measures) {
    final held = chosen[m.base];
    if (held == null || (m.window! - window).abs() < (held.window! - window).abs()) {
      chosen[m.base] = m;
    }
  }
  return chosen.values.toList();
}

/// The rows and columns of [keys] only, in their order.
MeasureCorrelations subset(MeasureCorrelations all, List<String> keys) {
  final known = [
    for (final k in keys)
      if (all.keys.contains(k)) k,
  ];
  final at = [for (final k in known) all.keys.indexOf(k)];
  return MeasureCorrelations(
    keys: known,
    matrix: [
      for (final i in at) [for (final j in at) all.matrix[i][j]],
    ],
  );
}
