import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/rendering.dart' show RenderStack;
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/resistance.dart';
import 'setup_chart.dart';

/// The large chart of a setup, on which the owner draws the resistance and up to two supports: two
/// clicks while [drawing] one of them, then each end can be dragged. A click takes the session
/// under it and, with [magnet], the top of the body of its candle (its bottom for a support);
/// without, the exact price under the pointer, free of any
/// candle. Each end keeps what the magnet did.
class ResistanceChart extends StatefulWidget {
  const ResistanceChart({
    super.key,
    required this.bars,
    required this.drawn,
    this.supports = const {},
    required this.drawing,
    required this.magnet,
    required this.onDrawn,
    this.levels = const {},
    this.lines = const [],
    this.height = 420,
    this.zoomed = false,
    this.markers = const [],
    this.slotLabel = 'D',
    this.guides = const [],
    this.howToDraw,
  });

  /// Said when the chart is clicked out of the drawing mode: a click there does nothing else.
  final String? howToDraw;

  final List<ChartMarker> markers;
  final List<ChartGuide> guides;
  final String slotLabel;

  /// The last [zoomSessions] sessions only.
  final bool zoomed;
  static const zoomSessions = 30;

  final List<SetupBar> bars;
  final (DrawnEnd, DrawnEnd)? drawn;
  final Map<DrawnSlot, (DrawnEnd, DrawnEnd)> supports;

  /// The line being drawn, if any.
  final DrawnSlot? drawing;
  final bool magnet;

  /// Both ends, the earlier one first; null leaves the chart read only.
  final void Function(DrawnSlot slot, DrawnEnd from, DrawnEnd to)? onDrawn;
  final Set<SetupPivot> levels;
  final List<PivotLine> lines;
  final double height;

  @override
  State<ResistanceChart> createState() => _ResistanceChartState();
}

class _ResistanceChartState extends State<ResistanceChart> {
  /// The first click, then what the pointer is over.
  DrawnEnd? _first, _pointed;

  /// The line while one of its ends is dragged.
  (DrawnSlot, (DrawnEnd, DrawnEnd))? _moved;

  /// The lines in sight, the one being dragged where it is.
  Map<DrawnSlot, (DrawnEnd, DrawnEnd)> get _lines => {
    DrawnSlot.resistance: ?widget.drawn,
    ...widget.supports,
    if (_moved case (final slot, final line)?) slot: line,
  };

  /// Clicked out of the drawing mode: [ResistanceChart.howToDraw] is shown.
  bool _nudged = false;

  @override
  void didUpdateWidget(ResistanceChart old) {
    super.didUpdateWidget(old);
    if (widget.drawing != old.drawing) {
      _first = _pointed = null;
      _nudged = false;
    }
  }

  DrawnEnd _take(SetupScale s, DrawnSlot slot, Offset at) {
    final bar = widget.bars[s.barAt(at.dx)];
    if (widget.magnet) {
      final price = slot.isSupport ? bodyBottom(bar) : bodyTop(bar);
      return (point: (session: bar.bar.time, price: price), snapped: true);
    }
    // Above the volume, and never at zero or below: the price of the pointer, to the cent.
    final price = (s.priceAt(at.dy.clamp(0, s.bottom)) * 100).roundToDouble() / 100;
    return (point: (session: bar.bar.time, price: math.max(price, 0.01)), snapped: false);
  }

  void _click(SetupScale s, DrawnSlot slot, Offset at) {
    final point = _take(s, slot, at), first = _first;
    if (first == null) {
      setState(() => _first = _pointed = point);
    } else if (first.point.session != point.point.session) {
      setState(() => _first = _pointed = null);
      _give(slot, first, point);
    }
  }

  void _give(DrawnSlot slot, DrawnEnd a, DrawnEnd b) => a.point.session.isBefore(b.point.session)
      ? widget.onDrawn!(slot, a, b)
      : widget.onDrawn!(slot, b, a);

  void _drag(SetupScale s, DrawnSlot slot, int end, Offset at) {
    final (a, b) = _lines[slot]!;
    final point = _take(s, slot, at);
    // Two ends on one session make no line: the end waits beside the other.
    if (point.point.session == (end == 0 ? b : a).point.session) return;
    setState(() => _moved = (slot, end == 0 ? (point, b) : (a, point)));
  }

