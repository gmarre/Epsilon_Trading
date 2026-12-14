import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../api/models.dart';
import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import 'chart_style.dart';

/// Equity of the strategy against the benchmark, with the drawdown below (Syncfusion).
class EquityChart extends StatefulWidget {
  const EquityChart({
    super.key,
    required this.points,
    this.benchmarkLabel = 'SPY',
    this.height = 220,
    this.drawdownHeight = 80,
    this.animate = true,
  });

  final List<EquityPoint> points;
  final String benchmarkLabel;
  final double height;
  final double drawdownHeight;
  final bool animate;

  @override
  State<EquityChart> createState() => _EquityChartState();
}

class _EquityChartState extends State<EquityChart> {
  // Kept across rebuilds: recreating the behaviours would reset zoom and trackball.
  late final _trackball = TrackballBehavior(
    enable: true,
    activationMode: ActivationMode.singleTap,
    tooltipDisplayMode: TrackballDisplayMode.groupAllPoints,
  );
  late final _zoom = ZoomPanBehavior(
    enablePanning: true,
    enableMouseWheelZooming: true,
    zoomMode: ZoomMode.x,
  );

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final duration = widget.animate ? 600.0 : 0.0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SizedBox(
          height: widget.height,
          child: Semantics(
            label: 'Courbe d\'equity de la stratégie comparée au ${widget.benchmarkLabel}',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: EdgeInsets.zero,
              // Dates are read on the drawdown chart below.
              primaryXAxis: ChartStyle.dateAxis(c, visible: false),
              primaryYAxis: ChartStyle.valueAxis(c, format: (v) => Fr.usd(v)),
              trackballBehavior: _trackball,
              zoomPanBehavior: _zoom,
              series: [
                LineSeries<EquityPoint, DateTime>(
                  name: widget.benchmarkLabel,
                  dataSource: widget.points,
                  xValueMapper: (p, _) => p.date,
                  yValueMapper: (p, _) => p.benchmark,
                  color: c.muted,
                  width: 1.5,
                  animationDuration: duration,
                ),
                LineSeries<EquityPoint, DateTime>(
                  name: 'Stratégie',
                  dataSource: widget.points,
                  xValueMapper: (p, _) => p.date,
                  yValueMapper: (p, _) => p.equity,
                  color: c.accent,
                  width: 2.5,
                  animationDuration: duration,
                ),
              ],
            ),
          ),
        ),
        SizedBox(
          height: widget.drawdownHeight,
          child: Semantics(
            label: 'Drawdown de la stratégie',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: const EdgeInsets.only(top: 4),
              primaryXAxis: ChartStyle.dateAxis(c),
              primaryYAxis: ChartStyle.valueAxis(
                c,
                format: (v) => Fr.percent(v, decimals: 0),
                maximum: 0,
              ),
              series: [
                AreaSeries<EquityPoint, DateTime>(
                  name: 'Drawdown',
                  dataSource: widget.points,
                  xValueMapper: (p, _) => p.date,
                  yValueMapper: (p, _) => p.drawdown,
                  color: c.loss.withValues(alpha: 0.35),
                  borderColor: c.loss,
                  borderWidth: 1,
                  animationDuration: duration,
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// Legend line of a series: coloured dash and label.
class LegendDash extends StatelessWidget {
  const LegendDash({super.key, required this.color, required this.label});

  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    spacing: 6,
    children: [
      Container(width: 18, height: 3, color: color),
      Text(label, style: TextStyle(fontSize: 12, color: context.noam.muted)),
    ],
  );
}
