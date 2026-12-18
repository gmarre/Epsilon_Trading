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
  const EngineLines({required this.scales, required this.pivots});

  /// Scales of the impulse the oblique resistances start from (ADR 0033).
  static const allScales = [5, 10];

  final Set<int> scales;
  final Set<SetupPivot> pivots;

  /// The oblique ones to draw; none before they are read.
  List<PivotLine> among(List<PivotLine>? lines) => [
    for (final l in lines ?? const <PivotLine>[])
      if (scales.contains(l.scale)) l,
  ];
}

final engineLinesProvider = NotifierProvider<EngineLinesNotifier, EngineLines>(
  EngineLinesNotifier.new,
);

class EngineLinesNotifier extends Notifier<EngineLines> {
  @override
  EngineLines build() =>
      EngineLines(scales: {...EngineLines.allScales}, pivots: {...SetupPivot.values});

  void showScale(int scale, bool shown) => state = EngineLines(
    scales: shown ? {...state.scales, scale} : ({...state.scales}..remove(scale)),
    pivots: state.pivots,
  );

  void showPivot(SetupPivot p, bool shown) => state = EngineLines(
    scales: state.scales,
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
        for (final scale in EngineLines.allScales)
          () {
            final line = lines?.where((l) => l.scale == scale).firstOrNull;
            return _Box(
              pivot: null,
              label: 'Droite, impulsion $scale',
              value: switch (line) {
                null => lines == null ? null : 'aucune',
                final l =>
                  '${Fr.number(l.value, decimals: 2)} '
                      '(${l.touches} touche${l.touches > 1 ? 's' : ''})',
              },
              shown: shown.scales.contains(scale),
              onChanged: (v) => notifier.showScale(scale, v),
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
    required this.label,
    required this.value,
    required this.shown,
    required this.onChanged,
  });

  final SetupPivot? pivot;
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
            EngineLineSample(pivot: pivot),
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
