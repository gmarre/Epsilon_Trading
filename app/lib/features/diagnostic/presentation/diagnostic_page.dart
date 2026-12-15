import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/charts/chart_style.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../../core/widgets/progress_line.dart';
import '../../runs/data/launch_providers.dart';
import '../../runs/data/runs_providers.dart';
import '../data/diagnostic_providers.dart';

/// Guards of D65, as the motifs of a refused proposal phrase them.
const minTrades = 30;
const minSameSignYears = 4;

/// What went wrong in a run, on the training period only (`/diagnostic?run=125`, P1-18).
///
/// Mock-up: `docs/design/Diagnostic.dc.html`, decision D65. Losses by way out, MAE and
/// MFE, simple conditions at the entry with the guards against overfitting, phantom
/// trades, neighbourhood of the tunable parameters. A proposal is a single change that
/// becomes a variant of the same family, played on the test and counted as a trial.
class DiagnosticPage extends ConsumerWidget {
  const DiagnosticPage({super.key, this.runId});

  /// `?run=`; the latest training run when null.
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
            final id = runId ?? defaultDiagnosedRun(all);
            if (id == null) {
              return const _Empty(
                'Aucun run terminé à diagnostiquer. Lancez d\'abord un backtest sur '
                'l\'entraînement.',
              );
            }
            return _DiagnosticView(runId: id, runs: all);
          },
        ),
      ],
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 16,
    children: [
      const PageHeader(title: 'Diagnostic'),
      Text(text),
    ],
  );
}

class _DiagnosticView extends ConsumerStatefulWidget {
  const _DiagnosticView({required this.runId, required this.runs});

  final String runId;
  final List<RunSummary> runs;

  @override
  ConsumerState<_DiagnosticView> createState() => _DiagnosticViewState();
}

class _DiagnosticViewState extends ConsumerState<_DiagnosticView> {
  final _selected = <String>{};
  LaunchedVariants? _launched;
  String? _launchError;
  bool _launching = false;

  @override
  void didUpdateWidget(covariant _DiagnosticView old) {
    super.didUpdateWidget(old);
    if (old.runId != widget.runId) {
      _selected.clear();
      _launched = null;
      _launchError = null;
    }
  }

  void _toggle(String proposalId) => setState(() {
    if (!_selected.remove(proposalId)) _selected.add(proposalId);
  });

  Future<void> _launch(RunDiagnostic d) async {
    final ids = [
      for (final p in d.proposals)
        if (_selected.contains(p.id)) p.id,
    ];
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(
          ids.length == 1
              ? 'Lancer 1 variante sur le test ?'
              : 'Lancer ${ids.length} variantes sur le test ?',
        ),
        content: Text(
          'Chaque proposition devient une stratégie de la famille ${d.trials.family}, '
          'avec une seule modification, puis un run sur le test. Chaque run compte comme un '
          'essai : ${d.trials.used} → ${d.trials.used + ids.length} sur ${d.trials.max}.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Annuler')),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Créer et lancer'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      _launching = true;
      _launchError = null;
    });
    try {
      final launched = await ref.read(noamApiProvider).launchDiagnosticVariants(d.runId, ids);
      if (!mounted) return;
      setState(() {
        _launched = launched;
        _selected.clear();
      });
    } on NoamApiException catch (e) {
      if (mounted) setState(() => _launchError = e.message);
    } finally {
      if (mounted) setState(() => _launching = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final diagnostic = ref.watch(runDiagnosticProvider(widget.runId));
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final candidates = [
      for (final r in widget.runs)
        if (r.status == RunStatus.succeeded) r,
    ];
    final picker = PopupMenuButton<String>(
      enabled: candidates.length > 1,
      tooltip: 'Choisir le run à diagnostiquer',
      onSelected: (id) => context.go('/diagnostic?run=$id'),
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
          onPressed: candidates.length > 1 ? () {} : null,
          child: const Text('Autre run'),
        ),
      ),
    );
    // No diagnostic for this run, or not served yet: say so and keep the picker.
    if (diagnostic.error case final NoamApiException e
        when e is NotFoundException || e is NotServedException) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          PageHeader(title: 'Diagnostic du run #${widget.runId}', actions: [picker]),
          NoticeBanner(info: true, child: Text(e.message)),
        ],
      );
    }
    return AsyncView(
      value: diagnostic,
      onRetry: () => ref.invalidate(runDiagnosticProvider(widget.runId)),
      data: (d) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          _Header(d: d, actions: [picker]),
          if (illustrative)
            const NoticeBanner(
              info: true,
              child: Text(
                'Données d\'illustration : les calculs du diagnostic arrivent après le premier '
                'verdict (P1-17). Le contrat de l\'API est décrit dans '
                'assets/fixtures/README.md.',
              ),
            ),
          ResponsiveRow(
            flex: const [3, 2],
            minWidths: const [520, 360],
            children: [
              _LossesPanel(d: d),
              _ExcursionsPanel(d: d),
            ],
          ),
          _ConditionsPanel(d: d, selected: _selected, onToggle: _toggle),
          _PhantomsPanel(d: d, selected: _selected, onToggle: _toggle),
          ResponsiveRow(
            flex: const [3, 2],
            minWidths: const [520, 360],
            children: [
              _NeighbourhoodPanel(d: d, selected: _selected, onToggle: _toggle),
              _ProposalsPanel(
                d: d,
                selected: _selected,
                launched: _launched,
                error: _launchError,
                launching: _launching,
                onToggle: _toggle,
                onLaunch: () => _launch(d),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.d, required this.actions});

  final RunDiagnostic d;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return PageHeader(
      title: 'Diagnostic du run #${d.runId}',
      below: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: [
          Text(
            '${d.strategy.name} v${d.strategy.version} · entraînement '
            '${Fr.date(d.period.from)} → ${Fr.date(d.period.to)} · '
            '${Fr.number(d.trades)} trades · espérance ${Fr.r(d.expectancyR)}',
            style: TextStyle(fontSize: 13, color: c.muted),
          ),
          NoamChip(
            'Analyse sur l\'entraînement uniquement · le test et la validation ne sont jamais '
            'lus ici',
            color: c.accent,
            icon: Icons.lock_outline,
          ),
        ],
      ),
      actions: actions,
    );
  }
}

