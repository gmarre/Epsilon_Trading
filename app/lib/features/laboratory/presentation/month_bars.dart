import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';

typedef BarPart = ({double value, Color color});

/// One bar per month, stacked or signed; the whole column of a month can be tapped. Plots of
/// the same width put a month at the same place.
class MonthBars extends StatefulWidget {
  const MonthBars({
    super.key,
    required this.months,
    required this.bars,
    required this.format,
    required this.describe,
    required this.selected,
    required this.onSelected,
    required this.title,
    this.legend = const [],
    this.height = 120,
    this.ticks = 3,
    this.years = false,
  });

  final List<DateTime> months;

  /// Parts of each bar, from the axis outwards; all of the same sign.
  final List<List<BarPart>> bars;
  final String Function(double) format;

  /// Line read when the pointer is on a month.
  final String Function(int index) describe;
  final int? selected;
  final ValueChanged<int> onSelected;

  /// Heads the plot, before its legend and the line read.
  final String title;
  final List<Widget> legend;
  final double height;
  final int ticks;

  /// Writes the years under the bars.
  final bool years;

  @override
  State<MonthBars> createState() => _MonthBarsState();
}

class _MonthBarsState extends State<MonthBars> {
  static const _axis = 48.0;

  int? _pointed;

  int? _at(Offset p, double width) {
    final i = (p.dx / ((width - _axis) / widget.months.length)).floor();
    return i < 0 || i >= widget.months.length ? null : i;
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final read = _pointed ?? widget.selected;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 4,
      children: [
        Wrap(
          spacing: 14,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(widget.title, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            ...widget.legend,
            if (read != null)
              Text(
                '${Fr.month(widget.months[read])} : ${widget.describe(read)}',
                style: context.mono.copyWith(fontSize: 12),
              ),
          ],
        ),
        LayoutBuilder(
          builder: (context, constraints) {
            final width = constraints.maxWidth;
            return MouseRegion(
              cursor: SystemMouseCursors.click,
              onHover: (e) => setState(() => _pointed = _at(e.localPosition, width)),
              onExit: (_) => setState(() => _pointed = null),
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTapUp: (e) {
                  if (_at(e.localPosition, width) case final i?) widget.onSelected(i);
                },
                child: Semantics(
                  label: '${widget.title}, par mois',
                  child: CustomPaint(
                    size: Size(width, widget.height + (widget.years ? 18 : 0)),
                    painter: _MonthPainter(
                      months: widget.months,
                      bars: widget.bars,
                      format: widget.format,
                      selected: widget.selected,
                      pointed: _pointed,
                      height: widget.height,
                      ticks: widget.ticks,
                      years: widget.years,
                      axis: _axis,
                      colors: c,
                      mono: context.mono,
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      ],
    );
  }
}

class _MonthPainter extends CustomPainter {
  _MonthPainter({
    required this.months,
    required this.bars,
    required this.format,
    required this.selected,
    required this.pointed,
    required this.height,
    required this.ticks,
    required this.years,
    required this.axis,
    required this.colors,
    required this.mono,
  });

  final List<DateTime> months;
  final List<List<BarPart>> bars;
  final String Function(double) format;
  final int? selected;
  final int? pointed;
  final double height;
  final int ticks;
  final bool years;
  final double axis;
  final NoamColors colors;
  final TextStyle mono;

  @override
  void paint(Canvas canvas, Size size) {
    var low = 0.0, high = 0.0;
    for (final parts in bars) {
      final total = parts.fold(0.0, (s, p) => s + p.value);
      low = math.min(low, total);
      high = math.max(high, total);
    }
    if (high == low) high = low + 1;
    final step = niceStep((high - low) / ticks);
    final bottom = (low / step).floor() * step, top = (high / step).ceil() * step;
    final width = size.width - axis, slot = width / months.length;
    double y(double v) => (top - v) / (top - bottom) * (height - 8) + 4;

    void text(String s, Offset at) {
      final painter = TextPainter(
        text: TextSpan(
          text: s,
          style: mono.copyWith(fontSize: 11, color: colors.muted),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      painter.paint(canvas, at + Offset(0, -painter.height / 2));
      painter.dispose();
    }

    for (final (i, color) in [
      (pointed, colors.chip),
      (selected, colors.accent.withValues(alpha: 0.14)),
    ]) {
      if (i != null) {
        canvas.drawRect(Rect.fromLTWH(i * slot, 0, slot, height), Paint()..color = color);
      }
    }
    final grid = Paint()..color = colors.line.withValues(alpha: 0.5);
    for (var k = 0; bottom + k * step <= top + step / 2; k++) {
      final v = bottom + k * step;
      canvas.drawLine(Offset(0, y(v)), Offset(width, y(v)), grid);
      text(format(v), Offset(width + 8, y(v)));
    }
    for (final (i, m) in months.indexed) {
      if (m.month == DateTime.january && i > 0) {
        canvas.drawLine(Offset(i * slot, 0), Offset(i * slot, size.height), grid);
      }
      if (years && (m.month == DateTime.january || i == 0)) {
        text('${m.year}', Offset(i * slot + 4, height + 10));
      }
      var from = 0.0;
      for (final p in bars[i]) {
        if (p.value == 0) continue;
        final to = from + p.value;
        canvas.drawRect(
          Rect.fromLTRB(
            (i + 0.14) * slot,
            y(math.max(from, to)),
            (i + 0.86) * slot,
            y(math.min(from, to)),
          ),
          Paint()..color = p.color,
        );
        from = to;
      }
    }
    canvas.drawLine(Offset(0, y(0)), Offset(width, y(0)), Paint()..color = colors.muted);
  }

  @override
  bool shouldRepaint(_MonthPainter old) =>
      old.bars != bars ||
      old.selected != selected ||
      old.pointed != pointed ||
      old.colors != colors;
}
