import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/resistance.dart';

/// Colour of the line the owner draws: the one hue that stays apart from the blue and the
/// orange of the candles, for colour-blind readers too. The engine's lines are in the accent.
Color drawnLineColor(BuildContext context) => Theme.of(context).brightness == Brightness.dark
    ? const Color(0xFFE34C9F)
    : const Color(0xFFBF3989);

/// Colour of the supports the owner draws: apart from the resistance and from the candles, by its
/// lightness too. The wider one is dashed.
Color supportLineColor(BuildContext context) => Theme.of(context).brightness == Brightness.dark
    ? const Color(0xFF56D4B0)
    : const Color(0xFF0B6E5B);

/// Dashes of the lines of the engine, on then off; null for a solid line.
const _solid = (1.0, 0.0), _longDash = (9.0, 4.0), _dash = (4.0, 3.0), _dots = (1.5, 2.5);

(double, double) _dashOf(SetupPivot p) => p.onBodies ? _dots : _dash;

/// Where bars and prices are on a chart of a given size. One more slot than bars: D, empty.
/// Only the bars from [first] on are in sight (a zoom on the last sessions); the positions stay
/// those of [bars], so lines that start earlier are cut at the left edge.
class SetupScale {
  SetupScale(this.bars, this.size, {required this.named, this.first = 0}) {
    for (final b in bars.skip(first)) {
      low = math.min(low, b.bar.low);
      high = math.max(high, b.bar.high);
    }
    _span = math.max(high - low, high * 0.002);
  }

  final List<SetupBar> bars;
  final Size size;

  /// The first bar in sight.
  final int first;

  /// Room on the right for the names of the lines.
  final bool named;
  double low = double.infinity, high = double.negativeInfinity;
  late final double _span;

  static const _axis = 46.0, _names = 66.0, volume = 34.0, dates = 16.0;

  double get span => _span;
  double get width => size.width - _axis - (named ? _names : 0);
  double get bottom => size.height - dates - volume - 4;

  /// Head room, for a line that rises above the last bars.
  double get _top => 4 + 0.07 * bottom;
  double get slot => width / (bars.length - first + 1);

  /// Centre of a bar; of D for the length of the bars.
  double x(num i) => (i - first + 0.5) * slot;
  double y(double price) => _top + (high - price) / _span * (bottom - _top);
  double priceAt(double dy) => high - (dy - _top) / (bottom - _top) * _span;
  int barAt(double dx) => ((dx / slot - 0.5).round() + first).clamp(first, bars.length - 1);
  Rect get plot => Rect.fromLTRB(0, 0, width, bottom + 2);

  Offset? at(LinePoint p) {
    final i = indexOf(bars, p.session);
    return i == null ? null : Offset(x(i), y(p.price));
  }

  /// Whether the bar [i] is in sight.
  bool shows(int i) => i >= first && i < bars.length;
}

/// A sign under a candle: a mark of the replay review (ADR 0106).
typedef ChartMarker = ({DateTime session, String sign, Color color});

/// A level across the chart: a stop, the low of a consolidation (ADR 0106).
typedef ChartGuide = ({double price, String name, Color color});

/// Daily candles of a setup up to D−1, with MM10, MM20, MM50, volume and an empty place for D.
/// Light on purpose: a page shows a dozen of them. [levels] and [lines] are those of the engine,
/// given once the chart is judged; [drawn] and [supports] are the lines of the owner.
class SetupChartView extends StatelessWidget {
  const SetupChartView({
    super.key,
    required this.bars,
    this.levels = const {},
    this.lines = const [],
    this.drawn,
    this.supports = const {},
    this.pointed,
    this.named = false,
    this.height = 220,
    this.first = 0,
    this.markers = const [],
    this.slotLabel = 'D',
    this.guides = const [],
  });

  final List<SetupBar> bars;

  /// Signs under the candles they mark.
  final List<ChartMarker> markers;

