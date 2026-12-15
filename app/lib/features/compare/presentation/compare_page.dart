import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../runs/data/runs_providers.dart';
import '../../runs/presentation/widgets/profile_selector.dart';
import '../data/compare_providers.dart';
import '../domain/comparison.dart';

/// Most runs shown side by side.
const maxCompared = 4;

/// Runs side by side (`/compare?ids=128,131`), the first one as the reference.
///
/// Mock-up: `docs/design/Comparaison.dc.html`. Without ids, the three latest succeeded
/// runs.
class ComparePage extends ConsumerWidget {
  const ComparePage({super.key, this.ids = const [], this.profile});

  final List<String> ids;

  /// `?profile=`: the profile compared (D77), the reference one when null.
  final RunProfile? profile;

  /// Requested runs that exist; the latest succeeded ones when none is requested.
  static List<String> resolve(List<String> requested, List<RunSummary> runs) {
    final known = {for (final r in runs) r.id};
    final ids = <String>{
      for (final id in requested)
        if (known.contains(id)) id,
    }.take(maxCompared).toList();
    // Completed only when nothing is asked: a run removed from the list must stay out.
    final want = requested.isEmpty ? 3 : 0;
    final first = runs.where((r) => r.id == ids.firstOrNull).firstOrNull;
    final candidates = [
      for (final r in runs)
        if (r.status == RunStatus.succeeded && !ids.contains(r.id)) r,
    ]..sort((a, b) => b.createdAt.compareTo(a.createdAt));
    // Same strategy as the reference first.
    if (first != null) {
      candidates.sort(
        (a, b) =>
            (a.strategy.id == first.strategy.id ? 0 : 1) -
            (b.strategy.id == first.strategy.id ? 0 : 1),
      );
    }
    for (final r in candidates) {
      if (ids.length >= want) break;
      ids.add(r.id);
    }
    return ids;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final runs = ref.watch(runsProvider);
    return PageFrame(
      children: [
        AsyncView(
          value: runs,
          onRetry: () => ref.invalidate(runsProvider),
          data: (all) => _CompareView(ids: resolve(ids, all), profile: profile, all: all),
        ),
      ],
    );
  }
}

class _CompareView extends ConsumerWidget {
  const _CompareView({required this.ids, required this.profile, required this.all});

  final List<String> ids;
  final RunProfile? profile;
  final List<RunSummary> all;

  void _show(BuildContext context, List<String> ids) => _go(context, ids, profile);

