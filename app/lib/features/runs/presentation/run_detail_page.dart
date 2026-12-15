import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/charts/equity_chart.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/kpi.dart';
import '../../../core/widgets/meter_bar.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../../core/widgets/progress_line.dart';
import '../../verdict/data/verdict_providers.dart';
import '../data/runs_providers.dart';
import 'widgets/profile_selector.dart';
import 'widgets/run_status.dart';
import 'widgets/trades_panel.dart';

/// Results of a run (`GET /runs/{id}` and its sub-resources).
///
/// Mock-ups: `docs/design/Main.dc.html` (dark) and `Clair.dc.html` (light).
class RunDetailPage extends ConsumerWidget {
  const RunDetailPage({super.key, required this.runId, this.profile});

  final String runId;

  /// `?profile=`: the profile shown (D77), the reference one when null.
  final RunProfile? profile;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final detail = ref.watch(runDetailProvider(runId));
    if (detail case AsyncData(:final value)) return _RunDetailView(detail: value, asked: profile);
    return PageFrame(
      children: [
        PageHeader(
          title: 'Run #$runId',
          above: _Breadcrumb(runId: runId),
        ),
        AsyncView(
          value: detail,
          onRetry: () => ref.invalidate(runDetailProvider(runId)),
          data: (_) => const SizedBox.shrink(),
        ),
      ],
    );
  }
}

class _Breadcrumb extends ConsumerWidget {
  const _Breadcrumb({required this.runId, this.commit});

  final String runId;
  final String? commit;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final muted = TextStyle(fontSize: 13, color: c.muted);
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    return Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Semantics(
          link: true,
          child: InkWell(
            onTap: () => context.go('/runs'),
            child: Text('Backtests', style: muted.copyWith(decoration: TextDecoration.underline)),
          ),
        ),
        Text(' › Run #$runId', style: muted),
        if (commit != null) ...[
          Text(' · ', style: muted),
          Text(commit!, style: context.mono.copyWith(fontSize: 13, color: c.muted)),
        ],
        if (illustrative) Text(' · données d\'illustration', style: muted),
      ],
    );
  }
}

class _RunDetailView extends StatelessWidget {
  const _RunDetailView({required this.detail, this.asked});

  final RunDetail detail;
  final RunProfile? asked;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final s = detail.summary;
    // A profile this run does not have (an old link): its reference one.
    final shown = detail.results(asked) ?? detail.reference;
    final costs = s.costMultiplier == s.costMultiplier.roundToDouble()
        ? Fr.number(s.costMultiplier)
        : Fr.number(s.costMultiplier, decimals: 1);
    return PageFrame(
      children: [
        PageHeader(
          above: _Breadcrumb(runId: s.id, commit: s.gitCommit),
          title: s.strategy.name,
          titleSuffix: 'v${s.strategy.version}',
          below: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              NoamChip(periodLabel(s.period)),
              NoamChip('Capital ${Fr.usd(s.capital)}'),
              NoamChip('Coûts ×$costs'),
              NoamChip(
                s.countsAsTrial
                    ? 'Essai n° ${s.familyTrialCount} de la famille'
                    : 'Hors compteur d\'essais',
              ),
              if (s.validationUnlocked)
                NoamChip('Validation déverrouillée', color: c.loss, icon: Icons.lock_open)
              else
                NoamChip(
                  'Période de validation intacte',
                  color: c.accent,
                  icon: Icons.lock_outline,
                ),
            ],
          ),
          actions: [
            OutlinedButton(
              onPressed: () => context.go('/compare?ids=${s.id}'),
              child: const Text('Comparer'),
            ),
            if (canHaveVerdict(s))
              OutlinedButton(
                onPressed: () => context.go('/verdict?run=${s.id}'),
                child: const Text('Verdict'),
              ),
            if (s.status == RunStatus.succeeded)
              OutlinedButton(
                onPressed: () => context.go('/diagnostic?run=${s.id}'),
                child: const Text('Diagnostic'),
              ),
            OutlinedButton(
              onPressed: () => context.go('/runs/new?strategy=${s.strategy.id}&costs=2'),
              child: const Text('Relancer avec coûts ×2'),
            ),
          ],
        ),
        if (shown == null) ...[
          _NotFinished(run: s, notes: detail.notes),
          // a partial run (passes A and B) has its funnel, never a gain metric
          if (s.status == RunStatus.partial) _FunnelPanel(runId: s.id),
        ] else ...[
          if (detail.profiles.length > 1)
            ProfileSelector(
              profiles: [for (final p in detail.profiles) p.profile],
              reference: detail.reference!.profile,
              selected: shown.profile,
              onChanged: (p) => context.go(
                p == detail.reference!.profile
                    ? '/runs/${s.id}'
                    : '/runs/${s.id}?profile=${p.wire}',
              ),
            ),
          KpiGrid(metrics: shown.metrics),
          ResponsiveRow(
            flex: const [3, 1],
            minWidths: const [560, 280],
            children: [
              _EquityPanel(profile: (runId: s.id, profile: shown.profile)),
              _FunnelPanel(runId: s.id),
            ],
          ),
          ResponsiveRow(
            flex: const [3, 2],
            minWidths: const [460, 300],
            children: [
              _YearsPanel(years: shown.byYear),
              _RegimePanel(runId: s.id, regimes: shown.byRegime),
            ],
          ),
          TradesPanel(profile: (runId: s.id, profile: shown.profile)),
          ShadowTradesPanel(profile: (runId: s.id, profile: shown.profile)),
        ],
      ],
    );
  }
}