/// A result in R coloured by its sign.
class _R extends StatelessWidget {
  const _R(this.value);

  final double value;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Text(
      Fr.number(value, decimals: 2, signed: true),
      textAlign: TextAlign.right,
      style: TextStyle(color: value < 0 ? c.loss : (value > 0 ? c.gain : c.text)),
    );
  }
}

Widget _num(String text) => Text(text, textAlign: TextAlign.right);

Widget _label(BuildContext context, String label, [String? detail]) {
  final c = context.noam;
  return Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    mainAxisSize: MainAxisSize.min,
    spacing: 2,
    children: [
      Text(label, style: const TextStyle(fontWeight: FontWeight.w500)),
      if (detail != null) Text(detail, style: TextStyle(fontSize: 12, color: c.muted)),
    ],
  );
}

/// Why a proposal is not made, from the guards of D65.
String refusalText(Refusal r, {required int trades, required int sameSign, required int years}) =>
    switch (r) {
      Refusal.minTrades => 'Trop peu de trades ($trades, minimum $minTrades)',
      Refusal.sameSignYears =>
        'Instable : même signe $sameSign années sur $years (minimum $minSameSignYears sur 5)',
      Refusal.explanation => 'Pas d\'explication de trading écrite',
      Refusal.hardRule => 'Hard rule : mesurée, jamais assouplie ici',
    };

String readingText(PhantomReading r) => switch (r) {
  PhantomReading.tooStrict => 'Critère peut-être trop sévère',
  PhantomReading.useful => 'Critère utile : il écarte de moins bons trades',
  PhantomReading.unclear => 'Pas de conclusion',
  PhantomReading.hardRuleCost => 'Coût de la hard rule, mesuré',
  PhantomReading.hardRuleProtects => 'La hard rule protège',
};

/// The button that adds a proposal to the list to launch, or takes it out.
class _ProposeButton extends StatelessWidget {
  const _ProposeButton({
    required this.proposal,
    required this.selected,
    required this.onToggle,
    this.label = 'Proposer une variante',
  });

  final DiagnosticProposal proposal;
  final bool selected;
  final VoidCallback onToggle;
  final String label;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Semantics(
        toggled: selected,
        child: OutlinedButton.icon(
          onPressed: onToggle,
          icon: Icon(selected ? Icons.check : Icons.add, size: 16),
          label: Text(selected ? 'Proposée' : label),
        ),
      ),
    );
  }
}

class _LossesPanel extends StatelessWidget {
  const _LossesPanel({required this.d});