  static void _go(BuildContext context, List<String> ids, RunProfile? profile) => context.go(
    '/compare?ids=${ids.join(',')}${profile == null ? '' : '&profile=${profile.wire}'}',
  );

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final ComparisonKey key = (ids: ids.join(','), profile: profile);
    final data = ref.watch(comparisonProvider(key));
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final addable = [
      for (final r in all)
        if (r.status == RunStatus.succeeded && !ids.contains(r.id)) r,
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        PageHeader(
          title: 'Comparaison de runs',
          actions: [
            PopupMenuButton<String>(
              enabled: addable.isNotEmpty && ids.length < maxCompared,
              tooltip: 'Ajouter un run à la comparaison',
              onSelected: (id) => _show(context, [...ids, id]),
              itemBuilder: (_) => [
                for (final r in addable)
                  PopupMenuItem(
                    value: r.id,
                    child: Text(
                      '#${r.id} · v${r.strategy.version} · ${Fr.date(r.period.start)} → '
                      '${Fr.date(r.period.end)} · coûts ×${Fr.nbsp}${Fr.compact(r.costMultiplier)}',
                    ),
                  ),
              ],
              child: IgnorePointer(
                child: OutlinedButton(
                  onPressed: addable.isNotEmpty && ids.length < maxCompared ? () {} : null,
                  child: const Text('+ Ajouter un run'),
                ),
              ),
            ),
          ],
        ),
        AsyncView(
          value: data,
          onRetry: () => ref.invalidate(comparisonProvider(key)),
          data: (d) {
            final runs = d.runs;
            final selector = d.profiles.length > 1
                ? ProfileSelector(
                    profiles: d.profiles,
                    reference: d.reference!,
                    selected: d.profile!,
                    onChanged: (p) => _go(context, ids, p == d.reference ? null : p),
                  )
                : null;
            if (runs.isEmpty) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 16,
                children: [
                  ?selector,
                  Text(
                    d.withoutProfile.isEmpty
                        ? 'Aucun run terminé à comparer. Lancez un backtest d\'abord.'
                        : 'Aucun de ces runs n\'a le profil « ${d.profile!.label} ».',
                  ),
                ],
              );
            }
            final colors = seriesColors(c, runs.length);
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 16,
              children: [
                ?selector,
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    for (final (i, r) in runs.indexed)
                      _RunChip(
                        run: r,
                        color: colors[i],
                        reference: i == 0,
                        onRemove: runs.length > 1
                            ? () => _show(context, [
                                for (final id in ids)
                                  if (id != r.id) id,
                              ])
                            : null,
                        onReference: i == 0
                            ? null
                            : () => _show(context, [
                                r.id,
                                for (final id in ids)
                                  if (id != r.id) id,
                              ]),
                      ),
                  ],
                ),
                Text(
                  [
                    _periodNote(runs.map((r) => r.summary).toList()),
                    if (illustrative) 'données d\'illustration',
                  ].join(' · '),
                  style: TextStyle(fontSize: 13, color: c.muted),
                ),
                if (d.skipped.isNotEmpty)
                  NoticeBanner(
                    info: true,
                    child: Text(
                      'Non comparé${d.skipped.length > 1 ? 's' : ''} : '
                      '${d.skipped.map((id) => '#$id').join(', ')} (run non terminé ou en échec).',
                    ),
                  ),
                if (d.withoutProfile.isNotEmpty)
                  NoticeBanner(
                    info: true,
                    child: Text(
                      'Sans profil « ${d.profile!.label} » : '
                      '${d.withoutProfile.map((id) => '#$id').join(', ')}.',
                    ),
                  ),
                if (runs.any((r) => r.summary.period.touched.contains(ResearchPeriod.validation)))
                  const NoticeBanner(
                    child: Text(
                      'Un run touche la période de validation : ne vous en servez pas pour choisir '
                      'une variante (D62).',
                    ),
                  ),
                if (runs.length == 1)
                  Text(
                    'Ajoutez un run pour le comparer à #${runs.first.id}.',
                    style: TextStyle(color: c.muted),
                  ),
                ResponsiveRow(
                  flex: const [1, 1],
                  minWidths: const [420, 360],
                  children: [
                    _EquityPanel(runs: runs, colors: colors),
                    _SettingsPanel(runs: runs),
                  ],
                ),
                _IndicatorsPanel(runs: runs),
                ResponsiveRow(
                  flex: const [1, 1],
                  minWidths: const [360, 320],
                  children: [
                    if (runs.length > 1) _OverlapPanel(runs: runs) else const SizedBox.shrink(),
                    _CautionPanel(runs: runs, all: all),
                  ],
                ),
              ],
            );
          },
        ),
      ],
    );
  }

  static String _periodNote(List<RunSummary> runs) {
    final first = runs.first.period;
    final same = runs.every((r) => r.period.start == first.start && r.period.end == first.end);
    final validation = runs.any((r) => r.period.touched.contains(ResearchPeriod.validation));
    final span = '${Fr.date(first.start)} → ${Fr.date(first.end)}';
    return [
      if (runs.length == 1)
        'Période $span'
      else if (same)
        'Même période $span pour les ${runs.length} runs'
      else
        'Périodes différentes : les indicateurs portent sur la période de chaque run, '
            'les trades communs sur la période partagée',
      if (!validation) 'période de validation non utilisée',
    ].join(' · ');
  }
}

/// Colours of the compared runs: the reference in `muted` (dashed), then `accent`,
/// `loss` and `text`. Lines also differ by width and dash, not by colour alone.
List<Color> seriesColors(NoamColors c, int n) =>
    [c.muted, c.accent, c.loss, c.text].take(n).toList();

class _RunChip extends StatelessWidget {
  const _RunChip({
    required this.run,
    required this.color,
    required this.reference,
    this.onRemove,
    this.onReference,
  });

  final ComparedRun run;
  final Color color;
  final bool reference;
  final VoidCallback? onRemove;
  final VoidCallback? onReference;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final label = Text(
      '${run.label} · v${run.summary.strategy.version}${reference ? ' · référence' : ''}',
      style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
    );
    return DecoratedBox(
      decoration: BoxDecoration(color: c.chip, borderRadius: BorderRadius.circular(999)),
      child: Padding(
        padding: const EdgeInsets.only(left: 12),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 6,
          children: [
            Container(
              width: 10,
              height: 10,
              decoration: BoxDecoration(color: color, shape: BoxShape.circle),
            ),
            if (onReference == null)
              Flexible(child: label)
            else
              Flexible(
                child: Tooltip(
                  message: 'Prendre ${run.label} comme référence',
                  child: InkWell(
                    onTap: onReference,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(minHeight: 44),
                      child: Align(widthFactor: 1, child: label),
                    ),
                  ),
                ),
              ),
            IconButton(
              tooltip: 'Retirer ${run.label} de la comparaison',
              onPressed: onRemove,
              iconSize: 16,
              icon: const Icon(Icons.close),
            ),
          ],
        ),
      ),
    );
  }
}

