import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../format/fr_format.dart';
import '../theme/noam_colors.dart';
import 'band_strip.dart';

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
    return BandStrip(
      semanticLabel: 'Paliers défensifs dans le temps',
      title: 'Paliers (part des séances)',
      dates: [for (final p in points) p.date],
      labelsExtent: labelsExtent,
      height: height,
      bands: [
        for (final s in spans)
          (
            from: s.from,
            to: s.to,
            color: levelColor(c, s.level),
            // A name only where it fits: 4 % of the sessions or more.
            text: s.sessions >= total * 0.04 ? s.level.wire : null,
          ),
      ],
      legend: [
        for (final l in DrawdownLevel.values)
          (
            color: levelColor(c, l),
            label: '${l.wire} ${Fr.percent(share[l]!, decimals: 0)}',
            present: share[l]! > 0,
          ),
      ],
    );
  }
}
