import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';

/// Warning banner of the design system (§5): `loss` border, normal text, never a
/// blocking dialog. [info] draws it with the `line` border for a neutral message.
class NoticeBanner extends StatelessWidget {
  const NoticeBanner({super.key, required this.child, this.info = false, this.icon});

  final Widget child;
  final bool info;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final color = info ? c.line : c.loss;
    return Semantics(
      container: true,
      liveRegion: !info,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          color: c.panel,
          border: Border.all(color: color),
          borderRadius: NoamTokens.borderRadius,
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 10,
          children: [
            Icon(
              icon ?? (info ? Icons.info_outline : Icons.warning_amber_rounded),
              size: 18,
              color: info ? c.muted : c.loss,
            ),
            Expanded(
              child: DefaultTextStyle.merge(style: const TextStyle(fontSize: 13), child: child),
            ),
          ],
        ),
      ),
    );
  }
}
