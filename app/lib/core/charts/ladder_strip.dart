import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../api/models.dart';
import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import 'chart_style.dart';

/// A stretch of sessions at one drawdown level.
typedef LevelSpan = ({DrawdownLevel level, DateTime from, DateTime to, int sessions});

/// Consecutive sessions at the same level; a span ends where the next one starts, so that
/// the strip has no gap. Points without a level are skipped.
List<LevelSpan> levelSpans(List<EquityPoint> points) {
  final out = <LevelSpan>[];
  for (final p in points) {
    final level = p.level;
    if (level == null) continue;
    if (out.isNotEmpty && out.last.level == level) {
      final last = out.removeLast();
      out.add((level: level, from: last.from, to: p.date, sessions: last.sessions + 1));
    } else {
      if (out.isNotEmpty) {
        final last = out.removeLast();
        out.add((level: last.level, from: last.from, to: p.date, sessions: last.sessions));
      }
      out.add((level: level, from: p.date, to: p.date, sessions: 1));
    }
  }
  return out;
}

/// Fill of a level: the accent at START, then the loss colour, darker at each level down.
Color levelColor(NoamColors c, DrawdownLevel level) => switch (level) {
  DrawdownLevel.start => c.accent.withValues(alpha: 0.25),
  _ => c.loss.withValues(alpha: 0.2 * level.index),
};

/// The drawdown levels START, DD1 to DD4 over time (MM-004), as a strip on the date axis
/// of the equity chart, with the share of sessions at each level below it.
class LadderStrip extends StatelessWidget {
  const LadderStrip({super.key, required this.points, this.labelsExtent, this.height = 30});

  final List<EquityPoint> points;
  final double? labelsExtent;
  final double height;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final spans = levelSpans(points);
    final total = spans.fold(0, (s, x) => s + x.sessions);
    final share = {
      for (final l in DrawdownLevel.values)
        l: spans.where((x) => x.level == l).fold(0, (s, x) => s + x.sessions) / total,
    };
    final text = TextStyle(fontSize: 11, color: c.text);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 4,
      children: [
        SizedBox(
          height: height,
          child: Semantics(
            label:
                'Paliers défensifs dans le temps : '
                '${[for (final l in DrawdownLevel.values)
                  if (share[l]! > 0) '${l.wire} ${Fr.percent(share[l]!, decimals: 0)}'].join(', ')}',
            child: SfCartesianChart(
              plotAreaBorderWidth: 0,
              margin: const EdgeInsets.only(top: 4),
              primaryXAxis: ChartStyle.dateAxis(
                c,
                visible: false,
                plotBands: [
                  for (final s in spans)
                    PlotBand(
                      start: s.from,
                      end: s.to,
                      color: levelColor(c, s.level),
                      // A name only where it fits: 4 % of the sessions or more.
                      text: s.sessions >= total * 0.04 ? s.level.wire : null,
                      textStyle: text,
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
                axisLabelFormatter: (details) => ChartAxisLabel('', ChartStyle.labels(c)),
              ),
              series: [
                // Carries the date range; the levels are the bands.
                LineSeries<EquityPoint, DateTime>(
                  dataSource: points,
                  xValueMapper: (p, _) => p.date,
                  yValueMapper: (p, _) => 0.5,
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
            Text('Paliers (part des séances)', style: TextStyle(fontSize: 12, color: c.muted)),
            for (final l in DrawdownLevel.values)
              Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  Container(
                    width: 12,
                    height: 12,
                    decoration: BoxDecoration(
                      color: levelColor(c, l),
                      border: Border.all(color: c.line),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                  Text(
                    '${l.wire} ${Fr.percent(share[l]!, decimals: 0)}',
                    style: TextStyle(fontSize: 12, color: c.muted),
                  ),
                ],
              ),
          ],
        ),
      ],
    );
  }
}