  /// Dashed levels across the chart, named on the right.
  final List<ChartGuide> guides;

  /// Name of the empty place after the last candle.
  final String slotLabel;

  /// The first bar in sight: a zoom on the last sessions.
  final int first;
  final Set<SetupPivot> levels;
  final List<PivotLine> lines;
  final (LinePoint, LinePoint)? drawn;
  final Map<DrawnSlot, (LinePoint, LinePoint)> supports;

  /// A point to mark: the one a click would take.
  final LinePoint? pointed;

  /// Names the lines on the right.
  final bool named;
  final double height;

  @override
  Widget build(BuildContext context) => RepaintBoundary(
    child: CustomPaint(
      size: Size(double.infinity, height),
      painter: _SetupPainter(
        bars: bars,
        levels: levels,
        lines: lines,
        drawn: drawn,
        supports: supports,
        pointed: pointed,
        named: named,
        first: first,
        markers: markers,
        slotLabel: slotLabel,
        guides: guides,
        colors: context.noam,
        own: drawnLineColor(context),
        under: supportLineColor(context),
        mono: context.mono,
      ),
    ),
  );
}

class _SetupPainter extends CustomPainter {
  _SetupPainter({
    required this.bars,
    required this.levels,
    required this.lines,
    required this.drawn,
    required this.supports,
    required this.pointed,
    required this.named,
    required this.first,
    required this.colors,
    required this.own,
    required this.under,
    required this.mono,
    this.markers = const [],
    this.slotLabel = 'D',
    this.guides = const [],
  });

  final int first;
  final List<ChartMarker> markers;
  final List<ChartGuide> guides;
  final String slotLabel;

  final List<SetupBar> bars;
  final Set<SetupPivot> levels;
  final List<PivotLine> lines;
  final (LinePoint, LinePoint)? drawn;
  final Map<DrawnSlot, (LinePoint, LinePoint)> supports;
  final LinePoint? pointed;
  final bool named;
  final NoamColors colors;
  final Color own;

  /// Of the supports.
  final Color under;
  final TextStyle mono;