class _NotFinished extends StatelessWidget {
  const _NotFinished({required this.run, this.notes = const []});

  final RunSummary run;
  final List<String> notes;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Statut du run',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 12,
        children: [
          RunStatusBadge(run: run),
          if (run.status == RunStatus.running) ProgressLine(value: run.progress ?? 0),
          if (run.error != null) SelectableText(run.error!, style: TextStyle(color: c.loss)),
          for (final n in notes) Text(n, style: TextStyle(color: c.muted, fontSize: 13)),
          if (notes.isEmpty && !run.status.finished)
            Text(
              'Les résultats s\'affichent quand le run est terminé.',
              style: TextStyle(color: c.muted, fontSize: 13),
            ),
        ],
      ),
    );
  }
}

/// The eight key indicators of a run (design system §5, KPI card).
class KpiGrid extends StatelessWidget {
  const KpiGrid({super.key, required this.metrics});

  final RunMetrics metrics;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final m = metrics;
    final kpis = [
      ('Trades', Fr.number(m.trades), '${Fr.number(m.tradesPerMonth, decimals: 1)} par mois', null),
      ('Espérance', Fr.r(m.expectancyR), 'net de coûts', c.signed(m.expectancyR)),
      (
        'Taux de réussite',
        Fr.percent(m.winRate, decimals: 0),
        'gain moyen ${Fr.r(m.avgWinR, decimals: 1)}',
        null,
      ),
      (
        'Profit factor',
        Fr.profitFactor(m.profitFactor),
        'perte moyenne ${Fr.r(m.avgLossR, decimals: 1)}',
        null,
      ),
      (
        'CAGR',
        Fr.percent(m.cagr, signed: true),
        switch (m.benchmark) {
          final b? => '${b.symbol} ${Fr.percent(b.cagr, signed: true)}',
          null => 'indice de référence absent',
        },
        c.signed(m.cagr),
      ),
      (
        'Drawdown max',
        Fr.percent(m.maxDrawdown),
        switch (m.maxDrawdownDate) {
          final d? => 'le ${Fr.date(d)}',
          null => 'jamais sous un sommet',
        },
        c.signed(m.maxDrawdown),
      ),
      (
        'Sharpe',
        Fr.number(m.sharpe, decimals: 2),
        'Sortino ${Fr.number(m.sortino, decimals: 2)}',
        null,
      ),
      ('Exposition', Fr.percent(m.exposure, decimals: 0), 'du capital, en moyenne', null),
    ];
    return KpiWrap(
      label: 'Indicateurs clés',
      children: [
        for (final (label, value, sub, color) in kpis)
          KpiTile(label: label, value: value, sub: sub, color: color),
      ],
    );
  }
}

class _EquityPanel extends ConsumerWidget {
  const _EquityPanel({required this.profile});

  final ProfileKey profile;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final equity = ref.watch(runEquityProvider(profile));
    return Panel(
      title: 'Courbe d\'equity et drawdown',
      trailing: Wrap(
        spacing: 16,
        children: [
          LegendDash(color: c.accent, label: 'Stratégie'),
          LegendDash(color: c.muted, label: 'SPY', dashed: true),
        ],
      ),
      child: AsyncView(
        value: equity,
        onRetry: () => ref.invalidate(runEquityProvider(profile)),
        data: (points) => EquityChart(points: points),
      ),
    );
  }
}

