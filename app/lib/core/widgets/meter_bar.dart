import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';

/// A horizontal bar on a `chip` track, filled to [fraction] (0 to 1).
class MeterBar extends StatelessWidget {
  const MeterBar({super.key, required this.fraction, required this.color, this.height = 8});

  final double fraction;
  final Color color;
  final double height;

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(4);
    return Container(
      height: height,
      decoration: BoxDecoration(color: context.noam.chip, borderRadius: radius),
      alignment: Alignment.centerLeft,
      child: FractionallySizedBox(
        widthFactor: fraction.clamp(0.0, 1.0),
        child: Container(
          decoration: BoxDecoration(color: color, borderRadius: radius),
        ),
      ),
    );
  }
}
