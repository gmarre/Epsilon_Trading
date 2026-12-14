import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';

/// A column of [DataGrid]: header label, flex share of the width, numeric alignment.
class GridColumn {
  const GridColumn(this.label, {this.flex = 1, this.numeric = false});

  final String label;
  final int flex;

  /// Right-aligned, in JetBrains Mono with tabular digits.
  final bool numeric;
}

class GridRow {
  const GridRow({required this.cells, this.onTap, this.selected = false, this.semanticLabel});

  final List<Widget> cells;
  final VoidCallback? onTap;
  final bool selected;

  /// Read by screen readers for a tappable row.
  final String? semanticLabel;
}

/// A table of the design system (§5): horizontal separators in `line` only, header 12
/// `muted` weight 500, figures right-aligned in mono, no border under the last row,
/// no alternating background. Tappable rows are at least 44 px high; the table
/// scrolls horizontally inside its panel below [minWidth].
class DataGrid extends StatelessWidget {
  const DataGrid({super.key, required this.columns, required this.rows, this.minWidth = 0});

  final List<GridColumn> columns;
  final List<GridRow> rows;
  final double minWidth;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final table = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _header(context),
            for (var i = 0; i < rows.length; i++)
              _row(context, rows[i], last: i == rows.length - 1),
          ],
        );
        if (constraints.maxWidth >= minWidth) return table;
        return Scrollbar(
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: SizedBox(width: minWidth, child: table),
          ),
        );
      },
    );
  }

  Widget _header(BuildContext context) {
    final c = context.noam;
    return Container(
      decoration: BoxDecoration(
        border: Border(bottom: BorderSide(color: c.line)),
      ),
      child: Row(
        children: [
          for (final col in columns)
            Expanded(
              flex: col.flex,
              child: _cell(
                col,
                Text(
                  col.label,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: c.muted),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _row(BuildContext context, GridRow row, {required bool last}) {
    final c = context.noam;
    Widget content = Container(
      decoration: BoxDecoration(
        color: row.selected ? c.chip : null,
        border: last ? null : Border(bottom: BorderSide(color: c.line)),
      ),
      constraints: BoxConstraints(minHeight: row.onTap == null ? 0 : NoamTokens.tapTarget),
      child: Row(
        children: [
          for (var i = 0; i < columns.length; i++)
            Expanded(
              flex: columns[i].flex,
              child: _cell(
                columns[i],
                DefaultTextStyle.merge(
                  style: columns[i].numeric
                      ? context.mono.copyWith(fontSize: 13)
                      : const TextStyle(fontSize: 13),
                  overflow: TextOverflow.ellipsis,
                  child: row.cells[i],
                ),
              ),
            ),
        ],
      ),
    );
    if (row.onTap != null) {
      content = Semantics(
        button: true,
        label: row.semanticLabel,
        child: InkWell(onTap: row.onTap, hoverColor: c.chip, child: content),
      );
    }
    return content;
  }

  Widget _cell(GridColumn col, Widget child) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
    child: Align(
      alignment: col.numeric ? Alignment.centerRight : Alignment.centerLeft,
      child: child,
    ),
  );
}