class _FunnelPanel extends ConsumerWidget {
  const _FunnelPanel({required this.runId});

  final String runId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final funnel = ref.watch(runFunnelProvider(runId));
    return Panel(
      title: 'Entonnoir moyen par séance',
      child: AsyncView(
        value: funnel,
        onRetry: () => ref.invalidate(runFunnelProvider(runId)),
        data: (f) {
          // Log scale: the steps span four orders of magnitude.
          final top = math.log(f.steps.first.avgPerSession + 1);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 10,
            children: [
              for (final step in f.steps)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 4,
                  children: [
                    Row(
                      children: [
                        Expanded(child: Text(step.label, style: const TextStyle(fontSize: 12))),
                        Text(
                          Fr.number(step.avgPerSession, decimals: step.avgPerSession < 10 ? 2 : 0),
                          style: context.mono.copyWith(fontSize: 12),
                        ),
                      ],
                    ),
                    MeterBar(fraction: math.log(step.avgPerSession + 1) / top, color: c.accent),
                  ],
                ),
              if (f.mostEliminating.isNotEmpty)
                Text(
                  'Critères les plus éliminatoires : ${f.mostEliminating.join(', puis ')}.',
                  style: TextStyle(fontSize: 12, color: c.muted),
                ),
            ],
          );
        },
      ),
    );
  }
}

class _YearsPanel extends StatelessWidget {
  const _YearsPanel({required this.years});

  final List<YearStats> years;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    const none = Text('—');
    return Panel(
      title: 'Par année',
      child: DataGrid(
        minWidth: 440,
        columns: const [
          GridColumn('Année', flex: 16),
          GridColumn('Trades', flex: 14, numeric: true),
          GridColumn('Réussite', flex: 18, numeric: true),
          GridColumn('Espérance', flex: 18, numeric: true),
          GridColumn('Rendement', flex: 17, numeric: true),
          GridColumn('DD max', flex: 17, numeric: true),
        ],
        rows: [
          for (final y in years)
            GridRow(
              cells: [
                Text('${y.year}', style: const TextStyle(fontWeight: FontWeight.w500)),
                Text(Fr.number(y.trades)),
                if (y.winRate case final w?) Text(Fr.percent(w, decimals: 0)) else none,
                if (y.expectancyR case final e?)
                  Text(Fr.r(e), style: TextStyle(color: c.signed(e)))
                else
                  none,
                Text(
                  Fr.percent(y.returnRatio, signed: true),
                  style: TextStyle(color: c.signed(y.returnRatio)),
                ),
                Text(Fr.percent(y.maxDrawdown), style: TextStyle(color: c.signed(y.maxDrawdown))),
              ],
            ),
        ],
      ),
    );
  }
}

class _RegimePanel extends StatelessWidget {
  const _RegimePanel({required this.runId, required this.regimes});

  final String runId;
  final List<RegimeStats> regimes;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final maxAbs = regimes.fold(0.0, (m, r) => math.max(m, (r.expectancyR ?? 0).abs()));
    return Panel(
      title: 'Par régime de marché (SA)',
      trailing: TextButton(
        onPressed: () => context.go('/regime?run=$runId'),
        child: const Text('Dans le temps'),
      ),
      gap: 12,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          for (final r in regimes)
            Row(
              spacing: 10,
              children: [
                SizedBox(
                  width: 64,
                  child: Text(
                    'SA ${Fr.number(r.sizeMultiplier, decimals: r.sizeMultiplier == r.sizeMultiplier.roundToDouble() ? 0 : 2)}',
                    style: context.mono.copyWith(fontSize: 13),
                  ),
                ),
                Expanded(
                  child: MeterBar(
                    fraction: maxAbs == 0 ? 0 : (r.expectancyR ?? 0).abs() / maxAbs,
                    color: c.signed(r.expectancyR),
                    height: 14,
                  ),
                ),
                SizedBox(
                  width: 76,
                  child: Text(
                    r.expectancyR == null ? '—' : Fr.r(r.expectancyR!),
                    textAlign: TextAlign.right,
                    style: context.mono.copyWith(fontSize: 13, color: c.signed(r.expectancyR)),
                  ),
                ),
                SizedBox(
                  width: 72,
                  child: Text(
                    '${Fr.number(r.trades)} trades',
                    textAlign: TextAlign.right,
                    style: TextStyle(fontSize: 12, color: c.muted),
                  ),
                ),
              ],
            ),
          Text(
            'Espérance par trade selon le multiplicateur de taille du jour.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }
}
