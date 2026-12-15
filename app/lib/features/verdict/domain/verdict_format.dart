import 'dart:math' as math;

import '../../../core/api/models.dart';
import '../../../core/format/fr_format.dart';

/// A value of a criterion in its unit: `320`, `+0,44 R`, `1,70`, `11,0 %`, `8,2 mois`.
String criterionValue(CriterionUnit unit, double value) => switch (unit) {
  CriterionUnit.trades => Fr.number(value),
  CriterionUnit.r => Fr.r(value),
  CriterionUnit.ratio => Fr.profitFactor(value),
  CriterionUnit.fraction => Fr.percent(value),
  CriterionUnit.months => '${Fr.number(value, decimals: 1)}${Fr.nbsp}mois',
};

/// The threshold as a condition: `≥ 100`, `> 0,15 R`, `≤ 27 %`, `≤ 12 mois`.
String criterionThreshold(VerdictCriterion c) {
  final sign = switch (c.operator) {
    '>=' => '≥',
    '<=' => '≤',
    final other => other,
  };
  final value = switch (c.unit) {
    CriterionUnit.trades || CriterionUnit.ratio => Fr.compact(c.threshold),
    CriterionUnit.r => '${Fr.compact(c.threshold)}${Fr.nbsp}R',
    CriterionUnit.fraction => '${Fr.compact(_clean(c.threshold * 100))}${Fr.nbsp}%',
    CriterionUnit.months => '${Fr.compact(c.threshold)}${Fr.nbsp}mois',
  };
  return '$sign${Fr.nbsp}$value';
}

/// 0.27 × 100 is 27.000000000000004: rounded before it is shown.
double _clean(double v) => (v * 1e6).roundToDouble() / 1e6;

/// A bin of a histogram: values from [from] (included) to [to].
typedef Bin = ({double from, double to, int count});

/// Bins of [width] aligned on its multiples, from the smallest to the largest value, empty
/// ones included: a gap in the draws stays visible.
List<Bin> histogramBins(List<double> values, {double width = 0.05}) {
  if (values.isEmpty) return const [];
  // A tiny margin: 0.15 / 0.05 is 2.9999999999999996.
  int index(double v) => (v / width + 1e-9).floor();
  final counts = <int, int>{};
  for (final v in values) {
    counts.update(index(v), (n) => n + 1, ifAbsent: () => 1);
  }
  final first = counts.keys.reduce(math.min);
  final last = counts.keys.reduce(math.max);
  return [
    for (var i = first; i <= last; i++)
      (from: i * width, to: (i + 1) * width, count: counts[i] ?? 0),
  ];
}