class _EquityPanel extends StatelessWidget {
  const _EquityPanel({required this.runs, required this.colors});

  final List<ComparedRun> runs;
  final List<Color> colors;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Courbes d\'equity superposées',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          SizedBox(
            height: 240,
            child: Semantics(
              label: 'Courbes d\'equity des runs ${runs.map((r) => r.label).join(', ')}',
              child: SfCartesianChart(
                plotAreaBorderWidth: 0,
                margin: EdgeInsets.zero,
                primaryXAxis: ChartStyle.dateAxis(c),
                primaryYAxis: ChartStyle.valueAxis(c, format: (v) => Fr.usd(v)),
                trackballBehavior: TrackballBehavior(
                  enable: true,
                  activationMode: ActivationMode.singleTap,
                  tooltipDisplayMode: TrackballDisplayMode.groupAllPoints,
                ),
                series: [
                  for (final (i, r) in runs.indexed)
                    LineSeries<EquityPoint, DateTime>(
                      name: r.label,
                      dataSource: r.equity,
                      xValueMapper: (p, _) => p.date,
                      yValueMapper: (p, _) => p.equity,
                      color: colors[i],
                      width: i == 1 ? 2.5 : 1.5,
                      dashArray: i == 0 ? const [5, 4] : null,
                      animationDuration: 0,
                    ),
                ],
              ),
            ),
          ),
          Wrap(
            spacing: 16,
            runSpacing: 4,
            children: [
              for (final (i, r) in runs.indexed)
                LegendDash(color: colors[i], label: r.label, dashed: i == 0),
            ],
          ),
        ],
      ),
    );
  }
}

class _SettingsPanel extends StatelessWidget {
  const _SettingsPanel({required this.runs});

  final List<ComparedRun> runs;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final summaries = runs.map((r) => r.summary).toList();
    final split = splitSettings(summaries);
    final ref = summaries.first;
    final hashes = summaries.map((s) => s.strategy.hash).toSet();
    return Panel(
      title: 'Ce qui change entre les runs',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          if (split.differ.isEmpty)
            Text(
              runs.length == 1 ? 'Un seul run.' : 'Aucun réglage du run ne diffère.',
              style: TextStyle(color: c.muted),
            )
          else
            DataGrid(
              minWidth: 130.0 + 200 * runs.length,
              columns: [
                const GridColumn('Réglage', flex: 13),
                for (final r in runs) GridColumn(r.label, flex: 20),
              ],
              rows: [
                for (final s in split.differ)
                  GridRow(
                    cells: [
                      Text(s.label, style: TextStyle(color: c.muted)),
                      for (final r in summaries)
                        Text(
                          s.value(r),
                          style: r != ref && s.value(r) != s.value(ref)
                              ? TextStyle(color: c.accent, fontWeight: FontWeight.w600)
                              : null,
                        ),
                    ],
                  ),
              ],
            ),
          if (hashes.length > 1)
            Text(
              'Les fichiers de stratégie diffèrent (empreintes différentes) : comparez les '
              'réglages dans l\'écran Stratégies.',
              style: TextStyle(fontSize: 12, color: c.muted),
            ),
          if (split.same.isNotEmpty)
            Text(
              'Identique : ${split.same.map((e) => '${e.$1.label.toLowerCase()} ${e.$2}').join(' · ')}',
              style: TextStyle(fontSize: 12, color: c.muted),
            ),
        ],
      ),
    );
  }
}

class _IndicatorsPanel extends StatelessWidget {
  const _IndicatorsPanel({required this.runs});

  final List<ComparedRun> runs;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final ref = runs.first;
    final others = runs.skip(1).toList();
    final mono = context.mono.copyWith(fontSize: 13);
    return Panel(
      title: 'Indicateurs',
      trailing: others.isEmpty
          ? null
          : Text(
              'Écart = run − référence ${ref.label}, en bleu s\'il est meilleur',
              style: TextStyle(fontSize: 12, color: c.muted),
            ),
      child: DataGrid(
        minWidth: 250.0 + 120 * runs.length + 110 * others.length,
        columns: [
          const GridColumn('Indicateur', flex: 25),
          for (final r in runs) GridColumn(r.label, flex: 12, numeric: true),
          for (final r in others) GridColumn('Écart ${r.label}', flex: 11, numeric: true),
        ],
        rows: [
          for (final ind in indicators)
            GridRow(
              cells: [
                Text(ind.label),
                for (final r in runs) Text(ind.format(ind.value(r.metrics)), style: mono),
                for (final r in others)
                  () {
                    final gap = ind.value(r.metrics) - ind.value(ref.metrics);
                    final v = ind.verdict(gap);
                    return Text(
                      ind.gap(gap),
                      style: mono.copyWith(
                        color: v > 0
                            ? c.gain
                            : v < 0
                            ? c.loss
                            : null,
                      ),
                    );
                  }(),
              ],
            ),
        ],
      ),
    );
  }
}

