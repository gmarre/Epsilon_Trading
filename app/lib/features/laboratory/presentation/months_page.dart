import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/panel.dart';
import '../../regime/presentation/regime_charts.dart' show regimeSizes, sizeColor, sizeLabel;
import '../data/lab_providers.dart';
import '../domain/lab_stats.dart';
import 'day_page.dart';
import 'lab_page_frame.dart';
import 'month_bars.dart';

/// The regime month by month (`/labo/regime?mois=2021-03`): sessions at each size of the
/// situational awareness, trades and expectancy; a month filters the list (plan v2, screen 6).
class MonthsPage extends StatelessWidget {
  const MonthsPage({super.key, this.month, this.reading = (pivot: null, signal: null, d63: null)});

  static const path = '/labo/regime';

  /// First day of the month that filters the trades; null for the whole training.
  final DateTime? month;
  final ReadingQuery reading;

  @override
  Widget build(BuildContext context) => LabPageFrame(
    title: 'Régime par mois',
    subtitle: 'Ce que la situational awareness permettait, et ce que les trades ont donné.',
    builder: (context, dataset) => [
      _Months(dataset: dataset, month: month, reading: readingOf(dataset, reading)),
    ],
  );
}

class _Months extends ConsumerWidget {
  const _Months({required this.dataset, required this.month, required this.reading});

  final LabDataset dataset;
  final DateTime? month;
  final TradeReading reading;

  void _open(BuildContext context, {(DateTime?,)? month, TradeReading? reading}) {
    final m = month == null ? this.month : month.$1, r = reading ?? this.reading;
    context.go(
      labLocation(MonthsPage.path, {
        'mois': m == null ? null : isoDate(m).substring(0, 7),
        ...readingParameters(r),
      }),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final months = ref.watch(labMonthsProvider(reading));
    return LabView(
      value: months,
      onRetry: () => ref.invalidate(labMonthsProvider(reading)),
      data: (all) {
        final index = all.indexWhere((m) => m.month == month);
        final selected = index < 0 ? null : all[index].month;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 16,
          children: [
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                LabSelect<DateTime?>(
                  label: 'Mois',
                  width: 150,
                  value: selected,
                  items: [(null, 'Tous'), for (final m in all) (m.month, Fr.month(m.month))],
                  onChanged: (m) => _open(context, month: (m,)),
                ),
                ReadingPickers(
                  dataset: dataset,
                  reading: reading,
                  onChanged: (r) => _open(context, reading: r),
                ),
              ],
            ),
            _ChartsPanel(
              months: all,
              selected: index < 0 ? null : index,
              // The month chosen again shows everything.
              onSelected: (i) => _open(context, month: (i == index ? null : all[i].month,)),
            ),
            _Trades(
              key: ValueKey((selected, reading)),
              month: selected,
              reading: reading,
              onClear: selected == null ? null : () => _open(context, month: (null,)),
            ),
          ],
        );
      },
    );
  }
}

class _ChartsPanel extends StatelessWidget {
  const _ChartsPanel({required this.months, required this.selected, required this.onSelected});

  final List<LabMonth> months;
  final int? selected;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final dates = [for (final m in months) m.month];
    final blocked = months.any((m) => m.blocked > 0);
    return Panel(
      title: 'Mois par mois',
      trailing: Text(
        'Toucher un mois pour filtrer les trades',
        style: TextStyle(fontSize: 12, color: c.muted),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 14,
        children: [
          MonthBars(
            months: dates,
            height: 150,
            bars: [
              for (final m in months)
                [
                  for (final s in regimeSizes)
                    (value: (m.sessionsBySize[s] ?? 0).toDouble(), color: sizeColor(c, s)),
                  (value: m.blocked.toDouble(), color: sizeColor(c, null)),
                ],
            ],
            format: (v) => Fr.number(v),
            describe: (i) => [
              for (final s in regimeSizes)
                if (months[i].sessionsBySize[s] case final n?) '$n à ${sizeLabel(s)}',
              if (months[i].blocked > 0) '${months[i].blocked} inconnues',
            ].join(', '),
            title: 'Séances par niveau de SA',
            legend: [
              for (final s in [...regimeSizes, if (blocked) null])
                Row(
                  mainAxisSize: MainAxisSize.min,
                  spacing: 6,
                  children: [
                    Container(width: 12, height: 12, color: sizeColor(c, s)),
                    Text(
                      s == null ? 'inconnu' : sizeLabel(s),
                      style: TextStyle(fontSize: 12, color: c.muted),
                    ),
                  ],
                ),
            ],
            selected: selected,
            onSelected: onSelected,
          ),
          MonthBars(
            months: dates,
            height: 100,
            bars: [
              for (final m in months) [(value: m.trades.toDouble(), color: c.muted)],
            ],
            format: (v) => Fr.number(v),
            describe: (i) => [
              '${months[i].trades} trades',
              if (months[i].setAside > 0) '${months[i].setAside} écartés',
            ].join(', '),
            title: 'Nombre de trades comptés',
            selected: selected,
            onSelected: onSelected,
          ),
          MonthBars(
            months: dates,
            height: 150,
            ticks: 4,
            years: true,
            bars: [
              for (final m in months)
                [(value: m.expectancyR ?? 0, color: (m.expectancyR ?? 0) >= 0 ? c.gain : c.loss)],
            ],
            format: (v) => Fr.number(v, decimals: 1, signed: true),
            describe: (i) => switch (months[i].expectancyR) {
              null => 'aucun trade',
              final e => '${Fr.r(e)} sur ${months[i].trades} trades',
            },
            title: 'Espérance par trade, en R',
            selected: selected,
            onSelected: onSelected,
          ),
        ],
      ),
    );
  }
}

