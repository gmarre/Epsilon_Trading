import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../api/models.dart';
import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import 'chart_style.dart';

/// Candlesticks of a trade with its entry, initial stop and exit (Syncfusion).
///
/// Design system §6: candles in `gain` / `loss`, volume as `line` bars under the
/// price, entry and exit as `gain` / `loss` triangles. No animation (§1).
class TradeChart extends StatefulWidget {
  const TradeChart({
    super.key,
    required this.bars,
    required this.trade,
    this.height = 300,
    this.animate = false,
    this.onFirstFrame,
  });

  final List<Bar> bars;
  final Trade? trade;
  final double height;
  final bool animate;

  /// Called once the chart has been laid out and painted (prototype timings).
  final VoidCallback? onFirstFrame;

  @override
  State<TradeChart> createState() => _TradeChartState();
}

class _TradeChartState extends State<TradeChart> {
  late final _zoom = ZoomPanBehavior(
    enablePanning: true,
    enableMouseWheelZooming: true,
    zoomMode: ZoomMode.x,
  );
  late final _trackball = TrackballBehavior(enable: true, activationMode: ActivationMode.singleTap);

  @override
  void initState() {
    super.initState();
    if (widget.onFirstFrame != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) => widget.onFirstFrame!());
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final t = widget.trade;
    final duration = widget.animate ? 400.0 : 0.0;
    DateTime session(DateTime instant) => DateTime.utc(instant.year, instant.month, instant.day);
    final marks = t == null
        ? const <_Mark>[]
        : [
            _Mark(session(t.entryTime), t.entryPrice, true),
            if (t.exitPrice case final exit?) _Mark(session(t.exitTime), exit, false),
          ];
    PlotBand level(double price, Color color, String text) => PlotBand(
      start: price,
      end: price,
      borderColor: color,
      borderWidth: 1,
      dashArray: const [5, 4],
      text: '$text ${Fr.price(price)}',
      textStyle: TextStyle(color: color, fontSize: 11),
      horizontalTextAlignment: TextAnchor.end,
      verticalTextAlignment: TextAnchor.start,
      shouldRenderAboveSeries: true,
    );
    // Explicit range: by default the price axis starts at zero and flattens the candles.
    var low = double.infinity, high = double.negativeInfinity;
    for (final b in widget.bars) {
      if (b.low < low) low = b.low;
      if (b.high > high) high = b.high;
    }
    if (t != null && t.initialStop < low) low = t.initialStop;
    final pad = (high - low) * 0.05;
    // Volume on its own hidden axis, scaled to fill the bottom fifth of the chart.
    final maxVolume = widget.bars.fold(0, (m, b) => b.volume > m ? b.volume : m);
    // The price range grows by a quarter below the lows to leave room for the volume.
    final priceMin = low - pad - (high - low) * 0.25;
    return SizedBox(
      height: widget.height,
      child: Semantics(
        label: t == null
            ? 'Graphique en bougies'
            : 'Graphique en bougies du trade ${t.symbol} avec entrée, stop initial et sortie',
        child: SfCartesianChart(
          plotAreaBorderWidth: 0,
          margin: EdgeInsets.zero,
          primaryXAxis: ChartStyle.sessionAxis(c),
          primaryYAxis: ChartStyle.valueAxis(
            c,
            minimum: widget.bars.isEmpty ? null : priceMin,
            maximum: widget.bars.isEmpty ? null : high + pad,
            plotBands: [
              if (t != null) level(t.entryPrice, c.accent, 'Entrée'),
              if (t != null) level(t.initialStop, c.loss, 'Stop initial'),
            ],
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
              dataSource: widget.bars,
              yAxisName: 'volume',
              xValueMapper: (b, _) => b.time,
              yValueMapper: (b, _) => b.volume,
              color: c.line,
              spacing: 0.2,
              animationDuration: 0,
              enableTooltip: false,
            ),
            CandleSeries<Bar, DateTime>(
              name: t?.symbol ?? 'Cours',
              dataSource: widget.bars,
              xValueMapper: (b, _) => b.time,
              openValueMapper: (b, _) => b.open,
              highValueMapper: (b, _) => b.high,
              lowValueMapper: (b, _) => b.low,
              closeValueMapper: (b, _) => b.close,
              bullColor: c.gain,
              bearColor: c.loss,
              enableSolidCandles: true,
              animationDuration: duration,
            ),
            for (final entry in [true, false])
              ScatterSeries<_Mark, DateTime>(
                name: entry ? 'Entrée' : 'Sortie',
                dataSource: [
                  for (final m in marks)
                    if (m.entry == entry) m,
                ],
                xValueMapper: (m, _) => m.date,
                yValueMapper: (m, _) => m.price,
                color: entry ? c.gain : c.loss,
                markerSettings: MarkerSettings(
                  isVisible: true,
                  shape: entry ? DataMarkerType.triangle : DataMarkerType.invertedTriangle,
                  width: 12,
                  height: 12,
                  color: entry ? c.gain : c.loss,
                  borderColor: c.panel,
                  borderWidth: 1,
                ),
                animationDuration: 0,
              ),
          ],
        ),
      ),
    );
  }
}

class _Mark {
  const _Mark(this.date, this.price, this.entry);

  final DateTime date;
  final double price;
  final bool entry;
}
