import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/meter_bar.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../runs/data/runs_providers.dart';
import '../../strategies/data/strategies_providers.dart';
import '../data/verdict_providers.dart';
import '../domain/verdict_format.dart';
import 'random_entry_chart.dart';

/// Does the strategy have an edge, net of costs? (`/verdict?run=128`, P1-17)
///
/// The ten criteria of D64 one by one, the random entries of D67, the sensitivity and the
/// trials of the family. Everything is computed and decided by the backend, on the profile
/// at constant risk (D77); thresholds are not editable here, on purpose.
class VerdictPage extends ConsumerWidget {
  const VerdictPage({super.key, this.runId});

  /// `?run=`; the latest run that has the test when null.
  final String? runId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final runs = ref.watch(runsProvider);
    return PageFrame(
      children: [
        AsyncView(
          value: runs,
          onRetry: () => ref.invalidate(runsProvider),
          data: (all) {
            final id = runId ?? defaultVerdictRun(all);
            if (id == null) {
              return const Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 16,
                children: [
                  PageHeader(title: 'Verdict'),
                  Text(
                    'Aucun run à juger : le verdict se calcule sur un run terminé, sur '
                    'l\'entraînement seulement et à coûts normaux.',
                  ),
                ],
              );
            }
            return _VerdictView(runId: id, runs: all);
          },
        ),
      ],
    );
  }
}

class _VerdictView extends ConsumerWidget {
  const _VerdictView({required this.runId, required this.runs});

  final String runId;
  final List<RunSummary> runs;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final verdict = ref.watch(runVerdictProvider(runId));
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final candidates = [
      for (final r in runs)
        if (canHaveVerdict(r)) r,
    ];
    final actions = [
      OutlinedButton(
        onPressed: () => context.go('/runs/$runId'),
        child: const Text('Voir les résultats'),
      ),
      PopupMenuButton<String>(
        enabled: candidates.any((r) => r.id != runId),
        tooltip: 'Choisir le run à juger',
        onSelected: (id) => context.go('/verdict?run=$id'),
        itemBuilder: (_) => [
          for (final r in candidates)
            PopupMenuItem(
              value: r.id,
              child: Text(
                '#${r.id} · v${r.strategy.version} · ${Fr.date(r.period.start)} → '
                '${Fr.date(r.period.end)}',
              ),
            ),
        ],
        child: IgnorePointer(
          child: OutlinedButton(
            onPressed: candidates.any((r) => r.id != runId) ? () {} : null,
            child: const Text('Autre run'),
          ),
        ),
      ),
    ];
    final run = runs.where((r) => r.id == runId).firstOrNull;
    // No verdict for this run: say why and keep the picker.
    if (verdict.error case final NotFoundException e) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          PageHeader(title: 'Verdict du run #$runId', actions: actions),
          NoticeBanner(
            info: true,
            child: Text(
              run != null && !canHaveVerdict(run)
                  ? '${e.message}\nLe verdict se calcule sur un run terminé, sur l\'entraînement '
                        'seulement et à coûts normaux.'
                  : '${e.message}\nPour le calculer : noam verdict $runId',
            ),
          ),
        ],
      );
    }
    return AsyncView(
      value: verdict,
      onRetry: () => ref.invalidate(runVerdictProvider(runId)),
      data: (v) => VerdictView(
        verdict: v,
        trials: _trialsOf(
          run?.strategy.family ?? v.strategy.id,
          runs,
          ref.watch(strategyProvider(v.strategy.id)).value?.document,
        ),
        actions: actions,
        illustrative: illustrative,
      ),
    );
  }
}

/// Trials of the family (D62, D72), counted on the runs; the limit is in the strategy file.
typedef _Trials = ({String family, int used, int? max});

_Trials _trialsOf(String family, List<RunSummary> runs, Json? document) => (
  family: family,
  used: runs
      .where((r) => r.strategy.family == family)
      .fold(0, (m, r) => r.familyTrialCount > m ? r.familyTrialCount : m),
  max: ((document?['research'] as Json?)?['max_trials'] as num?)?.toInt(),
);

/// The panels of a verdict, without the choice of the run.
class VerdictView extends StatelessWidget {
  const VerdictView({
    super.key,
    required this.verdict,
    required this.trials,
    this.actions = const [],
    this.illustrative = false,
  });

