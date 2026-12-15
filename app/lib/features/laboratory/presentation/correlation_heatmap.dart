import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';

/// Rank correlations between the measures. Rows are named; columns carry the number of their
/// row. The cell pointed at is read above the map; a tap picks the measure of its row.
class CorrelationHeatmap extends StatefulWidget {
  const CorrelationHeatmap({
    super.key,
    required this.correlations,
    required this.titles,
    required this.selected,
    required this.onSelected,
  });

  final MeasureCorrelations correlations;

  /// Title of each key.
  final Map<String, String> titles;
  final String selected;
  final ValueChanged<String> onSelected;

  @override
  State<CorrelationHeatmap> createState() => _CorrelationHeatmapState();
}

class _CorrelationHeatmapState extends State<CorrelationHeatmap> {
  static const _header = 18.0;

  (int, int)? _pointed;

  List<String> get _keys => widget.correlations.keys;

  String _title(int i) => widget.titles[_keys[i]] ?? _keys[i];

  (int, int)? _cell(Offset p, double labels, double size) {
    final column = ((p.dx - labels) / size).floor(), row = ((p.dy - _header) / size).floor();
    final n = _keys.length;
    return row < 0 || row >= n || column < 0 || column >= n ? null : (row, column);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final n = _keys.length;
    final pointed = _pointed;
    final value = pointed == null ? null : widget.correlations.matrix[pointed.$1][pointed.$2];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 8,
      children: [
        Text(
          pointed == null
              ? 'Passer sur une case pour la lire ; la toucher pour choisir la mesure de sa ligne.'
              : '${_title(pointed.$1)} × ${_title(pointed.$2)} : '
                    '${value == null ? '—' : Fr.number(value, decimals: 2, signed: true)}',
          style: TextStyle(fontSize: 12, color: pointed == null ? c.muted : c.text),
        ),
        LayoutBuilder(
          builder: (context, constraints) {
            final labels = math.min(200.0, constraints.maxWidth * 0.45);
            // Legible cells first: the map scrolls sideways on a narrow screen.
            final size = ((constraints.maxWidth - labels) / n).clamp(17.0, 26.0);
            final map = MouseRegion(
              onHover: (e) => setState(() => _pointed = _cell(e.localPosition, labels, size)),
              onExit: (_) => setState(() => _pointed = null),
              child: GestureDetector(
                onTapUp: (e) {
                  final cell = _cell(e.localPosition, labels, size);
                  if (cell == null) return;
                  setState(() => _pointed = cell);
                  widget.onSelected(_keys[cell.$1]);
                },
                child: Semantics(
                  label:
                      'Corrélations entre les $n mesures. Les plus liées à la mesure choisie sont '
                      'listées à côté.',
                  child: CustomPaint(
                    size: Size(labels + n * size, _header + n * size),
                    painter: _HeatmapPainter(
                      matrix: widget.correlations.matrix,
                      titles: [for (var i = 0; i < n; i++) _title(i)],
                      selected: _keys.indexOf(widget.selected),
                      pointed: pointed,
                      labels: labels,
                      cell: size,
                      colors: c,
                    ),
                  ),
                ),
              ),
            );
            return SingleChildScrollView(scrollDirection: Axis.horizontal, child: map);
          },
        ),
        _Scale(colors: c),
      ],
    );
  }
}

/// Accent for a positive link, loss colour for a negative one, the panel at zero.
Color correlationColor(NoamColors c, double? v) =>
    v == null ? c.chip : Color.lerp(c.panel, v >= 0 ? c.accent : c.loss, v.abs().clamp(0.0, 1.0))!;

class _HeatmapPainter extends CustomPainter {
  _HeatmapPainter({
    required this.matrix,
    required this.titles,
    required this.selected,
    required this.pointed,
    required this.labels,
    required this.cell,
    required this.colors,
  });

  final List<List<double?>> matrix;
  final List<String> titles;
  final int selected;
  final (int, int)? pointed;
  final double labels;
  final double cell;
  final NoamColors colors;

  @override
  void paint(Canvas canvas, Size size) {
    const top = _CorrelationHeatmapState._header;
    void text(String s, Offset at, double width, {bool strong = false, bool centre = false}) {
      final painter = TextPainter(
        text: TextSpan(
          text: s,
          style: TextStyle(
            fontFamily: NoamTokens.fontFamily,
            fontSize: centre ? 9 : 11,
            fontWeight: strong ? FontWeight.w600 : FontWeight.w400,
            color: strong ? colors.text : colors.muted,
          ),
        ),
        maxLines: 1,
        ellipsis: '…',
        textDirection: TextDirection.ltr,
      )..layout(maxWidth: width);
      painter.paint(
        canvas,
        at + Offset(centre ? (width - painter.width) / 2 : 0, -painter.height / 2),
      );
      painter.dispose();
    }

    bool strong(int i) => i == selected || i == pointed?.$1 || i == pointed?.$2;
    for (final (i, row) in matrix.indexed) {
      final y = top + i * cell;
      text('${i + 1}. ${titles[i]}', Offset(0, y + cell / 2), labels - 8, strong: strong(i));
      text('${i + 1}', Offset(labels + i * cell, top / 2), cell, strong: strong(i), centre: true);
      for (final (j, v) in row.indexed) {
        canvas.drawRect(
          Rect.fromLTWH(labels + j * cell + 0.5, y + 0.5, cell - 1, cell - 1),
          Paint()..color = correlationColor(colors, v),
        );
      }
    }
    final outline = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5
      ..color = colors.text;
    if (selected >= 0) {
      canvas.drawRect(
        Rect.fromLTWH(labels, top + selected * cell, matrix.length * cell, cell),
        outline,
      );
    }
    if (pointed case (final i, final j)) {
      canvas.drawRect(Rect.fromLTWH(labels + j * cell, top + i * cell, cell, cell), outline);
    }
  }

  @override
  bool shouldRepaint(_HeatmapPainter old) =>
      old.matrix != matrix ||
      old.selected != selected ||
      old.pointed != pointed ||
      old.cell != cell ||
      old.labels != labels ||
      old.colors != colors;
}

class _Scale extends StatelessWidget {
  const _Scale({required this.colors});

  final NoamColors colors;

  @override
  Widget build(BuildContext context) {
    final style = TextStyle(fontSize: 12, color: colors.muted);
    return Row(
      spacing: 8,
      children: [
        Text('${Fr.minus}1', style: style),
        Container(
          width: 140,
          height: 10,
          decoration: BoxDecoration(
            border: Border.all(color: colors.line),
            gradient: LinearGradient(
              colors: [
                for (final v in const [-1.0, 0.0, 1.0]) correlationColor(colors, v),
              ],
            ),
          ),
        ),
        Text('+1', style: style),
      ],
    );
  }
}