  final RunDiagnostic d;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: '1. Comment on perd',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            '${Fr.number(d.losingTrades)} pertes, classées selon leur façon de sortir',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          DataGrid(
            minWidth: 480,
            columns: const [
              GridColumn('Type de perte', flex: 5),
              GridColumn('Trades', flex: 2, numeric: true),
              GridColumn('Part des pertes', flex: 2, numeric: true),
              GridColumn('R moyen', flex: 2, numeric: true),
            ],
            rows: [
              for (final k in d.lossKinds)
                GridRow(
                  cells: [
                    _label(context, k.label),
                    _num(Fr.number(k.trades)),
                    _num(Fr.percent(k.share, decimals: 0)),
                    _R(k.avgR),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }
}

double _median(List<double> xs) {
  if (xs.isEmpty) return 0;
  final s = [...xs]..sort();
  final m = s.length ~/ 2;
  return s.length.isOdd ? s[m] : (s[m - 1] + s[m]) / 2;
}

class _ExcursionsPanel extends StatefulWidget {
  const _ExcursionsPanel({required this.d});

  final RunDiagnostic d;

  @override
  State<_ExcursionsPanel> createState() => _ExcursionsPanelState();
}

class _ExcursionsPanelState extends State<_ExcursionsPanel> {
  bool _losers = true;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final d = widget.d;
    final threshold = d.excursionThresholdR;
    final shown = [
      for (final e in d.excursions)
        if (e.isLoss == _losers) e,
    ];
    final losers = d.excursions.where((e) => e.isLoss).toList();
    final winners = d.excursions.where((e) => !e.isLoss).toList();
    final above = losers.where((e) => e.mfeR >= threshold).length;
    final thresholdText = Fr.r(threshold, decimals: 0);
    return Panel(
      title: 'MAE et MFE',
      trailing: SegmentedButton<bool>(
        showSelectedIcon: false,
        segments: const [
          ButtonSegment(value: true, label: Text('Perdants')),
          ButtonSegment(value: false, label: Text('Gagnants')),
        ],
        selected: {_losers},
        onSelectionChanged: (s) => setState(() => _losers = s.single),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Pire point (MAE) et meilleur point (MFE) de chaque trade, en R',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          Semantics(
            label:
                'Nuage de points des ${_losers ? 'perdants' : 'gagnants'} : MAE en abscisse, '
                'MFE en ordonnée',
            child: SizedBox(
              height: 200,
              child: SfCartesianChart(
                plotAreaBorderWidth: 0,
                margin: EdgeInsets.zero,
                primaryXAxis: NumericAxis(
                  axisLine: AxisLine(color: c.line),
                  majorTickLines: const MajorTickLines(size: 0),
                  majorGridLines: const MajorGridLines(width: 0),
                  labelStyle: ChartStyle.labels(c),
                  title: AxisTitle(text: 'MAE (R)', textStyle: ChartStyle.labels(c)),
                  axisLabelFormatter: (a) =>
                      ChartAxisLabel(Fr.compact(a.value, maxDecimals: 1), ChartStyle.labels(c)),
                ),
                primaryYAxis: ChartStyle.valueAxis(
                  c,
                  minimum: 0,
                  plotBands: [
                    PlotBand(
                      start: threshold,
                      end: threshold,
                      borderWidth: 1,
                      borderColor: c.muted,
                      dashArray: const [4, 4],
                      text: 'MFE $thresholdText',
                      textStyle: ChartStyle.labels(c),
                      horizontalTextAlignment: TextAnchor.end,
                      verticalTextAlignment: TextAnchor.end,
                    ),
                  ],
                ),
                series: [
                  ScatterSeries<Excursion, double>(
                    dataSource: shown,
                    xValueMapper: (e, _) => e.maeR,
                    yValueMapper: (e, _) => e.mfeR,
                    pointColorMapper: (e, _) =>
                        e.isLoss && e.mfeR >= threshold ? c.loss : (e.isLoss ? c.muted : c.gain),
                    markerSettings: const MarkerSettings(width: 6, height: 6),
                    animationDuration: 0,
                  ),
                ],
              ),
            ),
          ),
          Text.rich(
            TextSpan(
              children: [
                TextSpan(text: '${Fr.number(above)} perdants sur ${Fr.number(losers.length)} '),
                const TextSpan(text: 'étaient montés au-delà de '),
                TextSpan(
                  text: thresholdText,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const TextSpan(text: ' avant de finir stoppés.'),
              ],
            ),
          ),
          Text(
            'Médianes · perdants : MAE ${Fr.r(_median([for (final e in losers) e.maeR]))}, '
            'MFE ${Fr.r(_median([for (final e in losers) e.mfeR]))} · gagnants : MAE '
            '${Fr.r(_median([for (final e in winners) e.maeR]))}, MFE '
            '${Fr.r(_median([for (final e in winners) e.mfeR]))}',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }
}

class _ConditionsPanel extends StatelessWidget {
  const _ConditionsPanel({required this.d, required this.selected, required this.onToggle});

  final RunDiagnostic d;
  final Set<String> selected;
  final void Function(String proposalId) onToggle;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final k = d.conditions;
    return Panel(
      title: '2. Conditions qui reviennent dans les pertes',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Catalogue des conditions v${k.catalogVersion} : ${Fr.number(k.tested)} conditions '
            'simples testées · par pur hasard, environ '
            '${Fr.compact(k.expectedByChance, maxDecimals: 1)} sembleraient significatives '
            '(test par permutation, ${Fr.number(k.permutations)} tirages, seuil '
            '${Fr.compact(k.alpha)})',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          Text(
            'Proposée seulement si : au moins $minTrades trades, même signe au moins '
            '$minSameSignYears années sur 5, explication de trading écrite. Une seule condition '
            'par proposition, sans combinaison.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          DataGrid(
            minWidth: 900,
            columns: const [
              GridColumn('Condition à l\'entrée', flex: 7),
              GridColumn('Trades', flex: 2, numeric: true),
              GridColumn('Espérance avec', flex: 2, numeric: true),
              GridColumn('Espérance sans', flex: 2, numeric: true),
              GridColumn('Années de même signe', flex: 2, numeric: true),
              GridColumn('p', flex: 1, numeric: true),
              GridColumn('Lecture', flex: 5),
            ],
            rows: [
              for (final item in k.items)
                GridRow(
                  cells: [
                    _label(context, item.label, item.explanation),
                    _num(Fr.number(item.trades)),
                    _R(item.expectancyWithR),
                    _R(item.expectancyWithoutR),
                    _num('${item.yearsSameSign} / ${item.years}'),
                    _num(Fr.number(item.pValue, decimals: 3)),
                    _verdict(
                      context,
                      proposal: d.proposal(item.proposalId),
                      refusals: [
                        for (final r in item.refused)
                          refusalText(
                            r,
                            trades: item.trades,
                            sameSign: item.yearsSameSign,
                            years: item.years,
                          ),
                      ],
                    ),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _verdict(
    BuildContext context, {
    required DiagnosticProposal? proposal,
    required List<String> refusals,
  }) {
    if (proposal != null) {
      return _ProposeButton(
        proposal: proposal,
        selected: selected.contains(proposal.id),
        onToggle: () => onToggle(proposal.id),
      );
    }
    return Text(
      refusals.isEmpty ? 'Pas de proposition' : refusals.join(' · '),
      style: TextStyle(fontSize: 12, color: context.noam.muted),
    );
  }
}

class _PhantomsPanel extends StatelessWidget {
  const _PhantomsPanel({required this.d, required this.selected, required this.onToggle});

  final RunDiagnostic d;
  final Set<String> selected;
  final void Function(String proposalId) onToggle;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: '3. Trades manqués : ce qu\'ont fait les signaux écartés',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Trades fantômes : même entrée et même gestion, sur les signaux écartés par un seul '
            'critère ou par une hard rule. Trades retenus : ${Fr.number(d.keptTrades)}, '
            'espérance ${Fr.r(d.keptExpectancyR)}. Les hard rules sont mesurées, jamais '
            'assouplies depuis cet écran.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          DataGrid(
            minWidth: 860,
            columns: const [
              GridColumn('Écartés par', flex: 6),
              GridColumn('Fantômes', flex: 2, numeric: true),
              GridColumn('Espérance', flex: 2, numeric: true),
              GridColumn('vs retenus', flex: 2, numeric: true),
              GridColumn('Années de même signe', flex: 2, numeric: true),
              GridColumn('Lecture', flex: 6),
            ],
            rows: [
              for (final p in d.phantoms)
                GridRow(
                  cells: [
                    _label(
                      context,
                      p.label,
                      p.kind == PhantomKind.hardRule ? 'hard rule' : 'critère de la stratégie',
                    ),
                    _num(Fr.number(p.phantoms)),
                    _R(p.expectancyR),
                    _R(p.deltaR),
                    _num('${p.yearsSameSign} / ${p.years}'),
                    _reading(context, p),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _reading(BuildContext context, PhantomGroup p) {
    final proposal = d.proposal(p.proposalId);
    if (proposal != null && p.kind == PhantomKind.criterion) {
      return _ProposeButton(
        proposal: proposal,
        selected: selected.contains(proposal.id),
        onToggle: () => onToggle(proposal.id),
        label: '${readingText(p.reading)} : variante',
      );
    }
    final motifs = [
      for (final r in p.refused)
        if (r != Refusal.hardRule)
          refusalText(r, trades: p.phantoms, sameSign: p.yearsSameSign, years: p.years),
    ];
    final hard = p.kind == PhantomKind.hardRule ? ' ; jamais assouplie ici' : '';
    return Text(
      [readingText(p.reading) + hard, ...motifs].join(' · '),
      style: TextStyle(fontSize: 12, color: context.noam.muted),
    );
  }
}

/// Range of the expectancy and of the trade count over the settings one step away from
/// the current one, on a single parameter.
({double minR, double maxR, double minTrades, double maxTrades})? neighbourSpread(NeighbourGrid g) {
  final here = g.cell(g.current);
  if (here == null) return null;
  final around = <NeighbourCell>[];
  for (var a = 0; a < g.axes.length; a++) {
    for (final step in const [-1, 1]) {
      final index = [...g.current];
      index[a] += step;
      final cell = g.cell(index);
      if (cell != null) around.add(cell);
    }
  }
  if (around.isEmpty) return null;
  final dr = [for (final x in around) x.expectancyR - here.expectancyR];
  final dt = [for (final x in around) x.trades / here.trades - 1];
  return (
    minR: dr.reduce((a, b) => a < b ? a : b),
    maxR: dr.reduce((a, b) => a > b ? a : b),
    minTrades: dt.reduce((a, b) => a < b ? a : b),
    maxTrades: dt.reduce((a, b) => a > b ? a : b),
  );
}

class _NeighbourhoodPanel extends StatelessWidget {
  const _NeighbourhoodPanel({required this.d, required this.selected, required this.onToggle});

  final RunDiagnostic d;
  final Set<String> selected;
  final void Function(String proposalId) onToggle;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: '4. Voisinage des réglages',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Espérance (R) et nombre de trades autour du réglage actuel (encadré), paramètres '
            'déclarés réglables (research.tunable) seulement',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          if (d.neighbourhood.isEmpty)
            const Text(
              'Aucun paramètre déclaré réglable (research.tunable est vide) : pas de voisinage '
              'à mesurer.',
            ),
          for (final g in d.neighbourhood) ...[_grid(context, g), _spread(g)],
        ],
      ),
    );
  }

  Widget _spread(NeighbourGrid g) {
    final s = neighbourSpread(g);
    if (s == null) return const SizedBox.shrink();
    return Text(
      'Un cran autour du réglage actuel, l\'espérance varie de ${Fr.r(s.minR)} à '
      '${Fr.r(s.maxR)} et le nombre de trades de ${Fr.percent(s.minTrades, decimals: 0, signed: true)} '
      'à ${Fr.percent(s.maxTrades, decimals: 0, signed: true)}.',
      style: const TextStyle(fontSize: 13),
    );
  }

  Widget _grid(BuildContext context, NeighbourGrid g) {
    final c = context.noam;
    final rows = g.axes.first;
    final cols = g.axes.length > 1 ? g.axes[1] : null;
    Widget cell(List<int> index) {
      final x = g.cell(index);
      if (x == null) return _num('—');
      final current = sameCellIndex(index, g.current);
      final proposal = d.proposal(x.proposalId);
      final on = proposal != null && selected.contains(proposal.id);
      final text = Text(
        '${Fr.number(x.expectancyR, decimals: 2, signed: true)} · ${Fr.number(x.trades)}',
        textAlign: TextAlign.right,
      );
      final boxed = Container(
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(4),
          color: on ? c.chip : null,
          border: current
              ? Border.all(color: c.accent, width: 2)
              : (proposal != null ? Border.all(color: c.line) : null),
        ),
        child: Align(alignment: Alignment.centerRight, child: text),
      );
      if (proposal == null) {
        return Semantics(label: current ? 'réglage actuel' : null, child: boxed);
      }
      return Semantics(
        button: true,
        toggled: on,
        label: 'Proposition : ${proposal.label}',
        child: InkWell(onTap: () => onToggle(proposal.id), child: boxed),
      );
    }

    return DataGrid(
      minWidth: 420,
      columns: [
        GridColumn(cols == null ? rows.label : '${rows.label} ↓ · ${cols.label} →', flex: 3),
        if (cols == null)
          const GridColumn('Espérance · trades', flex: 2, numeric: true)
        else
          for (final v in cols.values) GridColumn(v, flex: 2, numeric: true),
      ],
      rows: [
        for (var i = 0; i < rows.values.length; i++)
          GridRow(
            cells: [
              _label(context, rows.values[i]),
              if (cols == null)
                cell([i])
              else
                for (var j = 0; j < cols.values.length; j++) cell([i, j]),
            ],
          ),
      ],
    );
  }
}

class _ProposalsPanel extends ConsumerWidget {
  const _ProposalsPanel({
    required this.d,
    required this.selected,
    required this.launched,
    required this.error,
    required this.launching,
    required this.onToggle,
    required this.onLaunch,
  });

  final RunDiagnostic d;
  final Set<String> selected;
  final LaunchedVariants? launched;
  final String? error;
  final bool launching;
  final void Function(String proposalId) onToggle;
  final VoidCallback onLaunch;

  static const _sources = {
    'conditions': 'section 2',
    'phantoms': 'section 3',
    'neighbourhood': 'section 4',
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final trials = launched?.trials ?? d.trials;
    final n = selected.length;
    final over = trials.used + n > trials.max;
    final mono = TextStyle(
      fontFamily: NoamTokens.monoFamily,
      fontFamilyFallback: NoamTokens.monoFallback,
      fontSize: 11,
      color: c.muted,
    );
    return Panel(
      title: 'Propositions à valider',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Chaque proposition devient une variante distincte de la famille ${trials.family} '
            '(une seule modification, sans combinaison). Elle n\'est retenue qu\'après un run '
            'sur le test, compté comme un essai.',
            style: TextStyle(fontSize: 13, color: c.muted),
          ),
          if (d.proposals.isEmpty) const Text('Aucune proposition ne passe les garde-fous.'),
          for (final p in d.proposals)
            // its own Material: the panel's background would hide the ink (ListTile)
            Material(
              type: MaterialType.transparency,
              child: CheckboxListTile(
                value: selected.contains(p.id),
                onChanged: (_) => onToggle(p.id),
                controlAffinity: ListTileControlAffinity.leading,
                contentPadding: EdgeInsets.zero,
                dense: true,
                title: Text(
                  '${p.label} (${[for (final s in p.sources) _sources[s] ?? s].join(', ')})',
                ),
                subtitle: Text(
                  [
                    p.change.path,
                    if (p.change.from == null)
                      'ajout : ${p.change.to}'
                    else if (p.change.to == null)
                      'retrait : ${p.change.from}'
                    else
                      '${p.change.from} → ${p.change.to}',
                  ].join('\n'),
                  style: mono,
                ),
              ),
            ),
          Text(
            'Essais de la famille : ${trials.used} / ${trials.max}'
            '${n > 0 ? ' · après ce lancement : ${trials.used + n} / ${trials.max}' : ''}',
            style: TextStyle(color: over ? c.loss : c.muted),
          ),
          if (over)
            Text(
              'Budget d\'essais dépassé : retirez des propositions.',
              style: TextStyle(color: c.loss),
            ),
          FilledButton(
            onPressed: n == 0 || over || launching ? null : onLaunch,
            child: Text(
              n <= 1
                  ? 'Créer la variante et la lancer sur le test'
                  : 'Créer les $n variantes et les lancer sur le test',
            ),
          ),
          if (error != null) NoticeBanner(child: Text(error!)),
          if (launched != null) ...[
            Text('Variantes lancées', style: Theme.of(context).textTheme.titleSmall),
            for (final v in launched!.variants) _LaunchedVariantRow(variant: v, d: d),
          ],
        ],
      ),
    );
  }
}

class _LaunchedVariantRow extends ConsumerWidget {
  const _LaunchedVariantRow({required this.variant, required this.d});

  final LaunchedVariant variant;
  final RunDiagnostic d;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final progress = ref.watch(jobProgressProvider(variant.jobId));
    final p = progress.value;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 4,
      children: [
        Text(
          '${d.proposal(variant.proposalId)?.label ?? variant.proposalId} · '
          '${variant.strategyId} · run #${variant.runId}',
        ),
        if (p != null && (p.status == RunStatus.running || p.status == RunStatus.queued))
          ProgressLine(value: p.progress, remaining: p.remaining)
        else
          Text(
            p == null ? 'en file d\'attente' : p.status.label,
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        TextButton(
          onPressed: () => context.go('/runs/${variant.runId}'),
          child: const Text('Voir le run'),
        ),
      ],
    );
  }
}
