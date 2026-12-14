import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../data/strategies_providers.dart';
import '../domain/labels.dart';

/// The strategies of `strategies/` (`GET /strategies`). Mock-up: the « Mes
/// stratégies » list of `docs/design/Strategie.dc.html`.
class StrategiesPage extends ConsumerWidget {
  const StrategiesPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final strategies = ref.watch(strategiesProvider);
    return PageFrame(
      children: [
        PageHeader(
          title: 'Stratégies',
          below: Text(
            'Une stratégie est un fichier YAML de strategies/. Les brouillons (_drafts) et '
            'le modèle (_template) ne sont pas chargés (D32).',
            style: TextStyle(color: c.muted),
          ),
        ),
        Panel(
          child: AsyncView(
            value: strategies,
            onRetry: () => ref.invalidate(strategiesProvider),
            data: (items) => DataGrid(
              minWidth: 760,
              columns: const [
                GridColumn('Stratégie', flex: 30),
                GridColumn('Version', flex: 10),
                GridColumn('Portée', flex: 12),
                GridColumn('Sens', flex: 8),
                GridColumn('Statut', flex: 12),
                GridColumn('Fichier', flex: 34),
              ],
              rows: [
                for (final s in items)
                  GridRow(
                    onTap: () => context.go('/strategies/${s.id}'),
                    semanticLabel: 'Ouvrir la stratégie ${s.name}',
                    cells: [
                      Text(s.name, style: const TextStyle(fontWeight: FontWeight.w600)),
                      Text('v${s.version}', style: context.mono.copyWith(fontSize: 13)),
                      Text(valueLabel(s.scope)),
                      Text(valueLabel(s.direction)),
                      Align(alignment: Alignment.centerLeft, child: NoamChip(valueLabel(s.status))),
                      Text(s.path, style: context.mono.copyWith(fontSize: 12, color: c.muted)),
                    ],
                  ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
