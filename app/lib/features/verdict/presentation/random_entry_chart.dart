import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/verdict_format.dart';

/// Histogram of the expectancy of the random entries (D67), with the strategy as a line.
///
/// One neutral colour for the draws, the accent for the strategy, named on the line itself:
/// no legend to look up. A bar gives its range and its count on tap.
class RandomEntryChart extends StatefulWidget {
  const RandomEntryChart({
    super.key,
    required this.draws,
    required this.strategyR,
    this.height = 240,
  });

  final RandomDraws draws;

  /// Expectancy of the strategy, in R.
  final double strategyR;
  final double height;

  @override
  State<RandomEntryChart> createState() => _RandomEntryChartState();
}

class _RandomEntryChartState extends State<RandomEntryChart> {
  static const _width = 0.05;

  // Kept across rebuilds, as in the equity chart.
  late final _tooltip = TooltipBehavior(
    enable: true,
    activationMode: ActivationMode.singleTap,
    animationDuration: 0,
    builder: (data, _, _, _, _) {
      final b = data as Bin;
      final c = context.noam;
      return Container(
        padding: const EdgeInsets.all(8),
        decoration: BoxDecoration(
          color: c.chip,
          border: Border.all(color: c.line),
          borderRadius: NoamTokens.borderRadius,
        ),
        child: Text(
          '${Fr.r(b.from)} à ${Fr.r(b.to)} : ${Fr.number(b.count)} '
          'tirage${b.count > 1 ? 's' : ''}',
          style: TextStyle(color: c.text, fontSize: 12),
        ),
      );
    },
  );

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final r = widget.draws;
    final bins = histogramBins(r.expectancies);
    if (bins.isEmpty) return Text('Aucun tirage.', style: TextStyle(color: c.muted));
    final strategy = widget.strategyR;
    // The strategy stays in view, even far from every draw.
    final low = math.min(bins.first.from, strategy) - _width;
    final high = math.max(bins.last.to, strategy) + _width;
    final most = bins.fold(0, (m, b) => math.max(m, b.count));
    final labelLeft = strategy > (low + high) / 2;
    final name = 'Stratégie ${Fr.r(strategy)}';
    return SizedBox(
      height: widget.height,
      child: Semantics(
        label:
            'Histogramme de l\'espérance de ${r.draws} tirages d\'entrée au hasard, de '
            '${Fr.r(r.expectancies.reduce(math.min))} à ${Fr.r(r.expectancies.reduce(math.max))} ; '
            'la stratégie est à ${Fr.r(strategy)}',
        child: SfCartesianChart(
          plotAreaBorderWidth: 0,
          margin: EdgeInsets.zero,
          tooltipBehavior: _tooltip,
          primaryXAxis: NumericAxis(
            minimum: low,
            maximum: high,
            rangePadding: ChartRangePadding.none,
            edgeLabelPlacement: EdgeLabelPlacement.shift,
            axisLine: AxisLine(color: c.line),
            majorTickLines: const MajorTickLines(size: 0),
            majorGridLines: const MajorGridLines(width: 0),
            labelStyle: ChartStyle.labels(c),
            axisLabelFormatter: (d) =>
                ChartAxisLabel(Fr.number(d.value, decimals: 2, signed: true), ChartStyle.labels(c)),
            title: AxisTitle(
              text: 'Espérance du tirage (R)',
              textStyle: TextStyle(fontSize: 11, color: c.muted),
            ),
            plotBands: [
              PlotBand(
                start: strategy,
                end: strategy,
                borderColor: c.accent,
                borderWidth: 2,
                shouldRenderAboveSeries: true,
                text: labelLeft ? '$name  ' : '  $name',
                textAngle: 0,
                textStyle: TextStyle(fontSize: 12, color: c.text, fontWeight: FontWeight.w600),
                horizontalTextAlignment: labelLeft ? TextAnchor.end : TextAnchor.start,
                verticalTextAlignment: TextAnchor.start,
              ),
            ],
          ),
          // Room above the bars for the name of the line.
          primaryYAxis: ChartStyle.valueAxis(
            c,
            format: (v) => v == v.roundToDouble() ? Fr.number(v) : '',
            minimum: 0,
            maximum: (most * 1.25).ceilToDouble(),
          ),
          series: [
            ColumnSeries<Bin, double>(
              name: 'Tirages',
              dataSource: bins,
              xValueMapper: (b, _) => (b.from + b.to) / 2,
              yValueMapper: (b, _) => b.count,
              color: c.muted.withValues(alpha: 0.55),
              width: 1,
              spacing: 0.08,
              borderRadius: const BorderRadius.vertical(top: Radius.circular(3)),
              animationDuration: 0,
            ),
          ],
        ),
      ),
    );
  }
}