  void _drop() {
    final moved = _moved;
    if (moved == null) return;
    setState(() => _moved = null);
    final (slot, line) = moved;
    if (line != _lines[slot]) _give(slot, line.$1, line.$2);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final editable = widget.onDrawn != null && widget.bars.length > 1;
    return LayoutBuilder(
      builder: (context, constraints) {
        final named = constraints.maxWidth >= 560;
        final first = widget.zoomed
            ? (widget.bars.length - ResistanceChart.zoomSessions).clamp(0, widget.bars.length - 1)
            : 0;
        final s = SetupScale(
          widget.bars,
          Size(constraints.maxWidth, widget.height),
          named: named,
          first: first,
        );
        final start = _first, pointed = _pointed;
        final preview =
            start != null && pointed != null && pointed.point.session != start.point.session
            ? (start, pointed)
            : null;
        final drawing = widget.drawing;
        final lines = {..._lines}..remove(drawing);
        if (drawing != null && preview != null) lines[drawing] = preview;
        final points = {
          for (final MapEntry(:key, :value) in lines.entries) key: (value.$1.point, value.$2.point),
        };
        Widget chart = SetupChartView(
          bars: widget.bars,
          levels: widget.levels,
          lines: widget.lines,
          drawn: points.remove(DrawnSlot.resistance),
          supports: points,
          pointed: drawing != null ? (preview == null ? pointed : start)?.point : null,
          named: named,
          height: widget.height,
          first: first,
          markers: widget.markers,
          slotLabel: widget.slotLabel,
          guides: widget.guides,
        );
        if (editable && drawing != null) {
          chart = MouseRegion(
            cursor: SystemMouseCursors.precise,
            onHover: (e) => setState(() => _pointed = _take(s, drawing, e.localPosition)),
            onExit: (_) => setState(() => _pointed = _first),
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTapUp: (d) => _click(s, drawing, d.localPosition),
              child: chart,
            ),
          );
        } else if (widget.howToDraw != null) {
          // Under the handles: they still take their drags.
          chart = GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTapUp: (_) => setState(() => _nudged = true),
            child: chart,
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 6,
          children: [
            SizedBox(
              height: widget.height,
              child: Stack(
                clipBehavior: Clip.none,
                children: [
                  Positioned.fill(child: chart),
                  if (editable && drawing == null)
                    for (final MapEntry(key: slot, value: line) in lines.entries)
                      for (final (i, end) in [line.$1, line.$2].indexed)
                        // an end out of the zoom stays where it is, out of reach
                        if (s.at(end.point) case final at? when at.dx >= 0)
                          _Handle(
                            // The same handle while it moves.
                            key: ValueKey((slot, i)),
                            at: Offset(at.dx, at.dy.clamp(0, s.bottom)),
                            label:
                                '${i == 0 ? 'Début' : 'Fin'} '
                                '${slot.isSupport ? 'du' : 'de la'} ${slot.label}',
                            color: slot.isSupport
                                ? supportLineColor(context)
                                : drawnLineColor(context),
                            onMove: (p) => _drag(s, slot, i, p),
                            onEnd: _drop,
                          ),
                ],
              ),
            ),
            for (final words in [
              if (drawing != null)
                _words(preview, pointed)
              else ...[
                _words(lines[DrawnSlot.resistance], null),
                for (final slot in DrawnSlot.supports)
                  if (lines[slot] case final line?)
                    '${slot == DrawnSlot.support ? 'Support' : 'Support large'} : '
                        '${_words(line, null)}',
              ],
            ])
              Text(words, style: context.mono.copyWith(fontSize: 12, color: c.muted)),
            if (_nudged && drawing == null && widget.howToDraw != null)
              Text(
                widget.howToDraw!,
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: c.accent),
              ),
          ],
        );
      },
    );
  }

  String _words((DrawnEnd, DrawnEnd)? line, DrawnEnd? pointed) {
    String point(DrawnEnd e) => [
      '${Fr.date(e.point.session)} à ${Fr.number(e.point.price, decimals: 2)}',
      ?switch (e.snapped) {
        true => '(aimanté)',
        false => '(libre)',
        null => null,
      },
    ].join(' ');
    if (line case (final a, final b)?) {
      final price = lineAtD(widget.bars, a.point, b.point);
      return [
        '${point(a)} → ${point(b)}',
        if (price != null) 'à ${widget.slotLabel} : ${Fr.number(price, decimals: 2)}',
      ].join(' · ');
    }
    if (widget.drawing == null) return 'Aucune résistance tracée.';
    if (_first case final p?) return '${point(p)} → cliquez le second point';
    return pointed == null ? 'Cliquez le premier point.' : point(pointed);
  }
}

/// An end of the line, larger to take than to see.
class _Handle extends StatelessWidget {
  const _Handle({
    super.key,
    required this.at,
    required this.label,
    required this.color,
    required this.onMove,
    required this.onEnd,
  });

  static const _size = 36.0;

  final Offset at;
  final String label;
  final Color color;

  /// Position on the chart.
  final ValueChanged<Offset> onMove;
  final VoidCallback onEnd;

  @override
  Widget build(BuildContext context) {
    return Positioned(
      left: at.dx - _size / 2,
      top: at.dy - _size / 2,
      width: _size,
      height: _size,
      child: Semantics(
        label: label,
        child: MouseRegion(
          cursor: SystemMouseCursors.move,
          child: RawGestureDetector(
            behavior: HitTestBehavior.opaque,
            gestures: {
              _HandleDrag: GestureRecognizerFactoryWithHandlers<_HandleDrag>(
                _HandleDrag.new,
                (r) => r
                  ..onUpdate = ((d) {
                    final chart = context.findAncestorRenderObjectOfType<RenderStack>();
                    if (chart != null) onMove(chart.globalToLocal(d.globalPosition));
                  })
                  ..onEnd = ((_) => onEnd())
                  ..onCancel = onEnd,
              ),
            },
            child: Center(
              child: Container(
                width: 13,
                height: 13,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: context.noam.panel,
                  border: Border.all(color: color, width: 2.5),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// A drag that starts at once: under a finger, the page would scroll otherwise.
class _HandleDrag extends PanGestureRecognizer {
  @override
  void addAllowedPointer(PointerDownEvent event) {
    super.addAllowedPointer(event);
    resolve(GestureDisposition.accepted);
  }
}
