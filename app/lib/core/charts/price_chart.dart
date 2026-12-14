import 'dart:math' show max;

import 'package:intl/intl.dart' show DateFormat;
import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../api/models.dart';
import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import '../time/new_york.dart';
import 'chart_style.dart';

/// A line drawn over the candles (moving average), `null` where it is not defined yet.
class PriceOverlay {
  const PriceOverlay(this.label, this.values, this.color, {this.dashed = false});

  final String label;
  final List<double?> values;
  final Color color;
  final bool dashed;
}

/// A session marked on the chart: split, earnings or correction.
class PriceEvent {
  const PriceEvent(this.date, this.label, this.color);

  final DateTime date;
  final String label;
  final Color color;
}

/// Candlesticks of an instrument with volume, overlays and marked sessions (Syncfusion).
///
/// Sessions follow each other without gaps. Intraday bars are placed at their New York
/// time (design system §1). No animation.
class PriceChart extends StatefulWidget {
  const PriceChart({
    super.key,
    required this.bars,
    required this.intraday,
    this.overlays = const [],
    this.events = const [],
    this.height = 320,
    this.label = 'Graphique en bougies',
  });

  final List<Bar> bars;
  final bool intraday;

  /// Same length as [bars].
  final List<PriceOverlay> overlays;
  final List<PriceEvent> events;
  final double height;
  final String label;

  @override
  State<PriceChart> createState() => _PriceChartState();
}

class _PriceChartState extends State<PriceChart> {
  late final _zoom = ZoomPanBehavior(
    enablePanning: true,
    enableMouseWheelZooming: true,
    zoomMode: ZoomMode.x,
  );
  late final _trackball = TrackballBehavior(enable: true, activationMode: ActivationMode.singleTap);

  DateTime _x(Bar b) => widget.intraday ? newYorkWallClock(b.time) : b.time;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final bars = widget.bars;
    var low = double.infinity, high = double.negativeInfinity;
    for (final b in bars) {
      if (b.low < low) low = b.low;
      if (b.high > high) high = b.high;
    }
    final pad = bars.isEmpty ? 0.0 : (high - low) * 0.05;
    // Round bounds on a 1-2-5 step, never below zero; room under the lows for volume.
    final step = bars.isEmpty ? 1.0 : niceStep((high - low) * 1.3 / 5);
    final double? minimum = bars.isEmpty
        ? null
        : max(0, ((low - pad - (high - low) * 0.25) / step).floor() * step);
    final double? maximum = bars.isEmpty ? null : ((high + pad) / step).ceil() * step;
    final maxVolume = bars.fold(0, (m, b) => b.volume > m ? b.volume : m);
    final indexed = [for (var i = 0; i < bars.length; i++) i];
    return SizedBox(
      height: widget.height,
      child: Semantics(
        label: widget.label,
        child: SfCartesianChart(
          plotAreaBorderWidth: 0,
          margin: EdgeInsets.zero,
          primaryXAxis: DateTimeCategoryAxis(
            axisLine: AxisLine(color: c.line),
            majorTickLines: const MajorTickLines(size: 0),
            majorGridLines: const MajorGridLines(width: 0),
            labelStyle: ChartStyle.labels(c),
            labelIntersectAction: AxisLabelIntersectAction.hide,
            dateFormat: DateFormat(widget.intraday ? 'dd/MM HH:mm' : 'dd/MM/yyyy'),
            plotBands: [
              for (final e in widget.events)
                PlotBand(
                  start: e.date,
                  end: e.date,
                  borderColor: e.color,
                  borderWidth: 1,
                  dashArray: const [4, 3],
                  text: e.label,
                  textStyle: TextStyle(color: e.color, fontSize: 11),
                  verticalTextAlignment: TextAnchor.start,
                  horizontalTextAlignment: TextAnchor.start,
                  textAngle: 0,
                  shouldRenderAboveSeries: true,
                ),
            ],
          ),
          primaryYAxis: ChartStyle.valueAxis(
            c,
            minimum: minimum,
            maximum: maximum,
            interval: bars.isEmpty ? null : step,
            format: (v) => Fr.price(v),
          ),
          axes: [
            NumericAxis(
              name: 'volume',
              isVisible: false,
              minimum: 0,
              maximum: maxVolume == 0 ? 1 : maxVolume * 5.0,
            ),
          ],
          zoomPanBehavior: _zoom,
          trackballBehavior: _trackball,
          series: <CartesianSeries<Object, DateTime>>[
            ColumnSeries<Bar, DateTime>(
              name: 'Volume',
              dataSource: bars,
              yAxisName: 'volume',
              xValueMapper: (b, _) => _x(b),
              yValueMapper: (b, _) => b.volume,
              color: c.line,
              spacing: 0.2,
              animationDuration: 0,
              enableTooltip: false,
            ),
            CandleSeries<Bar, DateTime>(
              name: 'Cours',
              dataSource: bars,
              xValueMapper: (b, _) => _x(b),
              openValueMapper: (b, _) => b.open,
              highValueMapper: (b, _) => b.high,
              lowValueMapper: (b, _) => b.low,
              closeValueMapper: (b, _) => b.close,
              bullColor: c.gain,
              bearColor: c.loss,
              enableSolidCandles: true,
              animationDuration: 0,
            ),
            for (final o in widget.overlays)
              LineSeries<int, DateTime>(
                name: o.label,
                dataSource: indexed,
                xValueMapper: (i, _) => _x(bars[i]),
                yValueMapper: (i, _) => o.values[i],
                color: o.color,
                width: 1.2,
                dashArray: o.dashed ? const [4, 3] : null,
                animationDuration: 0,
              ),
          ],
        ),
      ),
    );
  }
}

/// Simple moving average of the closes over [n] bars, `null` before the n-th bar.
List<double?> sma(List<Bar> bars, int n) {
  final out = List<double?>.filled(bars.length, null);
  var sum = 0.0;
  for (var i = 0; i < bars.length; i++) {
    sum += bars[i].close;
    if (i >= n) sum -= bars[i - n].close;
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

/// A step of 1, 2 or 5 times a power of ten, at least [raw].
double niceStep(double raw) {
  if (raw <= 0) return 1;
  var p = 1.0;
  while (p * 10 <= raw) {
    p *= 10;
  }
  while (p > raw) {
    p /= 10;
  }
  for (final m in [1, 2, 5]) {
    if (p * m >= raw) return p * m;
  }
  return p * 10;
}