  final RunVerdict verdict;
  final ({String family, int used, int? max}) trials;
  final List<Widget> actions;
  final bool illustrative;

  @override
  Widget build(BuildContext context) {
    final v = verdict;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        _Header(v: v, trials: trials, actions: actions),
        if (illustrative)
          const NoticeBanner(
            info: true,
            child: Text(
              'Données d\'illustration : ce n\'est pas le verdict de la stratégie. Le vrai se '
              'calcule avec « noam verdict » et se lit sur l\'API locale.',
            ),
          ),
        _OutcomePanel(v: v),
        _CriteriaPanel(v: v),
        ResponsiveRow(
          flex: const [1, 1],
          minWidths: const [460, 460],
          children: [
            _RandomEntryPanel(v: v),
            _SensitivityPanel(v: v),
          ],
        ),
        _TrialsPanel(trials: trials),
      ],
    );
  }
}

String _count(_Trials t) => t.max == null ? '${t.used}' : '${t.used} / ${t.max}';

class _Header extends StatelessWidget {
  const _Header({required this.v, required this.trials, required this.actions});

  final RunVerdict v;
  final _Trials trials;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return PageHeader(
      title: 'Verdict du run #${v.runId}',
      below: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: [
          Text(
            '${v.strategy.name} v${v.strategy.version} · entraînement '
            '${Fr.date(v.period.from)} → ${Fr.date(v.period.to)} · test non joué',
            style: TextStyle(fontSize: 13, color: c.muted),
          ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              NoamChip('Profil ${v.profile.label.toLowerCase()}'),
              NoamChip('Capital ${Fr.usd(v.capital)}'),
              NoamChip('Essais de la famille : ${_count(trials)}'),
            ],
          ),
        ],
      ),
      actions: actions,
    );
  }
}

/// State of a criterion or of the whole verdict: an icon and a word, never a colour alone.
({IconData icon, Color color}) _look(NoamColors c, VerdictStatus o) => switch (o) {
  VerdictStatus.met => (icon: Icons.check_circle_outline, color: c.gain),
  VerdictStatus.notMet => (icon: Icons.cancel_outlined, color: c.loss),
  VerdictStatus.notEvaluated => (icon: Icons.hourglass_empty, color: c.muted),
};

class _OutcomePanel extends StatelessWidget {
  const _OutcomePanel({required this.v});

