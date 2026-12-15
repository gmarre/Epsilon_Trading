import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';
import '../domain/replay_timeline.dart';

/// The candles of a trade up to the cursor, with its stop orders as a staircase.
///
/// Bars are placed by index (no gap for nights and weekends) and instants fall inside their
/// bar, so that a stop starts and ends at its real moment. Broker stops are plain lines, the
/// software stop of D80 is dashed; each order in force carries its quantity on the right.
/// The price range follows the bars seen: it never hints at what comes next.
class ReplayChart extends StatelessWidget {
  const ReplayChart({
    super.key,
    required this.timeline,
    required this.cursor,
    required this.step,
    this.height = 420,
  });

  final ReplayTimeline timeline;
  final ReplayCursor cursor;
  final ReplayStep step;
  final double height;

  /// Free room on the right, for the labels of the orders, as a share of the bars.
  static const _labelShare = 0.17;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final replay = timeline.replay;
    final trade = replay.trade;
    final daily = step == ReplayStep.daily;
    final all = daily ? replay.daily : timeline.barsOf(cursor.session);
    final bars = [
      for (final b in all)
        if (daily ? cursor.seesSession(b.time) : cursor.sees(b.time)) b,
    ];
    if (bars.isEmpty) return SizedBox(height: height);
    final first = daily ? timeline.firstShown : 0;
    final indexes = [for (var i = first; i < bars.length; i++) i];
    final entered = cursor.sees(trade.entryTime);
    final spans = timeline.spansAt(cursor, step);
    final fills = [
      for (final e in timeline.eventsAt(cursor))
        if ((e.kind == ReplayEventKind.entry || e.kind.sale) &&
            e.price != null &&
            (daily || sessionOf(e.time) == cursor.session))
          e,
    ];
    double x(DateTime t) => daily ? timeline.dailyX(t) : timeline.intradayX(t);

    // An intraday session keeps its full width; the daily chart grows with the cursor.
    final shown = daily ? math.max(indexes.length, 30) : all.length;
    final end = first + shown - 0.5;
    final right = end + shown * _labelShare;
    var low = double.infinity, high = double.negativeInfinity;
    void cover(double v) {
      low = math.min(low, v);
      high = math.max(high, v);
    }

    for (final b in bars.skip(first)) {
      cover(b.low);
      cover(b.high);
    }
    for (final s in spans) {
      cover(s.order.price);
    }
    if (entered) cover(trade.entryPrice);
    final span = math.max(high - low, trade.entryPrice * 0.002);
    final tick = niceStep(span * 1.3 / 6);
    final minimum = math.max(0.0, ((low - span * 0.22) / tick).floor() * tick);
    final maximum = ((high + span * 0.05) / tick).ceil() * tick;
    final maxVolume = bars.skip(first).fold(0, (m, b) => math.max(m, b.volume));

