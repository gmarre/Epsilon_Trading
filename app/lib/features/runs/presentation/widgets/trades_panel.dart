import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/format/fr_format.dart';
import '../../../../core/theme/noam_colors.dart';
import '../../../../core/time/new_york.dart';
import '../../../../core/widgets/data_grid.dart';
import '../../../../core/widgets/page_frame.dart';
import '../../../../core/widgets/panel.dart';
import '../../data/runs_providers.dart';

/// Trades of a run, most recent first, with a text filter (symbol, setup, exit).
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
          final matching = all.reversed.where(_matches).toList();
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
                    '${_filter.isEmpty ? '' : ' filtrés (${Fr.number(all.length)} au total)'}',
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
        Text(Fr.r(t.resultR, decimals: 1), style: TextStyle(color: c.signed(t.resultR))),
      ],
    );
  }
}
