import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';

/// KPI card of the design system (§5): label 12 `muted`, value in mono 20, a
/// sub-line 12 `muted`.
class KpiTile extends StatelessWidget {
  const KpiTile({super.key, required this.label, required this.value, this.sub, this.color});

  final String label;
  final String value;
  final String? sub;

  /// Colour of the value (gain, loss); a signed value must carry its sign.
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: BoxDecoration(
        color: c.panel,
        border: Border.all(color: c.line),
        borderRadius: NoamTokens.borderRadius,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 6,
        children: [
          Text(label, style: TextStyle(fontSize: 12, color: c.muted)),
          Text(
            value,
            style: context.mono.copyWith(
              fontSize: 20,
              fontWeight: FontWeight.w600,
              color: color ?? c.text,
            ),
          ),
          if (sub != null) Text(sub!, style: TextStyle(fontSize: 12, color: c.muted)),
        ],
      ),
    );
  }
}

/// KPI cards in as many equal columns as fit (minimum width [minWidth]).
class KpiWrap extends StatelessWidget {
  const KpiWrap({super.key, required this.children, this.minWidth = 200, this.label});

  final List<Widget> children;
  final double minWidth;

  /// Read by screen readers for the group.
  final String? label;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      label: label,
      child: LayoutBuilder(
        builder: (context, constraints) {
          const gap = 12.0;
          final cols = math.max(1, ((constraints.maxWidth + gap) / (minWidth + gap)).floor());
          final width = (constraints.maxWidth - gap * (cols - 1)) / cols;
          return Wrap(
            spacing: gap,
            runSpacing: gap,
            children: [for (final child in children) SizedBox(width: width, child: child)],
          );
        },
      ),
    );
  }
}
