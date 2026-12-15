import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../theme/noam_colors.dart';

/// A verdict with its sign and colour: `✓ VRAI`, `✗ FAUX`, `? INCONNU`.
class VerdictText extends StatelessWidget {
  const VerdictText(this.verdict, {super.key});

  final Verdict verdict;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final (mark, color) = switch (verdict) {
      Verdict.isTrue => ('✓', c.accent),
      Verdict.isFalse => ('✗', c.loss),
      Verdict.unknown => ('?', c.loss),
      Verdict.notApplicable => ('–', c.muted),
    };
    return Text(
      '$mark ${verdict.label}',
      style: TextStyle(fontSize: 12, color: color, fontWeight: FontWeight.w600),
    );
  }
}
