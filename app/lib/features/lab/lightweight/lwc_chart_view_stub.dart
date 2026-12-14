import 'package:material_ui/material_ui.dart';

import '../../../core/theme/noam_colors.dart';
import 'lwc_spec.dart';

/// Placeholder outside the web: the library is JavaScript.
class LwcChartView extends StatelessWidget {
  const LwcChartView({super.key, required this.spec, required this.height, this.onRendered});

  final LwcChartSpec spec;
  final double height;
  final ValueChanged<Duration>? onRendered;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: height,
      child: Center(
        child: Text(
          'Lightweight Charts n\'existe que sur le web.',
          style: TextStyle(color: context.noam.muted),
        ),
      ),
    );
  }
}