  @override
  void paint(Canvas canvas, Size size) {
    if (bars.isEmpty) return;
    final s = SetupScale(bars, size, named: named, first: first);
    final shown = bars.indexed.skip(first);
    final width = s.width, slot = s.slot, low = s.low, high = s.high;
    final x = s.x, y = s.y;

    double text(String words, Offset at, {bool end = false, Color? color}) {
      final painter = TextPainter(
        text: TextSpan(
          text: words,
          style: mono.copyWith(fontSize: 10, color: color ?? colors.muted),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      painter.paint(canvas, at + Offset(end ? -painter.width : 0, -painter.height / 2));
      final w = painter.width;
      painter.dispose();
      return w;
    }

    // The place of D: what is judged, never shown.
    canvas.drawRect(
      Rect.fromLTRB(x(bars.length) - slot / 2, 0, width, size.height - SetupScale.dates),
      Paint()..color = colors.chip,
    );

    final grid = Paint()..color = colors.line.withValues(alpha: 0.5);
    final step = niceStep(s.span / 4);
    for (var v = (low / step).ceil() * step; v <= high; v += step) {
      canvas.drawLine(Offset(0, y(v)), Offset(width, y(v)), grid);
      text(Fr.number(v, decimals: step < 1 ? 2 : 0), Offset(width + 6, y(v)));
    }

    final body = math.max(1.0, slot * 0.66);
    final base = size.height - SetupScale.dates;
    final most = shown.fold(1, (m, e) => math.max(m, e.$2.bar.volume));
    for (final (i, b) in shown) {
      final up = b.bar.close >= b.bar.open;
      final paint = Paint()..color = up ? colors.gain : colors.loss;
      canvas
        ..drawRect(
          Rect.fromLTRB(
            x(i) - body / 2,
            base - b.bar.volume / most * SetupScale.volume,
            x(i) + body / 2,
            base,
          ),
          Paint()..color = colors.line,
        )
        ..drawLine(Offset(x(i), y(b.bar.high)), Offset(x(i), y(b.bar.low)), paint);
      final top = y(bodyTop(b));
      final end = y(bodyBottom(b));
      canvas.drawRect(
        Rect.fromLTRB(x(i) - body / 2, top, x(i) + body / 2, math.max(end, top + 1)),
        paint,
      );
    }

    void average(double? Function(SetupBar) of, Color color, {bool dashed = false}) {
      Offset? last;
      final paint = Paint()
        ..color = color
        ..strokeWidth = 1.3;
      for (final (i, b) in shown) {
        final v = of(b);
        final point = v == null || v < low || v > high ? null : Offset(x(i), y(v));
        if (last != null && point != null && !(dashed && i.isOdd)) {
          canvas.drawLine(last, point, paint);
        }
        last = point;
      }
    }

    average((b) => b.ma50, colors.muted, dashed: true);
    average((b) => b.ma20, colors.muted);
    average((b) => b.ma10, colors.text);

    final names = <(double, String, Color)>[];
    canvas
      ..save()
      ..clipRect(s.plot);
    for (final p in levels) {
      final price = p.of(bars), from = x(math.max(0, bars.length - p.sessions)) - slot / 2;
      _line(canvas, Offset(from, y(price)), Offset(width, y(price)), 1.5, _dashOf(p));
      names.add((y(price), p.shortLabel, colors.accent));
    }
    final fromImpulse = [
      for (final l in lines)
        if (!l.envelope) l,
    ];
    for (final l in lines) {
      // Both scales often find the same impulse, hence the same line: one name for the two.
      if (!l.envelope && l != fromImpulse.first && l.start == fromImpulse.first.start) continue;
      final name = l.envelope
          ? 'droite v1'
          : 'droite ${fromImpulse.where((o) => o.start == l.start).map((o) => o.scale).join('/')}';
      // One session separates D−1 from D: the line is known before the first bar too.
      final first = indexOf(bars, l.start.session);
      final from = first == null
          ? Offset(x(0), y(l.value - (l.value - l.end.price) * bars.length))
          : Offset(x(first), y(l.start.price));
      final end = Offset(x(bars.length), y(l.value));
      _line(canvas, from, end, 2, l.envelope ? _solid : _longDash);
      names.add((end.dy, name, colors.accent));
    }
    for (final g in guides) {
      final at = y(g.price);
      final paint = Paint()
        ..color = g.color
        ..strokeWidth = 1.5;
      for (var d = 0.0; d < width; d += 7) {
        canvas.drawLine(Offset(d, at), Offset(math.min(d + 4, width), at), paint);
      }
      names.add((at, '${g.name} ${Fr.number(g.price, decimals: 2)}', g.color));
    }
    for (final (line, name, color, dash) in [
      (drawn, 'votre trait', own, _solid),
      (supports[DrawnSlot.support], 'support', under, _solid),
      (supports[DrawnSlot.widerSupport], 'sup. large', under, _longDash),
    ]) {
      if (line == null) continue;
      final (from, to) = line;
      final price = lineAtD(bars, from, to);
      if (price == null) continue;
      final first = from.session.isBefore(to.session) ? from : to;
      final end = Offset(x(bars.length), y(price));
      _line(canvas, s.at(first)!, end, 2, dash, color: color);
      names.add((end.dy, name, color));
    }
    if (pointed == null ? null : s.at(pointed!) case final p?) {
      canvas.drawCircle(
        p,
        5,
        Paint()
          ..color = own
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2,
      );
    }
    canvas.restore();
    if (named) {
      names.sort((a, b) => a.$1.compareTo(b.$1));
      // Pushed apart downwards, then back up from the bottom.
      final at = [for (final n in names) n.$1.clamp(6.0, s.bottom)];
      for (var i = 1; i < at.length; i++) {
        at[i] = math.max(at[i], at[i - 1] + 12);
      }
      for (var i = at.length - 1, most = s.bottom; i >= 0; i--, most -= 12) {
        at[i] = math.min(at[i], most);
      }
      for (final (i, n) in names.indexed) {
        text(n.$2, Offset(width + SetupScale._axis, at[i]), color: n.$3);
      }
    }

    // Signs of the marks, stacked under the low of their candle.
    final stacked = <int, int>{};
    for (final m in markers) {
      final i = indexOf(bars, m.session);
      if (i == null || !s.shows(i)) continue;
      final row = stacked.update(i, (n) => n + 1, ifAbsent: () => 0);
      final at = math.min(y(bars[i].bar.low) + 9 + 12.0 * row, s.bottom - 4);
      final painter = TextPainter(
        text: TextSpan(
          text: m.sign,
          style: mono.copyWith(fontSize: 10, fontWeight: FontWeight.w700, color: m.color),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      painter.paint(canvas, Offset(x(i) - painter.width / 2, at - painter.height / 2));
      painter.dispose();
    }

    final foot = size.height - SetupScale.dates / 2 + 1;
    text(Fr.date(bars[first].bar.time), Offset(0, foot));
    text(
      Fr.date(bars.last.bar.time),
      Offset(x(bars.length) - slot / 2 - 4, foot),
      end: true,
      color: colors.text,
    );
    text(slotLabel, Offset(x(bars.length) - slot / 2, foot), color: colors.text);
  }

  void _line(
    Canvas canvas,
    Offset a,
    Offset b,
    double thickness,
    (double, double) dash, {
    Color? color,
  }) {
    final paint = Paint()
      ..color = color ?? colors.accent
      ..strokeWidth = thickness;
    final length = (b - a).distance;
    if (length == 0) return;
    final unit = (b - a) / length;
    final (on, off) = dash;
    if (off == 0) {
      canvas.drawLine(a, b, paint);
      return;
    }
    for (var d = 0.0; d < length; d += on + off) {
      canvas.drawLine(a + unit * d, a + unit * math.min(d + on, length), paint);
    }
  }

  @override
  bool shouldRepaint(_SetupPainter old) =>
      old.bars != bars ||
      !setEquals(old.levels, levels) ||
      !listEquals(old.lines, lines) ||
      old.drawn != drawn ||
      !mapEquals(old.supports, supports) ||
      old.pointed != pointed ||
      old.named != named ||
      old.first != first ||
      !listEquals(old.markers, markers) ||
      !listEquals(old.guides, guides) ||
      old.slotLabel != slotLabel ||
      old.colors != colors;
}

/// A sample of a line of the engine, as drawn on the chart: that of [pivot], or of the
/// resistance when null (v1, the [envelope], solid).
class EngineLineSample extends StatelessWidget {
  const EngineLineSample({super.key, required this.pivot, this.envelope = false});

  final SetupPivot? pivot;
  final bool envelope;

  @override
  Widget build(BuildContext context) => CustomPaint(
    size: const Size(26, 10),
    painter: _SamplePainter(switch (pivot) {
      final p? => _dashOf(p),
      null => envelope ? _solid : _longDash,
    }, context.noam.accent),
  );
}

class _SamplePainter extends CustomPainter {
  _SamplePainter(this.dash, this.color);

  final (double, double) dash;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = color
      ..strokeWidth = 2;
    final step = dash.$2 == 0 ? size.width : dash.$1 + dash.$2;
    for (var d = 0.0; d < size.width; d += step) {
      canvas.drawLine(
        Offset(d, size.height / 2),
        Offset(dash.$2 == 0 ? size.width : math.min(d + dash.$1, size.width), size.height / 2),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(_SamplePainter old) => old.dash != dash || old.color != color;
}
