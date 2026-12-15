import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/band_strip.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/charts/equity_chart.dart' show EquityChart, LegendDash;
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/regime_stats.dart';

/// Sizes of the situational awareness, largest first.
const regimeSizes = [1.5, 1.0, 0.5, 0.25];

/// `×0,25`; a missing size blocks the entries.
String sizeLabel(double? size) {
  if (size == null) return 'bloqué';
  final decimals = size == size.roundToDouble() ? 0 : (size * 10 == (size * 10).round() ? 1 : 2);
  return '×${Fr.number(size, decimals: decimals)}';
}

/// Full size and more in the accent, reduced sizes in the loss colour, darker at each cut.
Color sizeColor(NoamColors c, double? size) => switch (size) {
  null => c.muted,
  >= 1.5 => c.accent.withValues(alpha: 0.5),
  >= 1 => c.accent.withValues(alpha: 0.2),
  >= 0.5 => c.loss.withValues(alpha: 0.25),
  _ => c.loss.withValues(alpha: 0.6),
};

/// The regime over time: the size allowed, the reference index, then each condition with its
/// threshold, and the sizes taken at the entries. All plots share the same dates.
class RegimeCharts extends StatelessWidget {
  const RegimeCharts({super.key, required this.regime, required this.summary});

  final RunRegime regime;

  /// The period shown.
  final RegimeSummary summary;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final points = summary.points;
    final reference = regime.reference;
    bool any(Object? Function(RegimePoint) value) => points.any((p) => value(p) != null);
    final dates = [for (final p in points) p.session];
    final sizes = {...regimeSizes, ...summary.bySize.keys.nonNulls}.toList()
      ..sort((a, b) => b.compareTo(a));
    final rows = sizes.reversed.toList(); // smallest at the bottom
    final fills = [
      for (final p in points)
        for (final s in {?p.sizeUsedMin, ?p.sizeUsedMax}) (session: p.session, size: s),
    ];

    int above(int n) => points.where((p) => p.indicesAbove == n).length;

    LineSeries<RegimePoint, DateTime> line(
      String name,
      num? Function(RegimePoint) value,
      Color color, {
      double width = 1.5,
      List<double>? dashes,
    }) => LineSeries<RegimePoint, DateTime>(
      name: name,
      dataSource: points,
      xValueMapper: (p, _) => p.session,
      yValueMapper: (p, _) => value(p),
      color: color,
      width: width,
      dashArray: dashes,
      animationDuration: 0,
    );