/// Trades of each run against the reference, over the days both cover.
class _OverlapPanel extends StatelessWidget {
  const _OverlapPanel({required this.runs});

  final List<ComparedRun> runs;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final ref = runs.first;
    return Panel(
      title: 'Trades communs',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 14,
        children: [
          for (final r in runs.skip(1))
            () {
              final o = TradeOverlap.of(ref, r);
              if (!o.overlaps) {
                return Text(
                  '${ref.label} et ${r.label} ne couvrent aucune séance commune.',
                  style: TextStyle(color: c.muted),
                );
              }
              final onlyB = TradeOverlap.expectancy(o.onlyB);
              final onlyA = TradeOverlap.expectancy(o.onlyA);
              final gap = o.commonResultGap;
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 6,
                children: [
                  Text(
                    '${ref.label} et ${r.label}, du ${Fr.date(o.from!)} au ${Fr.date(o.to!)}',
                    style: TextStyle(fontSize: 12, color: c.muted),
                  ),
                  _OverlapBar(
                    a: ref.label,
                    b: r.label,
                    onlyA: o.onlyA.length,
                    common: o.common.length,
                    onlyB: o.onlyB.length,
                  ),
                  Text(
                    [
                      if (onlyB != null)
                        'Les ${o.onlyB.length} trades propres à ${r.label} : espérance ${Fr.r(onlyB)}.',
                      if (onlyA != null)
                        'Les ${o.onlyA.length} trades propres à ${ref.label} : espérance ${Fr.r(onlyA)}.',
                      if (gap != null && gap.abs() >= 0.005)
                        'Sur les trades communs, ${r.label} fait ${Fr.r(gap)} par trade.',
                      if (o.onlyA.isEmpty && o.onlyB.isEmpty)
                        'Mêmes entrées sur la période commune.',
                    ].join(' '),
                    style: const TextStyle(fontSize: 13),
                  ),
                ],
              );
            }(),
        ],
      ),
    );
  }
}

class _OverlapBar extends StatelessWidget {
  const _OverlapBar({
    required this.a,
    required this.b,
    required this.onlyA,
    required this.common,
    required this.onlyB,
  });

  final String a;
  final String b;
  final int onlyA;
  final int common;
  final int onlyB;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    Widget part(String label, int n, Color bg, Color fg) => Container(
      constraints: const BoxConstraints(minHeight: 28),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(color: bg, borderRadius: NoamTokens.borderRadius),
      child: Text(
        '$label · ${Fr.number(n)}',
        style: context.mono.copyWith(fontSize: 12, color: fg),
      ),
    );
    return Wrap(
      spacing: 6,
      runSpacing: 6,
      children: [
        part('$a seul', onlyA, c.chip, c.text),
        part('communs', common, c.accent.withValues(alpha: 0.18), c.text),
        part('$b seul', onlyB, c.chip, c.text),
      ],
    );
  }
}

class _CautionPanel extends StatelessWidget {
  const _CautionPanel({required this.runs, required this.all});

  final List<ComparedRun> runs;
  final List<RunSummary> all;

  @override
  Widget build(BuildContext context) {
    final families = runs.map((r) => r.summary.strategy.family).toSet();
    final trials = [
      for (final f in families)
        all
            .where((r) => r.strategy.family == f)
            .fold<int>(0, (m, r) => r.familyTrialCount > m ? r.familyTrialCount : m),
    ].fold<int>(0, (s, n) => s + n);
    return Panel(
      title: 'Prudence',
      child: Text(
        '$trials essai${trials > 1 ? 's' : ''} sur ${families.length > 1 ? 'ces stratégies' : 'cette stratégie'} '
        '(D62). Plus on compare de variantes, plus le meilleur résultat risque d\'être dû au '
        'hasard : confirmez sur la période de test avant de retenir une version.',
        style: const TextStyle(fontSize: 13),
      ),
    );
  }
}
