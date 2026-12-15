import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/format/fr_format.dart';
import '../../../../core/theme/noam_colors.dart';
import '../../../../core/time/new_york.dart';
import '../../../../core/widgets/data_grid.dart';
import '../../../../core/widgets/noam_chip.dart';
import '../../../../core/widgets/page_frame.dart';
import '../../../../core/widgets/panel.dart';
import '../../data/runs_providers.dart';

/// Colour of a trade result: plain text for a « nul » result (±0.1 R, D76), else signed.
Color resultColor(NoamColors c, Trade t) => t.isNeutral ? c.text : c.signed(t.resultR);

/// Trades of a run, most recent first, with a text filter (symbol, setup, exit). The trades
/// played « à blanc » (D76) are not in it: [ShadowTradesPanel] lists them.
class TradesPanel extends ConsumerStatefulWidget {
  const TradesPanel({super.key, required this.runId, this.pageSize = 50});

  final String runId;
  final int pageSize;

  @override
  ConsumerState<TradesPanel> createState() => _TradesPanelState();
}

class _TradesPanelState extends ConsumerState<TradesPanel> {
  String _filter = '';
  bool _showAll = false;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final trades = ref.watch(runTradesProvider(widget.runId));
    return Panel(
      title: 'Trades',
      trailing: SizedBox(
        width: 260,
        child: TextField(
          decoration: const InputDecoration(
            hintText: 'Titre, setup, motif de sortie…',
            prefixIcon: Icon(Icons.search, size: 18),
          ),
          onChanged: (v) => setState(() => _filter = v.trim().toLowerCase()),
        ),
      ),
      child: AsyncView(
        value: trades,
        onRetry: () => ref.invalidate(runTradesProvider(widget.runId)),
        data: (all) {
          final matching = all.reversed.where((t) => !t.shadow && _matches(t)).toList();
          final real = all.where((t) => !t.shadow).length;
          final shown = _showAll ? matching : matching.take(widget.pageSize).toList();
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 8,
            children: [
              DataGrid(
                minWidth: 860,
                columns: const [
                  GridColumn('Entrée (New York)', flex: 15),
                  GridColumn('Titre', flex: 8),
                  GridColumn('Setup', flex: 10),
                  GridColumn('Prix', flex: 9, numeric: true),
                  GridColumn('Stop', flex: 9, numeric: true),
                  GridColumn('Séances', flex: 8, numeric: true),
                  GridColumn('Sortie', flex: 17),
                  GridColumn('Résultat', flex: 10, numeric: true),
                ],
                rows: [for (final t in shown) _row(context, t)],
              ),
              Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 12,
                children: [
                  Text(
                    '${Fr.number(shown.length)} sur ${Fr.number(matching.length)} trades'
                    '${_filter.isEmpty ? '' : ' filtrés (${Fr.number(real)} au total)'}',
                    style: TextStyle(fontSize: 12, color: c.muted),
                  ),
                  if (!_showAll && matching.length > shown.length)
                    TextButton(
                      onPressed: () => setState(() => _showAll = true),
                      child: const Text('Tout afficher'),
                    ),
                ],
              ),
            ],
          );
        },
      ),
    );
  }

  bool _matches(Trade t) =>
      _filter.isEmpty ||
      t.symbol.toLowerCase().contains(_filter) ||
      t.setup.toLowerCase().contains(_filter) ||
      t.exitReason.toLowerCase().contains(_filter);

  GridRow _row(BuildContext context, Trade t) {
    final c = context.noam;
    return GridRow(
      cells: [
        Text(
          Fr.dateTime(newYorkWallClock(t.entryTime)),
          style: context.mono.copyWith(fontSize: 13),
        ),
        Text(t.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
        Text(t.setup),
        Text(Fr.price(t.entryPrice)),
        Text(Fr.price(t.initialStop)),
        Text(Fr.number(t.holdingSessions)),
        Text(t.exitReason),
        Text(Fr.r(t.resultR, decimals: 1), style: TextStyle(color: resultColor(c, t))),
      ],
    );
  }
}

/// Trades played « à blanc » (D76): signals refused only because the budget of the
/// drawdown level was too small (or the cost check failed), followed without capital.
/// Their result counts for the levels; they are not in the results. Hidden when none.
class ShadowTradesPanel extends ConsumerWidget {
  const ShadowTradesPanel({super.key, required this.runId});

  final String runId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final all = ref.watch(runTradesProvider(runId)).value;
    final shadows = [
      for (final t in (all ?? const <Trade>[]).reversed)
        if (t.shadow) t,
    ];
    if (shadows.isEmpty) return const SizedBox.shrink();
    return Panel(
      title: 'Trades à blanc',
      trailing: Text(
        '${Fr.number(shadows.length)} trades',
        style: TextStyle(fontSize: 12, color: c.muted),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          Text(
            'Signaux refusés seulement parce que le budget du palier était trop petit (ou que le '
            'contrôle des coûts échouait) : suivis sans capital, ils ne comptent pas dans les '
            'résultats, mais leur résultat compte pour descendre ou remonter de palier (D76).',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          DataGrid(
            minWidth: 760,
            columns: const [
              GridColumn('Entrée (New York)', flex: 15),
              GridColumn('Titre', flex: 8),
              GridColumn('', flex: 8),
              GridColumn('Prix', flex: 9, numeric: true),
              GridColumn('Stop', flex: 9, numeric: true),
              GridColumn('Sortie', flex: 17),
              GridColumn('Résultat', flex: 10, numeric: true),
            ],
            rows: [
              for (final t in shadows)
                GridRow(
                  cells: [
                    Text(
                      Fr.dateTime(newYorkWallClock(t.entryTime)),
                      style: context.mono.copyWith(fontSize: 13, color: c.muted),
                    ),
                    Text(
                      t.symbol,
                      style: TextStyle(fontWeight: FontWeight.w600, color: c.muted),
                    ),
                    const Align(alignment: Alignment.centerLeft, child: NoamChip('à blanc')),
                    Text(Fr.price(t.entryPrice), style: TextStyle(color: c.muted)),
                    Text(Fr.price(t.initialStop), style: TextStyle(color: c.muted)),
                    Text(t.exitReason, style: TextStyle(color: c.muted)),
                    Text(Fr.r(t.resultR, decimals: 1), style: TextStyle(color: resultColor(c, t))),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }
}
