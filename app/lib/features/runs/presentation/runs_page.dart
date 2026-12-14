import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../data/runs_providers.dart';
import 'widgets/run_status.dart';

/// List of the recorded runs (`GET /runs`). No mock-up: the table follows the
/// design system's table rules (§5).
class RunsPage extends ConsumerWidget {
  const RunsPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final runs = ref.watch(runsProvider);
    return PageFrame(
      children: [
        PageHeader(
          title: 'Backtests',
          below: Text(
            'Runs enregistrés, du plus récent au plus ancien.',
            style: TextStyle(color: context.noam.muted),
          ),
          actions: const [
            Tooltip(
              message: 'Écran de lancement : P1-16',
              child: FilledButton(onPressed: null, child: Text('Nouveau backtest')),
            ),
          ],
        ),
        Panel(
          child: AsyncView(
            value: runs,
            onRetry: () => ref.invalidate(runsProvider),
            data: (runs) => runs.isEmpty
                ? const Padding(
                    padding: EdgeInsets.all(16),
                    child: Text('Aucun run pour l\'instant.'),
                  )
                : RunsTable(runs: runs),
          ),
        ),
      ],
    );
  }
}

class RunsTable extends StatelessWidget {
  const RunsTable({super.key, required this.runs});

  final List<RunSummary> runs;

  static const _columns = [
    GridColumn('Run', flex: 5),
    GridColumn('Stratégie', flex: 14),
    GridColumn('Période', flex: 17),
    GridColumn('Statut', flex: 11),
    GridColumn('Trades', flex: 6, numeric: true),
    GridColumn('Espérance', flex: 9, numeric: true),
    GridColumn('PF', flex: 5, numeric: true),
    GridColumn('CAGR', flex: 8, numeric: true),
    GridColumn('DD max', flex: 8, numeric: true),
    GridColumn('Lancé le', flex: 10),
  ];

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final mono = context.mono.copyWith(fontSize: 13);
    const none = Text('—');
    return DataGrid(
      minWidth: 1000,
      columns: _columns,
      rows: [
        for (final r in runs)
          GridRow(
            onTap: () => context.go('/runs/${r.id}'),
            semanticLabel: 'Ouvrir le run ${r.id}',
            cells: [
              Text('#${r.id}', style: mono),
              _TwoLines(r.strategy.name, 'v${r.strategy.version}'),
              _TwoLines(
                '${Fr.date(r.period.start)} → ${Fr.date(r.period.end)}',
                r.period.touched.map((p) => p.label).join(' + '),
                leading: r.period.touched.contains(ResearchPeriod.validation)
                    ? Tooltip(
                        message: 'Touche la période de validation',
                        child: Icon(Icons.lock_outline, size: 14, color: c.loss),
                      )
                    : null,
              ),
              RunStatusBadge(run: r),
              if (r.headline case final h?) ...[
                Text(Fr.number(h.trades)),
                Text(Fr.r(h.expectancyR), style: TextStyle(color: c.signed(h.expectancyR))),
                Text(Fr.number(h.profitFactor, decimals: 2)),
                Text(Fr.percent(h.cagr, signed: true), style: TextStyle(color: c.signed(h.cagr))),
                Text(Fr.percent(h.maxDrawdown), style: TextStyle(color: c.signed(h.maxDrawdown))),
              ] else ...[
                none,
                none,
                none,
                none,
                none,
              ],
              _TwoLines(
                Fr.date(r.createdAt.toLocal()),
                Fr.time(r.createdAt.toLocal()),
                style: mono,
              ),
            ],
          ),
      ],
    );
  }
}

/// A cell with a main line and a muted second line.
class _TwoLines extends StatelessWidget {
  const _TwoLines(this.main, this.sub, {this.leading, this.style});

  final String main;
  final String sub;
  final Widget? leading;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    return Row(
      spacing: 6,
      children: [
        ?leading,
        Flexible(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            spacing: 2,
            children: [
              Text(main, style: style, overflow: TextOverflow.ellipsis),
              Text(sub, style: muted, overflow: TextOverflow.ellipsis),
            ],
          ),
        ),
      ],
    );
  }
}