  final RunVerdict v;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final look = _look(c, v.outcome);
    String labels(bool Function(VerdictCriterion) test) =>
        v.criteria.where(test).map((x) => x.label).join(' ; ');
    final missed = labels((x) => x.status == VerdictStatus.notMet);
    final unknown = labels((x) => x.status == VerdictStatus.notEvaluated);
    final met = v.criteria.where((x) => x.status == VerdictStatus.met).length;
    return Panel(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 14,
        children: [
          Icon(look.icon, color: look.color, size: 32),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 6,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    'Verdict global : ${v.outcome.label.toLowerCase()}',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                Text(
                  '$met critère${met > 1 ? 's' : ''} rempli${met > 1 ? 's' : ''} sur '
                  '${verdictCriteria.length}.',
                ),
                if (missed.isNotEmpty) Text('Non rempli : $missed.'),
                if (unknown.isNotEmpty) Text('Pas encore évalué : $unknown.'),
                Text(
                  'Le verdict est rempli seulement si les dix critères le sont. Les seuils ont été '
                  'fixés avant tout résultat et ne changent pas après coup (D64).',
                  style: TextStyle(fontSize: 12, color: c.muted),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CriteriaPanel extends StatelessWidget {
  const _CriteriaPanel({required this.v});

  final RunVerdict v;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Les dix critères',
      trailing: Text('Nets de coûts', style: TextStyle(fontSize: 12, color: c.muted)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          LayoutBuilder(
            builder: (context, box) => box.maxWidth < 620
                ? _compact(context, c)
                : DataGrid(
                    minWidth: 620,
                    columns: const [
                      GridColumn('N°', flex: 6),
                      GridColumn('Critère', flex: 38),
                      GridColumn('Période', flex: 14),
                      GridColumn('Mesuré', flex: 12, numeric: true),
                      GridColumn('Seuil', flex: 12, numeric: true),
                      GridColumn('État', flex: 18),
                    ],
                    rows: [for (final x in v.criteria) _row(c, x)],
                  ),
          ),
          Text(
            'Intervalle à 95 % de l\'espérance : ${_range(v.byTrade)} '
            '(${Fr.number(v.samples)} rééchantillonnages des trades). Pour information, en tirant '
            'des mois d\'entrée entiers : ${_range(v.byMonth)}.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }

  /// Narrow screens: two lines per criterion, so that the measure, the threshold and the
  /// state are read without scrolling sideways.
  Widget _compact(BuildContext context, NoamColors c) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      for (final (i, x) in v.criteria.indexed)
        Container(
          padding: const EdgeInsets.symmetric(vertical: 9),
          decoration: BoxDecoration(
            border: i == v.criteria.length - 1 ? null : Border(bottom: BorderSide(color: c.line)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 4,
            children: [
              Text(
                '${x.id}. ${x.label}',
                style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
              ),
              Row(
                spacing: 8,
                children: [
                  Expanded(
                    child: Text(
                      '${_value(x)} · seuil ${criterionThreshold(x)}',
                      style: context.mono.copyWith(fontSize: 12, color: c.muted),
                    ),
                  ),
                  _state(c, x),
                ],
              ),
            ],
          ),
        ),
    ],
  );

  static String _range(ExpectancyInterval? i) =>
      i == null ? 'non mesuré' : 'de ${Fr.r(i.low)} à ${Fr.r(i.high)}';

  static String _value(VerdictCriterion x) => switch (x.value) {
    final value? => criterionValue(x.unit, value),
    null => '—',
  };

  static Widget _state(NoamColors c, VerdictCriterion x) {
    final look = _look(c, x.status);
    return Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 6,
      children: [
        Icon(look.icon, size: 16, color: look.color),
        Flexible(child: Text(x.status.label, style: const TextStyle(fontSize: 13))),
      ],
    );
  }

  GridRow _row(NoamColors c, VerdictCriterion x) {
    return GridRow(
      cells: [
        Text('${x.id}', style: TextStyle(color: c.muted)),
        Text(x.label, style: const TextStyle(fontWeight: FontWeight.w500)),
        Text(x.period.label, style: TextStyle(color: c.muted)),
        Text(_value(x)),
        Text(criterionThreshold(x)),
        _state(c, x),
      ],
    );
  }
}

/// A share of the draws: `88 %`, or `99,5 %` when it is not a whole number.
String _share(double ratio) =>
    Fr.percent(ratio, decimals: (ratio * 1000).round() % 10 == 0 ? 0 : 1);

class _RandomEntryPanel extends StatelessWidget {
  const _RandomEntryPanel({required this.v});

  final RunVerdict v;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final r = v.randomOpen;
    final first = v.firstTrigger;
    final share = r.beaten;
    final small = TextStyle(fontSize: 12, color: c.muted);
    final threshold = v.criteria.where((x) => x.key == 'random_entry').firstOrNull;
    return Panel(
      title: 'Entrée au hasard : ${Fr.number(r.draws)} tirages',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            '${share == null ? 'Part des tirages battus : non mesurée.' : 'La stratégie fait mieux que '
                      '${Fr.number((share * r.draws).round())} tirages sur ${Fr.number(r.draws)} '
                      '(${_share(share)}).'}'
            '${threshold == null ? '' : ' Il en faut au moins ${_share(threshold.threshold)}.'}',
          ),
          RandomEntryChart(draws: r, strategyR: v.expectancyR),
          Text(
            'Mêmes titres ACTIONNABLES, même gestion et mêmes coûts. Le jour est tiré au sort dans '
            'une fenêtre de ${v.validSessions} séances, l\'entrée se fait à 09:35 NY et le stop est '
            'à ${Fr.compact(v.stopAtr, maxDecimals: 2)} ATR (D67, graine ${v.seed}).',
            style: small,
          ),
          if (first.beaten case final rank?)
            Text(
              'Pour information, hors critère : en entrant au premier déclenchement du jour tiré, '
              'l\'espérance médiane est de ${Fr.r(first.medianR)} et la stratégie bat ${_share(rank)} des '
              'tirages.',
              style: small,
            ),
        ],
      ),
    );
  }
}

