import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/format/fr_format.dart';
import '../../../../core/theme/noam_colors.dart';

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
        final p = run.progress ?? 0;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          spacing: 4,
          children: [
            Text(
              '${run.status.label} ${Fr.percent(p, decimals: 0)}',
              style: TextStyle(color: c.accent),
              overflow: TextOverflow.ellipsis,
            ),
            SizedBox(
              width: 64,
              child: LinearProgressIndicator(
                value: p,
                minHeight: 4,
                borderRadius: BorderRadius.circular(2),
              ),
            ),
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
      case RunStatus.succeeded:
        return Text(run.status.label);
    }
  }
}

/// `Entraînement + Test · 2018-01-02 → 2024-12-31`
String periodLabel(RunPeriod p) =>
    '${p.touched.map((t) => t.label).join(' + ')} · ${Fr.date(p.start)} → ${Fr.date(p.end)}';
