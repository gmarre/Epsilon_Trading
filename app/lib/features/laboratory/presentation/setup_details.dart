import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/verdict_text.dart';
import 'lab_page_frame.dart';

/// Groups of the dataset shown with a chart, in this order.
const _groups = ['impulsion', 'canal', 'resserrement', 'volume'];

/// What was measured on a chart of the review, then what the earlier definitions of the base
/// say of it. For a chart already judged only: it would bias the answer.
class SetupDetails extends StatelessWidget {
  const SetupDetails({super.key, required this.chart, required this.measures});

  final SetupChart chart;

  /// Measures of the dataset, for their names, units and windows.
  final List<LabMeasure> measures;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final known = [
      for (final m in measures)
        if (chart.measures.containsKey(m.key)) m,
    ];
    final windows = {for (final m in known) ?m.window}.toList()..sort();
    final small = TextStyle(fontSize: 12, color: c.muted);
    final number = context.mono.copyWith(fontSize: 11);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        if (known.isEmpty)
          Text('Le titre n\'était pas dans la liste ce jour-là : aucune mesure.', style: small)
        else ...[
          Table(
            columnWidths: const {0: FlexColumnWidth(3.4)},
            defaultVerticalAlignment: TableCellVerticalAlignment.middle,
            children: [
              TableRow(
                children: [
                  Text('Séances', style: small),
                  for (final w in windows) Text('$w', textAlign: TextAlign.right, style: small),
                ],
              ),
              for (final group in _groups)
                for (final (i, m) in _bases(known, group).indexed)
                  TableRow(
                    decoration: i == 0
                        ? BoxDecoration(
                            border: Border(top: BorderSide(color: c.line)),
                          )
                        : null,
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 2),
                        child: Tooltip(
                          message: m.help,
                          child: Text(_name(m), style: const TextStyle(fontSize: 12)),
                        ),
                      ),
                      for (final w in windows)
                        Text(
                          _value(known, m.base, w),
                          textAlign: TextAlign.right,
                          maxLines: 1,
                          softWrap: false,
                          style: number,
                        ),
                    ],
                  ),
            ],
          ),
          Text(
            [
              for (final m in known)
                if (m.window == null)
                  '${m.label} : ${switch (chart.measures[m.key]) {
                    null => 'inconnu',
                    final v => measureValue(m, v),
                  }}',
            ].join(' · '),
            style: const TextStyle(fontSize: 12),
          ),
        ],
        for (final v in chart.verdicts)
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 2,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      v.label,
                      style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                    ),
                  ),
                  VerdictText(v.verdict),
                ],
              ),
              for (final r in v.checks)
                Row(
                  spacing: 8,
                  children: [
                    Expanded(child: Text(r.label, style: small)),
                    Text(checkValue(r), style: number),
                    SizedBox(
                      width: 80,
                      child: Align(alignment: Alignment.centerRight, child: VerdictText(r.verdict)),
                    ),
                  ],
                ),
            ],
          ),
      ],
    );
  }

  /// The first window of each measure of a group that has several.
  static List<LabMeasure> _bases(List<LabMeasure> known, String group) => {
    for (final m in known.reversed)
      if (m.group == group && m.window != null) m.base: m,
  }.values.toList().reversed.toList();

  static String _name(LabMeasure m) => switch (m.unit) {
    'ADR' => '${m.label}, ADR',
    'ADR par séance' => '${m.label}, ADR/j',
    'séances' => '${m.label}, j',
    'part par séance' => '${m.label}, /j',
    _ => m.label,
  };

  String _value(List<LabMeasure> known, String base, int window) {
    for (final m in known) {
      if (m.base == base && m.window == window) {
        final v = chart.measures[m.key];
        if (v == null) return '—';
        final decimals = m.unit == 'séances' || v.abs() >= 100 ? 0 : (v.abs() >= 10 ? 1 : 2);
        return Fr.number(v, decimals: decimals);
      }
    }
    return '';
  }
}
