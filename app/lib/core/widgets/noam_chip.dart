import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';

/// A small pill: filled (neutral information) or outlined in a colour (a state).
class NoamChip extends StatelessWidget {
  const NoamChip(this.label, {super.key, this.color, this.icon});

  final String label;

  /// Outline and text colour; null for the neutral filled chip.
  final Color? color;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final fg = color ?? c.text;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color == null ? c.chip : null,
        border: color == null ? null : Border.all(color: color!),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 4,
        children: [
          if (icon != null) Icon(icon, size: 14, color: fg),
          Flexible(
            child: Text(
              label,
              style: TextStyle(fontSize: 12, color: fg),
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }
}