/// The simulated trades of the month, or of the whole training, and their result by size.
class _Trades extends ConsumerStatefulWidget {
  const _Trades({super.key, required this.month, required this.reading, required this.onClear});

  final DateTime? month;
  final TradeReading reading;
  final VoidCallback? onClear;

  @override
  ConsumerState<_Trades> createState() => _TradesState();
}

class _TradesState extends ConsumerState<_Trades> {
  static const _step = 50;

  int _shown = _step;

  @override
  Widget build(BuildContext context) {
    final key = (
      reading: widget.reading,
      session: null,
      month: widget.month,
      status: CandidateStatus.trade,
    );
    final trades = ref.watch(labCandidatesProvider(key));
    final scope = widget.month == null ? 'tout l\'entraînement' : Fr.month(widget.month!);
    return LabView(
      value: trades,
      onRetry: () => ref.invalidate(labCandidatesProvider(key)),
      data: (all) => ResponsiveRow(
        flex: const [3, 2],
        minWidths: const [480, 400],
        children: [
          Panel(
            title: 'Trades simulés : $scope (${Fr.number(all.length)})',
            trailing: widget.onClear == null
                ? null
                : TextButton(onPressed: widget.onClear, child: const Text('Tout afficher')),
            child: _list(context, all),
          ),
          Panel(title: 'Résultat par niveau de SA : $scope', child: _bySize(context, all)),
        ],
      ),
    );
  }

  Widget _list(BuildContext context, List<LabCandidate> all) {
    final c = context.noam;
    if (all.isEmpty) return const Text('Aucun trade simulé.');
    final latest = all.reversed.take(_shown).toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        DataGrid(
          minWidth: 420,
          columns: const [
            GridColumn('Séance', flex: 15),
            GridColumn('Titre', flex: 11),
            GridColumn('SA', flex: 9, numeric: true),
            GridColumn('Résultat', flex: 15, numeric: true),
            GridColumn('Marques', flex: 17),
          ],
          rows: [
            for (final t in latest)
              GridRow(
                onTap: () => context.go(DayPage.of(t.instrumentId, t.session, widget.reading)),
                semanticLabel: 'Voir ${t.symbol} le ${Fr.date(t.session)}',
                cells: [
                  Text(Fr.date(t.session)),
                  Text(t.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                  Text(t.sa == null ? '—' : sizeLabel(t.sa)),
                  Text(
                    Fr.r(t.resultR!),
                    style: t.counted
                        ? TextStyle(color: c.signed(t.resultR))
                        : TextStyle(color: c.muted, decoration: TextDecoration.lineThrough),
                  ),
                  Text(
                    t.marks.map((m) => m.label).join(', '),
                    style: TextStyle(fontSize: 12, color: c.muted),
                  ),
                ],
              ),
          ],
        ),
        if (all.any((t) => t.marks.isNotEmpty))
          Text(
            'Résultat barré : écarté de l\'espérance. Marques : '
            '${[for (final m in TradeMark.values) '${m.label} = ${m.help}'].join(', ')}.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        if (all.length > _shown)
          OutlinedButton(
            onPressed: () => setState(() => _shown += _step),
            child: Text('Afficher plus (${Fr.number(all.length - _shown)} restants)'),
          ),
      ],
    );
  }

  Widget _bySize(BuildContext context, List<LabCandidate> all) {
    final c = context.noam;
    GridRow row(String name, LabSummary s) => GridRow(
      cells: [
        Text(name, style: const TextStyle(fontWeight: FontWeight.w500)),
        Text(Fr.number(s.trades)),
        Text(s.winRate == null ? '—' : Fr.percent(s.winRate!, decimals: 0)),
        Text(
          s.expectancyR == null ? '—' : Fr.r(s.expectancyR!),
          style: TextStyle(color: s.trades < fewTrades ? c.muted : c.signed(s.expectancyR)),
        ),
      ],
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        DataGrid(
          minWidth: 320,
          columns: const [
            GridColumn('SA à D−1', flex: 12),
            GridColumn('Trades', flex: 10, numeric: true),
            GridColumn('Réussite', flex: 11, numeric: true),
            GridColumn('Espérance', flex: 13, numeric: true),
          ],
          rows: [
            for (final s in regimeSizes)
              row(sizeLabel(s), LabSummary.ofTrades(all.where((t) => t.sa == s))),
            row('Tous', LabSummary.ofTrades(all)),
          ],
        ),
        Text(
          '${Fr.number(all.where((t) => !t.counted).length)} trades écartés. '
          '${setAsideNote(widget.reading, flagged: all.where((t) => t.counted && t.marks.contains(TradeMark.flagged)).length)}',
          style: TextStyle(fontSize: 12, color: c.muted),
        ),
        Text(
          'Résultat en R, la taille du trade n\'y change rien. En gris : moins de $fewTrades trades.',
          style: TextStyle(fontSize: 12, color: c.muted),
        ),
      ],
    );
  }
}