class _SensitivityPanel extends StatelessWidget {
  const _SensitivityPanel({required this.v});

  final RunVerdict v;

  static GridRow _case(NoamColors c, String label, int trades, double? e, double? factor) =>
      GridRow(
        cells: [
          Text(label, style: const TextStyle(fontWeight: FontWeight.w500)),
          Text(Fr.number(trades)),
          Text(e == null ? '—' : Fr.r(e), style: TextStyle(color: e == null ? null : c.signed(e))),
          Text(factor == null ? '—' : Fr.profitFactor(factor)),
        ],
      );

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final small = TextStyle(fontSize: 12, color: c.muted);
    final criterion = v.criteria.where((x) => x.key == 'underwater').firstOrNull;
    final limit = criterion?.threshold;
    final months = criterion?.value;
    final water = v.underwater;
    final removed = v.bestRemovedR.length;
    final total = v.expectancyR * v.trades;
    final bestShare = total <= 0 ? null : v.bestRemovedR.fold(0.0, (s, r) => s + r) / total;
    final repriced = [
      for (final s in v.stress)
        if (s.multiplier != 1)
          if (s.sameTradesR case final e?) '${Fr.r(e)} à ×${Fr.nbsp}${Fr.compact(s.multiplier)}',
    ];
    return Panel(
      title: 'Sensibilité (entraînement)',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          DataGrid(
            minWidth: 300,
            columns: const [
              GridColumn('Cas', flex: 28),
              GridColumn('Trades', flex: 20, numeric: true),
              GridColumn('Espérance', flex: 28, numeric: true),
              GridColumn('PF', flex: 20, numeric: true),
            ],
            rows: [
              for (final s in v.stress)
                _case(
                  c,
                  s.multiplier == 1 ? 'Référence' : 'Coûts ×${Fr.nbsp}${Fr.compact(s.multiplier)}',
                  s.trades,
                  s.expectancyR,
                  s.profitFactor,
                ),
              _case(c, 'Sans top $removed', v.trades - removed, v.withoutBestR, null),
            ],
          ),
          Text(
            [
              'PF : profit factor. Coûts multipliés : le portefeuille est rejoué avec ces coûts.',
              if (repriced.isNotEmpty)
                'Pour information, mêmes trades et coûts recalculés : ${repriced.join(', ')}.',
              'Sans top $removed : sans les $removed meilleurs trades'
                  '${bestShare == null ? '' : ', qui font ${Fr.percent(bestShare, decimals: 0)} du '
                            'résultat total en R'}.',
            ].join(' '),
            style: small,
          ),
          const SizedBox(height: 2),
          const Text(
            'Plus longue période sous l\'eau',
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
          ),
          if (water == null)
            Text('Jamais sous un sommet précédent.', style: small)
          else ...[
            if (months != null && limit != null && limit > 0)
              MeterBar(
                fraction: (months / limit).clamp(0, 1),
                color: criterion?.status == VerdictStatus.notMet ? c.loss : c.accent,
                height: 10,
              ),
            Text(
              [
                if (months != null) criterionValue(CriterionUnit.months, months),
                '${Fr.number(water.days)} jours',
                if (limit != null) '${Fr.compact(limit)} mois au plus',
                water.recovered
                    ? 'du ${Fr.date(water.start)} au ${Fr.date(water.end)}'
                    : 'depuis le ${Fr.date(water.start)}, sommet non retrouvé à la fin de '
                          'l\'entraînement',
              ].join(' · '),
              style: small,
            ),
          ],
        ],
      ),
    );
  }
}

class _TrialsPanel extends StatelessWidget {
  const _TrialsPanel({required this.trials});

  final _Trials trials;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final max = trials.max;
    return Panel(
      title: 'Essais de la famille',
      trailing: Text(_count(trials), style: context.mono.copyWith(fontSize: 13)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          if (max != null && max > 0)
            MeterBar(fraction: (trials.used / max).clamp(0, 1), color: c.accent),
          Text(
            'Chaque run de la famille ${trials.family} qui touche le test compte comme un essai '
            '(D62). Plus il y a d\'essais, plus un bon résultat risque d\'être dû au hasard.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }
}
