import 'package:flutter/gestures.dart';
import 'package:flutter/rendering.dart' show RenderStack;
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/resistance.dart';
import 'setup_chart.dart';

/// The large chart of a setup, on which the owner draws the resistance: two clicks while
/// [drawing], then each end can be dragged. A click takes the bar under it and, with [magnet],
/// the top of its body.
class ResistanceChart extends StatefulWidget {
  const ResistanceChart({
    super.key,
    required this.bars,
    required this.drawn,
    required this.drawing,
    required this.magnet,
    required this.onDrawn,
    this.levels = const {},
    this.lines = const [],
    this.height = 420,
    this.zoomed = false,
    this.markers = const [],
    this.slotLabel = 'D',
  });

  final List<ChartMarker> markers;
  final String slotLabel;

  /// The last [zoomSessions] sessions only.
  final bool zoomed;
  static const zoomSessions = 30;

  final List<SetupBar> bars;
  final (LinePoint, LinePoint)? drawn;
  final bool drawing;
  final bool magnet;

  /// Both ends, the earlier one first; null leaves the chart read only.
  final void Function(LinePoint from, LinePoint to)? onDrawn;
  final Set<SetupPivot> levels;
  final List<PivotLine> lines;
  final double height;

  @override
  State<ResistanceChart> createState() => _ResistanceChartState();
}

class _ResistanceChartState extends State<ResistanceChart> {
  /// The first click, then what the pointer is over.
  LinePoint? _first, _pointed;

  /// The line while one of its ends is dragged.
  (LinePoint, LinePoint)? _moved;

  @override
  void didUpdateWidget(ResistanceChart old) {
    super.didUpdateWidget(old);
    if (widget.drawing != old.drawing) _first = _pointed = null;
  }

  LinePoint _take(SetupScale s, Offset at) {
    final bar = widget.bars[s.barAt(at.dx)];
    final price = (s.priceAt(at.dy) * 100).roundToDouble() / 100;
    return (session: bar.bar.time, price: widget.magnet ? bodyTop(bar) : price);
  }

  void _click(SetupScale s, Offset at) {
    final point = _take(s, at), first = _first;
    if (first == null) {
      setState(() => _first = _pointed = point);
    } else if (first.session != point.session) {
      setState(() => _first = _pointed = null);
      _give(first, point);
    }
  }

  void _give(LinePoint a, LinePoint b) =>
      a.session.isBefore(b.session) ? widget.onDrawn!(a, b) : widget.onDrawn!(b, a);

  void _drag(SetupScale s, int end, Offset at) {
    final (a, b) = _moved ?? widget.drawn!;
    final point = _take(s, at);
    // Two ends on one session make no line: the end waits beside the other.
    if (point.session == (end == 0 ? b : a).session) return;
    setState(() => _moved = end == 0 ? (point, b) : (a, point));
  }

  void _drop() {
    final moved = _moved;
    if (moved == null) return;
    setState(() => _moved = null);
    if (moved != widget.drawn) _give(moved.$1, moved.$2);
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
        final preview = start != null && pointed != null && pointed.session != start.session
            ? (start, pointed)
            : null;
        final line = widget.drawing ? preview : (_moved ?? widget.drawn);
        Widget chart = SetupChartView(
          bars: widget.bars,
          levels: widget.levels,
          lines: widget.lines,
          drawn: line,
          pointed: widget.drawing ? (preview == null ? pointed : start) : null,
          named: named,
          height: widget.height,
          first: first,
          markers: widget.markers,
          slotLabel: widget.slotLabel,
        );
        if (editable && widget.drawing) {
          chart = MouseRegion(
            cursor: SystemMouseCursors.precise,
            onHover: (e) => setState(() => _pointed = _take(s, e.localPosition)),
            onExit: (_) => setState(() => _pointed = _first),
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTapUp: (d) => _click(s, d.localPosition),
              child: chart,
            ),
          );
        }
        final ends = line == null || widget.drawing ? const <LinePoint>[] : [line.$1, line.$2];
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
                  if (editable)
                    for (final (i, end) in ends.indexed)
                      // an end out of the zoom stays where it is, out of reach
                      if (s.at(end) case final at? when at.dx >= 0)
                        _Handle(
                          // The same handle while it moves.
                          key: ValueKey(i),
                          at: Offset(at.dx, at.dy.clamp(0, s.bottom)),
                          label: i == 0 ? 'Début de la résistance' : 'Fin de la résistance',
                          onMove: (p) => _drag(s, i, p),
                          onEnd: _drop,
                        ),
                ],
              ),
            ),
            Text(_words(line, pointed), style: context.mono.copyWith(fontSize: 12, color: c.muted)),
          ],
        );
      },
    );
  }

  String _words((LinePoint, LinePoint)? line, LinePoint? pointed) {
    String point(LinePoint p) => '${Fr.date(p.session)} à ${Fr.number(p.price, decimals: 2)}';
    if (line case (final a, final b)?) {
      final price = lineAtD(widget.bars, a, b);
      return [
        '${point(a)} → ${point(b)}',
        if (price != null) 'à ${widget.slotLabel} : ${Fr.number(price, decimals: 2)}',
      ].join(' · ');
    }
    if (!widget.drawing) return 'Aucune résistance tracée.';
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
    required this.onMove,
    required this.onEnd,
  });

  static const _size = 36.0;

  final Offset at;
  final String label;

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
                  border: Border.all(color: drawnLineColor(context), width: 2.5),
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