    LineSeries<RegimePoint, DateTime> limit(double threshold) =>
        line('Seuil', (_) => threshold, c.loss, width: 1, dashes: const [4, 3]);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        BandStrip(
          semanticLabel: 'Taille permise dans le temps',
          title: 'Taille permise (part des séances)',
          dates: dates,
          labelsExtent: EquityChart.labelsExtent,
          bands: [
            for (final s in spansOf(points, (p) => p.sizeMax))
              (from: s.from, to: s.to, color: sizeColor(c, s.value), text: null),
          ],
          legend: [
            for (final s in [...sizes, if (summary.bySize.containsKey(null)) null])
              (
                color: sizeColor(c, s),
                label:
                    '${sizeLabel(s)} '
                    '${Fr.percent(summary.share(summary.bySize[s] ?? 0), decimals: 0)}',
                present: summary.bySize.containsKey(s),
              ),
          ],
        ),
        if (any((p) => p.close))
          _Plot(
            title: reference,
            legend: [
              LegendDash(color: c.text, label: reference),
              LegendDash(color: c.accent, label: 'MM20'),
              LegendDash(color: c.muted, label: 'MM50', dashed: true),
            ],
            height: 200,
            axis: _axis(c, [
              for (final p in points) ...[p.close, p.ma20, p.ma50],
            ], ticks: 5),
            series: [
              line('MM50', (p) => p.ma50, c.muted, dashes: const [5, 4]),
              line('MM20', (p) => p.ma20, c.accent),
              line(reference, (p) => p.close, c.text),
            ],
          ),
        if (any((p) => p.vix))
          _Plot(
            title: 'VIX',
            threshold: regime.vixMax == null
                ? null
                : 'défavorable au-dessus de ${_short(regime.vixMax!)}',
            axis: _axis(c, [regime.vixMax, for (final p in points) p.vix]),
            series: [if (regime.vixMax case final t?) limit(t), line('VIX', (p) => p.vix, c.text)],
          ),
        if (any((p) => p.indicesAbove))
          BandStrip(
            semanticLabel: 'Indices au-dessus de leur MM20 dans le temps',
            title:
                'Indices au-dessus de leur MM20 (${regime.indices.join(', ')})'
                '${regime.participationMin == null ? '' : ', défavorable sous '
                          '${regime.participationMin}'}',
            dates: dates,
            labelsExtent: EquityChart.labelsExtent,
            bands: [
              for (final s in spansOf(points, (p) => p.indicesAbove))
                (from: s.from, to: s.to, color: _aboveColor(c, s.value), text: null),
            ],
            legend: [
              for (var n = regime.indices.length; n >= 0; n--)
                (
                  color: _aboveColor(c, n),
                  label: '$n : ${Fr.percent(summary.share(above(n)), decimals: 0)}',
                  present: above(n) > 0,
                ),
            ],
          ),
        if (any((p) => p.extensionAtr))
          _Plot(
            title: 'Extension de $reference depuis sa MM50, en ATR',
            threshold: regime.extensionMax == null
                ? null
                : 'défavorable à partir de ${_short(regime.extensionMax!)}',
            axis: _axis(c, [regime.extensionMax, for (final p in points) p.extensionAtr]),
            series: [
              if (regime.extensionMax case final t?) limit(t),
              line('Extension', (p) => p.extensionAtr, c.text),
            ],
          ),
        if (fills.isNotEmpty)
          _Plot(
            title: 'Tailles prises aux entrées',
            threshold: 'un point par séance et par taille',
            height: 120,
            axis: NumericAxis(
              opposedPosition: true,
              labelsExtent: EquityChart.labelsExtent,
              minimum: 0,
              maximum: rows.length + 1,
              interval: 1,
              axisLine: const AxisLine(width: 0),
              majorTickLines: const MajorTickLines(size: 0),
              majorGridLines: const MajorGridLines(width: 0),
              axisLabelFormatter: (d) {
                final i = d.value.round() - 1;
                return ChartAxisLabel(
                  i >= 0 && i < rows.length ? sizeLabel(rows[i]) : '',
                  ChartStyle.labels(c),
                );
              },
            ),
            dates: dates,
            trackball: false,
            series: [
              ScatterSeries<({DateTime session, double size}), DateTime>(
                dataSource: fills,
                xValueMapper: (f, _) => f.session,
                yValueMapper: (f, _) => rows.indexOf(f.size) + 1,
                pointColorMapper: (f, _) => f.size >= 1 ? c.accent : c.loss,
                markerSettings: const MarkerSettings(width: 5, height: 5, borderWidth: 0),
                animationDuration: 0,
              ),
            ],
          ),
      ],
    );
  }

  static String _short(double v) => Fr.number(v, decimals: v == v.roundToDouble() ? 0 : 1);

  /// Every index above in the accent; below the minimum of the strategy in the loss colour.
  Color _aboveColor(NoamColors c, int? above) {
    if (above == null) return c.muted;
    if (above < (regime.participationMin ?? 0)) {
      return c.loss.withValues(alpha: above == 0 ? 0.6 : 0.25);
    }
    return c.accent.withValues(alpha: above == regime.indices.length ? 0.5 : 0.2);
  }

  /// Value axis around [values] (missing ones skipped), on round steps.
  static NumericAxis _axis(NoamColors c, List<double?> values, {int ticks = 3}) {
    final known = values.nonNulls.toList();
    final low = known.reduce(math.min), high = known.reduce(math.max);
    final step = niceStep(math.max((high - low) / ticks, 0.1));
    return ChartStyle.valueAxis(
      c,
      labelsExtent: EquityChart.labelsExtent,
      minimum: (low / step).floor() * step,
      maximum: (high / step).ceil() * step,
      interval: step,
    );
  }
}

/// One plot with its title line; every plot carries its dates.
class _Plot extends StatelessWidget {
  const _Plot({
    required this.title,
    this.threshold,
    this.legend,
    required this.axis,
    required this.series,
    this.height = 120,
    this.dates,
    this.trackball = true,
  });

  final String title;

  /// What the dashed line means, after the title.
  final String? threshold;
  final List<Widget>? legend;
  final ChartAxis axis;
  final List<CartesianSeries<Object, DateTime>> series;
  final double height;

  /// Dates to cover when the series does not (entries only).
  final List<DateTime>? dates;
  final bool trackball;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: [
        Wrap(
          spacing: 14,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            if (legend == null)
              Text(title, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            if (threshold != null) Text(threshold!, style: TextStyle(fontSize: 12, color: c.muted)),
            ...?legend,
          ],
        ),
        SizedBox(
          height: height,
          child: Semantics(
            label: [title, ?threshold].join(', '),
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: EdgeInsets.zero,
              primaryXAxis: ChartStyle.dateAxis(c),
              primaryYAxis: axis,
              trackballBehavior: !trackball
                  ? null
                  : TrackballBehavior(
                      enable: true,
                      activationMode: ActivationMode.singleTap,
                      tooltipDisplayMode: TrackballDisplayMode.groupAllPoints,
                    ),
              series: <CartesianSeries<Object, DateTime>>[
                if (dates case final dates?)
                  LineSeries<DateTime, DateTime>(
                    dataSource: dates,
                    xValueMapper: (d, _) => d,
                    yValueMapper: (d, _) => 1,
                    color: Colors.transparent,
                    width: 0,
                    animationDuration: 0,
                  ),
                ...series,
              ],
            ),
          ),
        ),
      ],
    );
  }
}
