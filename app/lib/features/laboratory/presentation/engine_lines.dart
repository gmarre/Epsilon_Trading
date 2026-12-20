import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/resistance.dart';
import 'setup_chart.dart';

/// Lines of the engine shown on the charts already judged: all of them at first, the same for
/// every chart, as long as the application runs.
class EngineLines {
  const EngineLines({required this.keys, required this.pivots});

  /// The oblique resistances on the bodies (ADR 0033): v0 from the top of the impulse of 5 and
  /// 10 sessions, v1 the last segment of the envelope of the bodies (D86).
  static const allKeys = ['pivot_line5', 'pivot_line10', PivotLine.envelopeKey];

  static String label(String key) => switch (key) {
    PivotLine.envelopeKey => 'Droite v1, enveloppe des corps',
    _ => 'Droite, impulsion ${key.replaceFirst('pivot_line', '')}',
  };

  final Set<String> keys;
  final Set<SetupPivot> pivots;

  /// The oblique ones to draw; none before they are read.
  List<PivotLine> among(List<PivotLine>? lines) => [
    for (final l in lines ?? const <PivotLine>[])
      if (keys.contains(l.key)) l,
  ];
}

final engineLinesProvider = NotifierProvider<EngineLinesNotifier, EngineLines>(
  EngineLinesNotifier.new,
);

class EngineLinesNotifier extends Notifier<EngineLines> {
  @override
  EngineLines build() =>
      EngineLines(keys: {...EngineLines.allKeys}, pivots: {...SetupPivot.values});

  void showLine(String key, bool shown) => state = EngineLines(
    keys: shown ? {...state.keys, key} : ({...state.keys}..remove(key)),
    pivots: state.pivots,
  );

  void showPivot(SetupPivot p, bool shown) => state = EngineLines(
    keys: state.keys,
    pivots: shown ? {...state.pivots, p} : ({...state.pivots}..remove(p)),
  );
}

/// One box for each resistance of the engine and each horizontal pivot, with a sample of the
/// line; with the prices at D when the [bars] of one chart are given.
class EngineLinePicker extends ConsumerWidget {
  const EngineLinePicker({super.key, this.bars, this.lines});

  final List<SetupBar>? bars;
  final List<PivotLine>? lines;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final shown = ref.watch(engineLinesProvider);
    final notifier = ref.read(engineLinesProvider.notifier);
    final one = bars;
    return Wrap(
      spacing: 4,
      children: [
        for (final key in EngineLines.allKeys)
          () {
            final line = lines?.where((l) => l.key == key).firstOrNull;
            return _Box(
              pivot: null,
              envelope: key == PivotLine.envelopeKey,
              label: EngineLines.label(key),
              value: switch (line) {
                null => lines == null ? null : 'aucune',
                final l =>
                  '${Fr.number(l.value, decimals: 2)} '
                      '(${l.touches} touche${l.touches > 1 ? 's' : ''})',
              },
              shown: shown.keys.contains(key),
              onChanged: (v) => notifier.showLine(key, v),
            );
          }(),
        for (final p in SetupPivot.values)
          _Box(
            pivot: p,
            label: p.label,
            value: one == null || one.isEmpty ? null : Fr.number(p.of(one), decimals: 2),
            shown: shown.pivots.contains(p),
            onChanged: (v) => notifier.showPivot(p, v),
          ),
      ],
    );
  }
}

class _Box extends StatelessWidget {
  const _Box({
    required this.pivot,
    this.envelope = false,
    required this.label,
    required this.value,
    required this.shown,
    required this.onChanged,
  });

  final SetupPivot? pivot;
  final bool envelope;
  final String label;

  /// Price at D, on one chart.
  final String? value;
  final bool shown;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => MergeSemantics(
    child: InkWell(
      onTap: () => onChanged(!shown),
      borderRadius: NoamTokens.borderRadius,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: NoamTokens.tapTarget),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 6,
          children: [
            Checkbox(value: shown, onChanged: (v) => onChanged(v ?? false)),
            EngineLineSample(pivot: pivot, envelope: envelope),
            Flexible(
              child: Text([label, ?value].join(' : '), style: const TextStyle(fontSize: 13)),
            ),
            const SizedBox(width: 8),
          ],
        ),
      ),
    ),
  );
}