    return SizedBox(
      height: height,
      child: Semantics(
        label:
            'Bougies ${daily ? 'journalières' : 'de 5 minutes'} de ${trade.symbol}, '
            '${indexes.length} barres, ${timeline.stopsAt(cursor).length} ordres stop en place',
        child: SfCartesianChart(
          plotAreaBorderWidth: 0,
          // Candles and volumes share the centre of their slot.
          enableSideBySideSeriesPlacement: false,
          margin: EdgeInsets.zero,
          primaryXAxis: NumericAxis(
            minimum: first - 0.5,
            maximum: right,
            interval: math.max(1, (shown / 6).ceilToDouble()),
            axisLine: AxisLine(color: c.line),
            majorTickLines: const MajorTickLines(size: 0),
            majorGridLines: const MajorGridLines(width: 0),
            labelStyle: ChartStyle.labels(c),
            labelIntersectAction: AxisLabelIntersectAction.hide,
            edgeLabelPlacement: EdgeLabelPlacement.shift,
            axisLabelFormatter: (d) {
              // A label sits on a half slot: the bar it falls in.
              final i = d.value.floor() + 1;
              if (i < 0 || i >= (daily ? bars.length : all.length)) {
                return ChartAxisLabel('', ChartStyle.labels(c));
              }
              final t = all[i].time;
              return ChartAxisLabel(
                daily ? Fr.date(t) : Fr.time(newYorkWallClock(t)),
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
          annotations: _labels(
            context,
            spans,
            right: end + 0.3,
            width: shown * 1.17,
            range: maximum - minimum,
          ),
          series: <CartesianSeries<Object, num>>[
            ColumnSeries<int, num>(
              dataSource: indexes,
              yAxisName: 'volume',
              xValueMapper: (i, _) => i,
              yValueMapper: (i, _) => bars[i].volume,
              color: c.line,
              spacing: 0.2,
              animationDuration: 0,
            ),
            CandleSeries<int, num>(
              dataSource: indexes,
              xValueMapper: (i, _) => i,
              openValueMapper: (i, _) => bars[i].open,
              highValueMapper: (i, _) => bars[i].high,
              lowValueMapper: (i, _) => bars[i].low,
              closeValueMapper: (i, _) => bars[i].close,
              bullColor: c.gain,
              bearColor: c.loss,
              enableSolidCandles: true,
              animationDuration: 0,
            ),
            if (daily && replay.averageLabel != null)
              LineSeries<int, num>(
                dataSource: indexes,
                xValueMapper: (i, _) => i,
                yValueMapper: (i, _) => replay.averages[i],
                color: c.muted,
                width: 1.5,
                animationDuration: 0,
              ),
            if (entered)
              _line(
                c,
                [(first - 0.5, trade.entryPrice), (right, trade.entryPrice)],
                color: c.accent,
                width: 1,
                dashes: const [2, 3],
              ),
            for (final path in staircases(spans)) _line(c, path),
            for (final s in spans)
              if (s.order.software)
                _line(c, [(s.from, s.order.price), (s.to, s.order.price)], dashes: const [4, 3]),
            for (final entry in [true, false])
              ScatterSeries<ReplayEvent, num>(
                dataSource: [
                  for (final e in fills)
                    if ((e.kind == ReplayEventKind.entry) == entry) e,
                ],
                xValueMapper: (e, _) => x(e.time),
                yValueMapper: (e, _) => e.price,
                color: entry ? c.gain : c.loss,
                markerSettings: MarkerSettings(
                  isVisible: true,
                  shape: entry ? DataMarkerType.triangle : DataMarkerType.invertedTriangle,
                  width: 12,
                  height: 12,
                  color: entry ? c.gain : c.loss,
                  borderColor: c.panel,
                  borderWidth: 2,
                ),
                animationDuration: 0,
              ),
          ],
        ),
      ),
    );
  }

  static LineSeries<(double, double), num> _line(
    NoamColors c,
    List<(double, double)> path, {
    Color? color,
    double width = 2,
    List<double>? dashes,
  }) => LineSeries<(double, double), num>(
    dataSource: path,
    xValueMapper: (p, _) => p.$1,
    yValueMapper: (p, _) => p.$2,
    color: color ?? c.text,
    width: width,
    dashArray: dashes,
    animationDuration: 0,
  );

  /// One path per tranche: the price of its broker stop over time. Tranches whose stops are
  /// merged draw the same line.
  static List<List<(double, double)>> staircases(List<StopSpan> spans) {
    final tranches = {for (final s in spans) ...s.order.tranches}.toList()..sort();
    return [
      for (final t in tranches)
        [
          for (final s in spans)
            if (!s.order.software && s.order.tranches.contains(t)) ...[
              (s.from, s.order.price),
              (s.to, s.order.price),
            ],
        ],
    ].where((p) => p.isNotEmpty).toList();
  }

  /// `× 27 · 187,91` on the right of each order in force; the quantity of an order that is
  /// over stands by its line. Labels too close to each other are moved apart.
  List<CartesianChartAnnotation> _labels(
    BuildContext context,
    List<StopSpan> spans, {
    required double right,
    required double width,
    required double range,
  }) {
    final c = context.noam;
    final line = range * 17 / (height - 24); // height of a label, in price
    final style = context.mono.copyWith(fontSize: 11);
    CartesianChartAnnotation at(
      double x,
      double y,
      Widget child, {
      ChartAlignment vertical = ChartAlignment.center,
    }) => CartesianChartAnnotation(
      widget: child,
      coordinateUnit: CoordinateUnit.point,
      region: AnnotationRegion.plotArea,
      x: x,
      y: y,
      horizontalAlignment: ChartAlignment.near,
      verticalAlignment: vertical,
    );
    final active = [
      for (final s in spans)
        if (s.active) s,
    ]..sort((a, b) => a.order.price.compareTo(b.order.price));
    final out = <CartesianChartAnnotation>[];
    var last = double.negativeInfinity;
    for (final s in active) {
      last = math.max(s.order.price, last + line);
      out.add(
        at(
          right,
          last,
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 4),
            color: c.panel,
            child: Text(
              '×${Fr.nbsp}${Fr.number(s.order.qty)} · ${Fr.price(s.order.price)}',
              style: style.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        ),
      );
    }
    // On the side of the stop away from the price, where there are no candles.
    final away = timeline.replay.isShort ? ChartAlignment.far : ChartAlignment.near;
    final placed = <(double, double)>[];
    for (final s in spans) {
      if (s.active) continue;
      // Skipped where it would cover another quantity: the journal has them all.
      final near = placed.any(
        (p) => (p.$1 - s.from).abs() < width * 0.07 && (p.$2 - s.order.price).abs() < line,
      );
      if (near) continue;
      placed.add((s.from, s.order.price));
      out.add(
        at(
          s.from,
          s.order.price,
          Text('×${Fr.nbsp}${Fr.number(s.order.qty)}', style: style.copyWith(color: c.muted)),
          vertical: away,
        ),
      );
    }
    return out;
  }
}
