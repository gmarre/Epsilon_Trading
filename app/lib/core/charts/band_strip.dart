import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import 'chart_style.dart';

typedef Band = ({DateTime from, DateTime to, Color color, String? text});
typedef BandLegend = ({Color color, String label, bool present});

/// A state over time, as coloured bands on the date axis of the charts around it, with its
/// legend below: every state is named there, colour is never alone.
class BandStrip extends StatelessWidget {
  const BandStrip({
    super.key,
    required this.semanticLabel,
    required this.title,
    required this.dates,
    required this.bands,
    required this.legend,
    this.labelsExtent,
    this.height = 30,
  });

  /// What the strip shows; the states present are added to it.
  final String semanticLabel;

  /// Heads the legend.
  final String title;

  /// Sessions of the charts around: they carry the date range of the axis.
  final List<DateTime> dates;
  final List<Band> bands;
  final List<BandLegend> legend;

  /// Width of the value labels of the charts around, so that the dates line up.
  final double? labelsExtent;
  final double height;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final muted = TextStyle(fontSize: 12, color: c.muted);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 4,
      children: [
        SizedBox(
          height: height,
          child: Semantics(
            label:
                '$semanticLabel : '
                '${[for (final l in legend)
                  if (l.present) l.label].join(', ')}',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: const EdgeInsets.only(top: 4),
              // Not `isVisible: false`: a hidden axis paints no band.
              primaryXAxis: DateTimeAxis(
                axisLine: const AxisLine(width: 0),
                majorTickLines: const MajorTickLines(size: 0),
                majorGridLines: const MajorGridLines(width: 0),
                labelPosition: ChartDataLabelPosition.inside,
                axisLabelFormatter: (details) => ChartAxisLabel('', ChartStyle.labels(c)),
                plotBands: [
                  for (final b in bands)
                    PlotBand(
                      start: b.from,
                      end: b.to,
                      color: b.color,
                      text: b.text,
                      textAngle: 0,
                      textStyle: TextStyle(fontSize: 11, color: c.text),
                      horizontalTextAlignment: TextAnchor.middle,
                      verticalTextAlignment: TextAnchor.middle,
                    ),
                ],
              ),
              primaryYAxis: NumericAxis(
                opposedPosition: true,
                minimum: 0,
                maximum: 1,
                interval: 1,
                labelsExtent: labelsExtent,
                axisLine: const AxisLine(width: 0),
                majorTickLines: const MajorTickLines(size: 0),
                majorGridLines: const MajorGridLines(width: 0),
                labelStyle: ChartStyle.labels(c),
                // Not empty: the gap of the labels of the charts around is kept.
                axisLabelFormatter: (details) => ChartAxisLabel(Fr.nbsp, ChartStyle.labels(c)),
              ),
              series: [
                // Carries the date range; the states are the bands.
                LineSeries<DateTime, DateTime>(
                  dataSource: dates,
                  xValueMapper: (d, _) => d,
                  yValueMapper: (d, _) => 0.5,
                  color: Colors.transparent,
                  width: 0,
                  animationDuration: 0,
                ),
              ],
            ),
          ),
        ),
        Wrap(
          spacing: 14,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(title, style: muted),
            for (final l in legend)
              Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  Container(
                    width: 12,
                    height: 12,
                    decoration: BoxDecoration(
                      color: l.color,
                      border: Border.all(color: c.line),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                  Text(l.label, style: muted),
                ],
              ),
          ],
        ),
      ],
    );
  }
}
