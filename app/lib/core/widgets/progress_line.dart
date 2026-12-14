import 'package:material_ui/material_ui.dart';

import '../format/fr_format.dart';
import '../theme/noam_colors.dart';

/// Progress bar of the design system (§5): 8 px high, `chip` track, `accent` fill,
/// percentage and remaining time beside it.
class ProgressLine extends StatelessWidget {
  const ProgressLine({super.key, required this.value, this.remaining, this.width});

  /// Between 0 and 1.
  final double value;
  final Duration? remaining;

  /// Width of the bar; null fills the available width.
  final double? width;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final v = value.clamp(0.0, 1.0);
    final text = [
      Fr.percent(v, decimals: 0),
      if (remaining != null) 'reste ${Fr.duration(remaining!)}',
    ].join(' · ');
    final bar = Semantics(
      label: 'Progression',
      value: text,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(4),
        child: SizedBox(
          height: 8,
          child: LinearProgressIndicator(
            value: v,
            minHeight: 8,
            color: c.accent,
            backgroundColor: c.chip,
          ),
        ),
      ),
    );
    return Row(
      mainAxisSize: width == null ? MainAxisSize.max : MainAxisSize.min,
      spacing: 10,
      children: [
        // The bar gives way first in a narrow cell.
        if (width == null)
          Expanded(child: bar)
        else
          Flexible(
            child: SizedBox(width: width, child: bar),
          ),
        ExcludeSemantics(
          child: Text(text, style: context.mono.copyWith(fontSize: 12, color: c.muted)),
        ),
      ],
    );
  }
}
