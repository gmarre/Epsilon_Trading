import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/lab_stats.dart';
import 'lab_page_frame.dart';

/// Result of each bin of a measure, in three plots on the same bins: one scale each.
class DecileCharts extends StatelessWidget {
  const DecileCharts({super.key, required this.measure, required this.profile});

  final LabMeasure measure;
  final MeasureProfile profile;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final all = LabSummary.ofProfile(profile);
    Color fade(Color color, MeasureBin b) =>
        b.trades < fewTrades ? color.withValues(alpha: 0.35) : color;
    final low = [
      0.0,
      for (final b in profile.bins) ...[
        ?b.expectancyR,
        if (b.margin != null) b.expectancyR! - b.margin!,
      ],
    ].reduce(math.min);
    final high = [
      0.0,
      for (final b in profile.bins) ...[
        ?b.expectancyR,
        if (b.margin != null) b.expectancyR! + b.margin!,
      ],
    ].reduce(math.max);
    final most = profile.bins.fold(0, (m, b) => math.max(m, b.trades));
    final best = profile.bins.fold(0.0, (m, b) => math.max(m, b.winRate ?? 0));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        _plot(
          context,
          title: 'Espérance par décile, en R',
          height: 230,
          axis: _axis(
            c,
            low,
            high,
            ticks: 5,
            format: (v) => Fr.number(v, decimals: 2, signed: true),
          ),
          value: (b) => b.expectancyR,
          color: (b) => fade(b.expectancyR! >= 0 ? c.gain : c.loss, b),
          reference: all.expectancyR,
          margins: true,
          legend: [
            LegendDash(color: c.text, label: 'Marge à 95 %'),
            LegendDash(color: c.muted, label: 'Tous les déciles', dashed: true),
          ],
        ),
        _plot(
          context,
          title: 'Taux de réussite',
          height: 130,
          axis: _axis(c, 0, best, ticks: 3, format: (v) => Fr.percent(v, decimals: 0)),
          value: (b) => b.winRate,
          color: (b) => fade(c.muted, b),
          reference: all.winRate,
        ),
        _plot(
          context,
          title: 'Nombre de trades',
          height: 120,
          axis: _axis(c, 0, most.toDouble(), ticks: 3, format: (v) => Fr.number(v)),
          value: (b) => b.trades,
          color: (b) => fade(c.muted, b),
        ),
      ],
    );
  }

  static NumericAxis _axis(
    NoamColors c,
    double low,
    double high, {
    required int ticks,
    required String Function(num) format,
  }) {
    final step = niceStep(math.max((high - low) / ticks, 0.01));
    return ChartStyle.valueAxis(
      c,
      labelsExtent: 48,
      minimum: (low / step).floor() * step,
      maximum: math.max((high / step).ceil(), 1) * step,
      interval: step,
      format: format,
    );
  }

  Widget _plot(
    BuildContext context, {
    required String title,
    required double height,
    required NumericAxis axis,
    required num? Function(MeasureBin) value,
    required Color Function(MeasureBin) color,
    double? reference,
    bool margins = false,
    List<Widget> legend = const [],
  }) {
    final c = context.noam;
    final bins = profile.bins;
    final known = [
      for (final b in bins)
        if (value(b) != null) b,
    ];
    final ends = [0.0, bins.length + 1.0];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: [
        Wrap(
          spacing: 14,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(title, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            ...legend,
          ],
        ),
        SizedBox(
          height: height,
          child: Semantics(
            label: '$title, ${measure.title}. Les valeurs sont dans le tableau.',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: EdgeInsets.zero,
              enableSideBySideSeriesPlacement: false,
              primaryXAxis: NumericAxis(
                minimum: ends.first,
                maximum: ends.last,
                interval: 1,
                axisLine: AxisLine(color: c.line),
                majorTickLines: const MajorTickLines(size: 0),
                majorGridLines: const MajorGridLines(width: 0),
                axisLabelFormatter: (d) {
                  final i = d.value.round();
                  return ChartAxisLabel(
                    i < 1 || i > bins.length ? '' : _tick(bins[i - 1]),
                    ChartStyle.labels(c),
                  );
                },
                maximumLabels: 12,
              ),
              primaryYAxis: axis,
              tooltipBehavior: TooltipBehavior(
                enable: true,
                activationMode: ActivationMode.singleTap,
                duration: 4000,
                builder: (data, point, series, pointIndex, seriesIndex) =>
                    data is MeasureBin ? _Tooltip(measure: measure, bin: data) : const SizedBox(),
              ),
              series: <CartesianSeries<Object, num>>[
                ColumnSeries<MeasureBin, num>(
                  dataSource: known,
                  xValueMapper: (b, _) => b.rank,
                  yValueMapper: (b, _) => value(b),
                  pointColorMapper: (b, _) => color(b),
                  width: 0.62,
                  borderRadius: const BorderRadius.all(Radius.circular(3)),
                  animationDuration: 0,
                ),
                if (reference != null)
                  LineSeries<double, num>(
                    dataSource: ends,
                    xValueMapper: (x, _) => x,
                    yValueMapper: (_, _) => reference,
                    color: c.muted,
                    width: 1,
                    dashArray: const [4, 3],
                    enableTooltip: false,
                    animationDuration: 0,
                  ),
                if (margins)
                  for (final b in known)
                    if (b.margin case final m?)
                      LineSeries<double, num>(
                        dataSource: [b.expectancyR! - m, b.expectancyR! + m],
                        xValueMapper: (_, _) => b.rank,
                        yValueMapper: (y, _) => y,
                        color: c.text,
                        width: 1.5,
                        enableTooltip: false,
                        animationDuration: 0,
                      ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  String _tick(MeasureBin b) => measure.isFlag ? measureValue(measure, b.from) : '${b.rank}';
}

/// `0,12 à 0,2 ADR`: the range of a bin.
String binRange(LabMeasure m, MeasureBin b) => m.isFlag || b.from == b.to
    ? measureValue(m, b.from)
    : '${labNumber(b.from)} à ${measureValue(m, b.to)}';

/// `+0,12 ± 0,30`.
String binExpectancy(MeasureBin b) => switch ((b.expectancyR, b.margin)) {
  (null, _) => '—',
  (final e?, null) => Fr.number(e, decimals: 2, signed: true),
  (final e?, final m?) =>
    '${Fr.number(e, decimals: 2, signed: true)} ±${Fr.nbsp}${Fr.number(m, decimals: 2)}',
};

class _Tooltip extends StatelessWidget {
  const _Tooltip({required this.measure, required this.bin});

  final LabMeasure measure;
  final MeasureBin bin;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: c.chip,
        border: Border.all(color: c.line),
        borderRadius: NoamTokens.borderRadius,
      ),
      child: DefaultTextStyle.merge(
        style: TextStyle(fontSize: 12, color: c.text),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(binRange(measure, bin), style: const TextStyle(fontWeight: FontWeight.w600)),
            Text('${binExpectancy(bin)}${Fr.nbsp}R'),
            Text(
              '${Fr.number(bin.trades)} trades'
              '${bin.winRate == null ? '' : ', ${Fr.percent(bin.winRate!, decimals: 0)} gagnants'}',
            ),
          ],
        ),
      ),
    );
  }
}
