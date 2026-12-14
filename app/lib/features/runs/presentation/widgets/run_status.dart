import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/format/fr_format.dart';
import '../../../../core/theme/noam_colors.dart';
import '../../../../core/widgets/progress_line.dart';

/// Status of a run: plain text when finished, progress while running, the error
/// in a tooltip when it failed.
class RunStatusBadge extends StatelessWidget {
  const RunStatusBadge({super.key, required this.run});

  final RunSummary run;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    switch (run.status) {
      case RunStatus.running:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          spacing: 4,
          children: [
            Text(run.status.label, style: TextStyle(color: c.accent)),
            ProgressLine(value: run.progress ?? 0, width: 48),
          ],
        );
      case RunStatus.failed:
        return Tooltip(
          message: run.error ?? 'Erreur inconnue',
          child: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 4,
            children: [
              Icon(Icons.error_outline, size: 16, color: c.loss),
              Flexible(
                child: Text(
                  run.status.label,
                  style: TextStyle(color: c.loss),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
        );
      case RunStatus.queued || RunStatus.cancelled:
        return Text(run.status.label, style: TextStyle(color: c.muted));
      case RunStatus.partial:
        return Tooltip(
          message:
              'Passes A et B seulement (passe C absente) : aucune métrique de gain, '
              'ne compte pas comme essai (D62).',
          child: Text(run.status.label, style: TextStyle(color: c.muted)),
        );
      case RunStatus.succeeded:
        return Text(run.status.label);
    }
  }
}

/// `Entraînement + Test · 02/01/2018 → 31/12/2024`
String periodLabel(RunPeriod p) =>
    '${p.touched.map((t) => t.label).join(' + ')} · ${Fr.date(p.start)} → ${Fr.date(p.end)}';
