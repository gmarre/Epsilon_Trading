import 'package:material_ui/material_ui.dart';

import '../layout/breakpoints.dart';
import '../theme/noam_colors.dart';

/// A bordered panel with an optional title row (the maquettes' cards).
class Panel extends StatelessWidget {
  const Panel({super.key, this.title, this.trailing, required this.child, this.gap = 10});

  final String? title;
  final Widget? trailing;
  final Widget child;
  final double gap;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Container(
      decoration: BoxDecoration(
        color: c.panel,
        border: Border.all(color: c.line),
        borderRadius: NoamTokens.borderRadius,
      ),
      padding: const EdgeInsets.fromLTRB(18, 16, 18, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (title != null || trailing != null) ...[
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 8,
              runSpacing: 8,
              children: [
                if (title != null)
                  Semantics(
                    header: true,
                    child: Text(title!, style: Theme.of(context).textTheme.titleMedium),
                  ),
                ?trailing,
              ],
            ),
            SizedBox(height: gap),
          ],
          child,
        ],
      ),
    );
  }
}

/// Places [children] side by side with the given flex factors when there is room
/// for all their minimum widths, stacked otherwise; always stacked on a screen
/// narrower than [Breakpoints.wide] (design system §4).
class ResponsiveRow extends StatelessWidget {
  const ResponsiveRow({
    super.key,
    required this.children,
    required this.flex,
    required this.minWidths,
    this.gap = 16,
  });

  final List<Widget> children;
  final List<int> flex;
  final List<double> minWidths;
  final double gap;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final needed = minWidths.fold(0.0, (a, b) => a + b) + gap * (children.length - 1);
        if (constraints.maxWidth < needed || MediaQuery.sizeOf(context).width < Breakpoints.wide) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: gap,
            children: children,
          );
        }
        // Top-aligned: stretching would need intrinsic heights, which charts and
        // LayoutBuilder-based children cannot give.
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: gap,
          children: [
            for (var i = 0; i < children.length; i++) Expanded(flex: flex[i], child: children[i]),
          ],
        );
      },
    );
  }
}
