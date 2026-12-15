import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/format/fr_format.dart';

/// The « Autre run » button of the pages that read one run. Disabled when there is no other.
class RunPicker extends StatelessWidget {
  const RunPicker({
    super.key,
    required this.runs,
    required this.runId,
    required this.tooltip,
    required this.onSelected,
  });

  /// The runs the page can show.
  final List<RunSummary> runs;
  final String runId;
  final String tooltip;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context) {
    final enabled = runs.any((r) => r.id != runId);
    return PopupMenuButton<String>(
      enabled: enabled,
      tooltip: tooltip,
      onSelected: onSelected,
      itemBuilder: (_) => [
        for (final r in runs)
          PopupMenuItem(
            value: r.id,
            child: Text(
              '#${r.id} · v${r.strategy.version} · ${Fr.date(r.period.start)} → '
              '${Fr.date(r.period.end)}',
            ),
          ),
      ],
      child: IgnorePointer(
        child: OutlinedButton(onPressed: enabled ? () {} : null, child: const Text('Autre run')),
      ),
    );
  }
}
