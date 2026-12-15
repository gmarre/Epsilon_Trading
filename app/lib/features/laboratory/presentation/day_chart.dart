import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/models.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';
import '../../replay/domain/replay_timeline.dart';
import '../../replay/presentation/replay_chart.dart';

/// The 5-minute candles of a candidate on its day: the prices that decide of the entry, the
/// signals, and what the simulated trade did that day.
class DayChart extends StatelessWidget {
  const DayChart({super.key, required this.day, this.height = 420});

  final LabDay day;
  final double height;

  static const _barLength = Duration(minutes: 5);

  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, constraints) => _build(context, constraints.maxWidth));

  Widget _build(BuildContext context, double width) {
    final c = context.noam;
    final bars = day.bars;
    if (bars.isEmpty) return const Text('Aucune barre pour cette séance.');
    final replay = day.replay;
    final timeline = replay == null ? null : ReplayTimeline(replay);
    final close = ReplayCursor(day.session);
    final spans = timeline?.spansAt(close, ReplayStep.intraday) ?? const <StopSpan>[];
    final sales = [
      for (final e in replay?.events ?? const <ReplayEvent>[])
        if (e.kind.sale && e.price != null && sessionOf(e.time) == day.session) e,
    ];
    // An instant falls inside its bar, whose centre is its index.
    double x(DateTime t) => t.difference(bars.first.time).inSeconds / _barLength.inSeconds - 0.5;

    final prices = [
      for (final b in bars) ...[b.low, b.high],
      ?day.pivot,
      ?day.threshold,
      day.rangeHigh,
      for (final s in spans) s.order.price,
    ];
    final low = prices.reduce(math.min), high = prices.reduce(math.max);
    final span = math.max(high - low, high * 0.002), tick = niceStep(span * 1.3 / 6);
    final minimum = math.max(0.0, ((low - span * 0.2) / tick).floor() * tick);
    final maximum = ((high + span * 0.05) / tick).ceil() * tick;
    final maxVolume = bars.fold(0, (m, b) => math.max(m, b.volume));
    // Room on the right for the names of the lines, whatever the width.
    final plot = math.max(width - 60, 200.0);
    const labels = 96.0;
    final end = bars.length - 0.5, right = end + bars.length * labels / (plot - labels);

    LineSeries<(double, double), num> line(
      List<(double, double)> path,
      Color color, {
      double width = 1.5,
      List<double>? dashes,
    }) => LineSeries<(double, double), num>(
      dataSource: path,
      xValueMapper: (p, _) => p.$1,
      yValueMapper: (p, _) => p.$2,
      color: color,
      width: width,
      dashArray: dashes,
      animationDuration: 0,
    );

    ScatterSeries<(double, double), num> marks(
      List<(double, double)> points,
      DataMarkerType shape,
      Color color, {
      bool hollow = false,
    }) => ScatterSeries<(double, double), num>(
      dataSource: points,
      xValueMapper: (p, _) => p.$1,
      yValueMapper: (p, _) => p.$2,
      color: color,
      markerSettings: MarkerSettings(
        isVisible: true,
        shape: shape,
        width: 12,
        height: 12,
        color: hollow ? c.panel : color,
        borderColor: hollow ? color : c.panel,
        borderWidth: 2,
      ),
      animationDuration: 0,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        SizedBox(
          height: height,
          child: Semantics(
            label:
                'Bougies de 5 minutes de ${day.symbol}, ${bars.length} barres, '
                '${day.signals.length} signaux',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              enableSideBySideSeriesPlacement: false,
              margin: EdgeInsets.zero,
              primaryXAxis: NumericAxis(
                minimum: -0.5,
                maximum: right,
                interval: plot < 500 ? 24 : 12, // two hours, or one
                axisLine: AxisLine(color: c.line),
                majorTickLines: const MajorTickLines(size: 0),
                majorGridLines: const MajorGridLines(width: 0),
                labelIntersectAction: AxisLabelIntersectAction.hide,
                edgeLabelPlacement: EdgeLabelPlacement.shift,
                axisLabelFormatter: (d) {
                  final i = d.value.floor() + 1;
                  return ChartAxisLabel(
                    i < 0 || i >= bars.length ? '' : Fr.time(newYorkWallClock(bars[i].time)),
                    ChartStyle.labels(c),
                  );
                },
              ),
              primaryYAxis: ChartStyle.valueAxis(
                c,
                minimum: minimum,
                maximum: maximum,
                interval: tick,
                format: Fr.price,
              ),
              axes: [
                NumericAxis(
                  name: 'volume',
                  isVisible: false,
                  minimum: 0,
                  maximum: maxVolume == 0 ? 1 : maxVolume * 6.0,
                ),
              ],
              annotations: _labels(context, spans, at: end + 0.8, range: maximum - minimum),
              series: <CartesianSeries<Object, num>>[
                ColumnSeries<Bar, num>(
                  dataSource: bars,
                  yAxisName: 'volume',
                  xValueMapper: (_, i) => i,
                  yValueMapper: (b, _) => b.volume,
                  color: c.line,
                  spacing: 0.2,
                  animationDuration: 0,
                ),
                CandleSeries<Bar, num>(
                  dataSource: bars,
                  xValueMapper: (_, i) => i,
                  openValueMapper: (b, _) => b.open,
                  highValueMapper: (b, _) => b.high,
                  lowValueMapper: (b, _) => b.low,
                  closeValueMapper: (b, _) => b.close,
                  bullColor: c.gain,
                  bearColor: c.loss,
                  enableSolidCandles: true,
                  animationDuration: 0,
                ),
                // Known once the opening range is over.
                line([(day.rangeMinutes / 5 - 0.5, day.rangeHigh), (end, day.rangeHigh)], c.muted),
                if (day.pivot case final p?)
                  line([(-0.5, p), (end, p)], c.muted, dashes: const [5, 4]),
                if (day.threshold case final t?)
                  line([(day.rangeMinutes / 5 - 0.5, t), (end, t)], c.accent, dashes: const [2, 3]),
                for (final path in ReplayChart.staircases(spans)) line(path, c.text, width: 2),
                for (final s in spans)
                  if (s.order.software)
                    line(
                      [(s.from, s.order.price), (s.to, s.order.price)],
                      c.text,
                      width: 2,
                      dashes: const [4, 3],
                    ),
                marks(
                  [
                    for (final s in day.signals)
                      if (!s.entered) (x(s.time), s.price),
                  ],
                  DataMarkerType.circle,
                  c.loss,
                  hollow: true,
                ),
                marks(
                  [
                    for (final s in day.signals)
                      if (s.entered) (x(s.time), s.price),
                  ],
                  DataMarkerType.triangle,
                  c.gain,
                ),
                marks(
                  [for (final e in sales) (x(e.time), e.price!)],
                  DataMarkerType.invertedTriangle,
                  c.loss,
                ),
              ],
            ),
          ),
        ),
        _Legend(day: day, traded: replay != null),
      ],
    );
  }

  /// Name and price of each line on its right, moved apart when too close.
  List<CartesianChartAnnotation> _labels(
    BuildContext context,
    List<StopSpan> spans, {
    required double at,
    required double range,
  }) {
    final c = context.noam;
    final line = range * 16 / (height - 24);
    final wanted = [
      (price: day.rangeHigh, text: 'OR ${Fr.price(day.rangeHigh)}', color: c.muted),
      if (day.pivot case final p?) (price: p, text: 'Pivot ${Fr.price(p)}', color: c.muted),
      if (day.threshold case final t?) (price: t, text: 'Seuil ${Fr.price(t)}', color: c.accent),
      for (final s in spans)
        if (s.active)
          (
            price: s.order.price,
            text: '×${Fr.nbsp}${Fr.number(s.order.qty)} · ${Fr.price(s.order.price)}',
            color: c.text,
          ),
    ]..sort((a, b) => a.price.compareTo(b.price));
    var last = double.negativeInfinity;
    return [
      for (final w in wanted)
        CartesianChartAnnotation(
          coordinateUnit: CoordinateUnit.point,
          region: AnnotationRegion.plotArea,
          x: at,
          y: last = math.max(w.price, last + line),
          horizontalAlignment: ChartAlignment.near,
          widget: Text(w.text, style: context.mono.copyWith(fontSize: 11, color: w.color)),
        ),
    ];
  }
}

class _Legend extends StatelessWidget {
  const _Legend({required this.day, required this.traded});

  final LabDay day;
  final bool traded;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final muted = TextStyle(fontSize: 12, color: c.muted);
    Widget mark(IconData icon, Color color, String label, {double size = 18}) => Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 4,
      children: [
        Icon(icon, size: size, color: color),
        Text(label, style: muted),
      ],
    );
    return Wrap(
      spacing: 16,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        LegendDash(color: c.muted, label: 'Pivot', dashed: true),
        LegendDash(
          color: c.muted,
          label: 'Plus haut de l\'opening range (${day.rangeMinutes} min)',
        ),
        LegendDash(color: c.accent, label: 'Seuil d\'entrée', dashed: true),
        if (day.signals.any((s) => !s.entered))
          mark(Icons.circle_outlined, c.loss, 'Signal refusé', size: 12),
        if (traded) ...[
          mark(Icons.arrow_drop_up, c.gain, 'Entrée'),
          mark(Icons.arrow_drop_down, c.loss, 'Vente'),
          LegendDash(color: c.text, label: 'Stops (× actions)'),
        ],
      ],
    );
  }
}
