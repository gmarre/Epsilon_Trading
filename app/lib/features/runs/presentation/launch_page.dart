import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/settings/settings_store.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/date_input.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../../core/widgets/progress_line.dart';
import '../../strategies/data/strategies_providers.dart';
import '../data/launch_providers.dart';
import '../data/runs_providers.dart';

/// Launch a backtest and follow its progress (`/runs/new`).
///
/// Mock-up: `docs/design/Lancement.dc.html`. The periods follow D62: training is
/// free, a run into the test period counts as a trial of the family, the validation
/// period stays locked unless explicitly unlocked (logged). On the fake API the
/// progress is simulated.
class LaunchPage extends ConsumerWidget {
  const LaunchPage({super.key, this.strategyId, this.costMultiplier});

  /// Preselected by `?strategy=` (from a strategy or a run).
  final String? strategyId;

  /// Preselected by `?costs=2` (« Relancer avec coûts ×2 »).
  final double? costMultiplier;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final strategies = ref.watch(strategiesProvider);
    return PageFrame(
      children: [
        const PageHeader(title: 'Nouveau backtest'),
        AsyncView(
          value: strategies,
          onRetry: () => ref.invalidate(strategiesProvider),
          data: (items) => items.isEmpty
              ? const Text('Aucune stratégie dans strategies/.')
              : _LaunchForm(
                  strategies: items,
                  initialStrategy: items.any((s) => s.id == strategyId)
                      ? strategyId!
                      : items.first.id,
                  initialCosts: costMultiplier,
                ),
        ),
      ],
    );
  }
}

/// Reference capital of the verdict (D76: about 25 000 €), when the file does not give one.
const referenceCapitalUsd = 28000;

/// The commissions of `execution.commission`, in French: IBKR Fixed (D76) or per order (D21).
String commissionLabel(Json? commission) {
  num? n(String key) => commission?[key] as num?;
  String usd(num v) => '${Fr.compact(v)}${Fr.nbsp}\$';
  return switch (commission?['model']) {
    'ibkr_fixed' => [
      'IBKR Fixed : ${usd(n('per_share_usd') ?? 0.005)}/action',
      'min. ${usd(n('min_usd') ?? 1)}',
      if (n('max_pct_of_value') case final max?) 'max. ${Fr.compact(max)}${Fr.nbsp}%',
    ].join(', '),
    'per_order' => '${usd(n('usd') ?? 0)}/ordre',
    _ => 'commission non décrite',
  };
}

/// Key of the EUR/USD rate typed by the user, for display only (D19).
const eurUsdRateKey = 'fx.eur_usd';

class _LaunchForm extends ConsumerStatefulWidget {
  const _LaunchForm({required this.strategies, required this.initialStrategy, this.initialCosts});

  final List<StrategySummary> strategies;
  final String initialStrategy;
  final double? initialCosts;

  @override
  ConsumerState<_LaunchForm> createState() => _LaunchFormState();
}

class _LaunchFormState extends ConsumerState<_LaunchForm> {
  late String _strategyId = widget.initialStrategy;
  late double _costs = const [1.0, 2.0, 3.0].contains(widget.initialCosts)
      ? widget.initialCosts!
      : 1.0;
  EngineMode _engine = EngineMode.fast;
  final _capital = TextEditingController();
  late final _rate = TextEditingController(
    text: ref.read(settingsStoreProvider).read(eurUsdRateKey) ?? '',
  );
  bool _includeTest = true;
  bool _unlockValidation = false;

  /// Periods as edited; null until the strategy's defaults are read. A null date
  /// is one being typed.
  List<DateTime?>? _dates;
  String? _defaultsOf;

  LaunchedRun? _launched;
  String? _error;
  bool _sending = false;

  @override
  void dispose() {
    _capital.dispose();
    _rate.dispose();
    super.dispose();
  }

  /// Takes the capital and periods of the strategy file (`research`); 28 000 USD (D76)
  /// when the file gives no capital.
  void _applyDefaults(StrategyDetail detail) {
    if (_defaultsOf == detail.summary.id) return;
    _defaultsOf = detail.summary.id;
    final research = detail.document['research'] as Json? ?? const {};
    _capital.text = Fr.compact(research['initial_capital_usd'] as num? ?? referenceCapitalUsd);
    final periods = research['periods'] as Json? ?? const {};
    DateTime? d(String period, String bound) =>
        DateInput.parse('${(periods[period] as Json?)?[bound]}');
    _dates = [
      d('train', 'from'),
      d('train', 'to'),
      d('test', 'from'),
      d('test', 'to'),
      d('validation', 'from'),
      d('validation', 'to'),
    ];
  }

  static double? _positive(String text) {
    final v = double.tryParse(text.replaceAll(RegExp(r'[\s  ]'), '').replaceAll(',', '.'));
    return v != null && v > 0 ? v : null;
  }

  double? get _capitalValue => _positive(_capital.text);

  /// The cost profile of the file: commissions, the fees on sales, the slippage.
  static String _costsText(StrategyDetail detail) {
    final execution = detail.document['execution'] as Json? ?? const {};
    final commission = execution['commission'] as Json?;
    final slippage = (execution['slippage'] as Json?)?['model'];
    return [
      commissionLabel(commission),
      if (commission?['model'] == 'ibkr_fixed') ', plus frais SEC et FINRA sur les ventes',
      if (slippage == 'liquidity_tiers') ' ; slippage selon la liquidité',
      if (slippage == 'fixed_bps') ' ; slippage fixe',
    ].join();
  }

  /// Dollars for one euro, as typed; null when empty or invalid.
  double? get _rateValue => _positive(_rate.text);

  /// The capital in euros at the typed rate (D19, display only), or how to get it.
  String _capitalInEuros() {
    final capital = _capitalValue, rate = _rateValue;
    if (capital == null) return '';
    if (rate == null) return 'Saisir le taux EUR/USD pour voir l\'équivalent en euros.';
    return '≈ ${Fr.eur(capital / rate)} au taux saisi (affichage seulement, D19)';
  }

  /// Problems that block the launch, in French.
  List<String> _problems() {
    final out = <String>[];
    if (_capitalValue == null) out.add('Capital initial : un montant positif est requis.');
    final d = _dates;
    if (d == null || d.any((x) => x == null)) {
      out.add('Périodes : toutes les dates sont requises.');
    } else {
      var ok = true;
      for (var i = 0; i < 3; i++) {
        if (d[2 * i]!.isAfter(d[2 * i + 1]!)) ok = false;
        if (i > 0 && !d[2 * i - 1]!.isBefore(d[2 * i]!)) ok = false;
      }
      if (!ok) {
        out.add(
          'Périodes : entraînement, test et validation doivent se suivre sans se chevaucher.',
        );
      }
    }
    return out;
  }

  Future<void> _launch(StrategyDetail detail) async {
    final d = _dates!;
    final research = detail.document['research'] as Json? ?? const {};
    final request = RunRequest(
      strategyId: detail.summary.id,
      strategyVersion: detail.summary.version,
      capital: _capitalValue!,
      costMultiplier: _costs,
      engine: _engine,
      warmupSessions: ((research['periods'] as Json?)?['warmup_sessions'] as num?)?.toInt() ?? 0,
      train: DateRange(d[0]!, d[1]!),
      test: DateRange(d[2]!, d[3]!),
      validation: DateRange(d[4]!, d[5]!),
      includeTest: _includeTest,
      unlockValidation: _unlockValidation,
    );
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      final launched = await ref.read(noamApiProvider).createRun(request);
      if (mounted) setState(() => _launched = launched);
    } on NoamApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final detail = ref.watch(strategyProvider(_strategyId));
    final runs = ref.watch(runsProvider).value;
    return ResponsiveRow(
      flex: const [5, 4],
      minWidths: const [460, 380],
      children: [
        AsyncView(
          value: detail,
          onRetry: () => ref.invalidate(strategyProvider(_strategyId)),
          data: (d) {
            _applyDefaults(d);
            return _form(context, d, runs);
          },
        ),
        if (_launched == null)
          const _NoJob()
        else
          _JobPanel(
            key: ValueKey(_launched!.jobId),
            launched: _launched!,
            onCancel: () => ref.read(noamApiProvider).cancelJob(_launched!.jobId),
          ),
      ],
    );
  }

  Widget _form(BuildContext context, StrategyDetail detail, List<RunSummary>? runs) {
    final c = context.noam;
    final research = detail.document['research'] as Json? ?? const {};
    final maxTrials = (research['max_trials'] as num?)?.toInt();
    final used = runs == null ? null : trialsUsed(runs, _strategyId);
    final warmup = ((research['periods'] as Json?)?['warmup_sessions'] as num?)?.toInt() ?? 0;
    final problems = _problems();
    final running = _launched != null;
    final label = TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: c.text);

    Widget field(String text, Widget input) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 4,
      children: [
        Text(text, style: label),
        input,
      ],
    );

    return Panel(
      title: 'Paramètres du run',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final cols = constraints.maxWidth >= 520 ? 2 : 1;
              final w = (constraints.maxWidth - 14 * (cols - 1)) / cols;
              return Wrap(
                spacing: 14,
                runSpacing: 14,
                children: [
                  SizedBox(
                    width: w,
                    child: field(
                      'Stratégie',
                      DropdownButtonFormField<String>(
                        initialValue: _strategyId,
                        isExpanded: true,
                        items: [
                          for (final s in widget.strategies)
                            DropdownMenuItem(
                              value: s.id,
                              child: Text(
                                '${s.name} v${s.version}',
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                        ],
                        onChanged: running ? null : (v) => setState(() => _strategyId = v!),
                      ),
                    ),
                  ),
                  SizedBox(
                    width: w,
                    child: field(
                      'Capital initial',
                      TextField(
                        key: const ValueKey('capital'),
                        controller: _capital,
                        enabled: !running,
                        textAlign: TextAlign.right,
                        style: context.mono.copyWith(fontSize: 13),
                        decoration: InputDecoration(
                          suffixText: '\$',
                          helperText: _capitalInEuros(),
                          helperMaxLines: 2,
                        ),
                        onChanged: (_) => setState(() {}),
                      ),
                    ),
                  ),
                  SizedBox(
                    width: w,
                    child: field(
                      'Taux EUR/USD (1 € = … \$)',
                      TextField(
                        key: const ValueKey('eur_usd'),
                        controller: _rate,
                        textAlign: TextAlign.right,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        style: context.mono.copyWith(fontSize: 13),
                        decoration: const InputDecoration(hintText: 'ex. 1,12', suffixText: '\$'),
                        onChanged: (v) {
                          ref.read(settingsStoreProvider).write(eurUsdRateKey, v.trim());
                          setState(() {});
                        },
                      ),
                    ),
                  ),
                  SizedBox(
                    width: w,
                    child: field(
                      'Coûts',
                      DropdownButtonFormField<double>(
                        initialValue: _costs,
                        isExpanded: true,
                        items: const [
                          DropdownMenuItem(value: 1.0, child: Text('Standard (×1)')),
                          DropdownMenuItem(value: 2.0, child: Text('Stress ×2')),
                          DropdownMenuItem(value: 3.0, child: Text('Stress ×3')),
                        ],
                        onChanged: running ? null : (v) => setState(() => _costs = v!),
                        decoration: InputDecoration(
                          helperText: _costsText(detail),
                          helperMaxLines: 3,
                        ),
                      ),
                    ),
                  ),
                  SizedBox(
                    width: w,
                    child: field(
                      'Moteur',
                      DropdownButtonFormField<EngineMode>(
                        initialValue: _engine,
                        isExpanded: true,
                        items: [
                          for (final m in EngineMode.values)
                            DropdownMenuItem(value: m, child: Text(m.label)),
                        ],
                        onChanged: running ? null : (v) => setState(() => _engine = v!),
                      ),
                    ),
                  ),
                ],
              );
            },
          ),
          _Periods(
            dates: _dates!,
            warmupSessions: warmup,
            includeTest: _includeTest || _unlockValidation,
            unlockValidation: _unlockValidation,
            enabled: !running,
            onDate: (i, d) => setState(() => _dates![i] = d),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Text('Périodes jouées', style: label),
              SegmentedButton<bool>(
                showSelectedIcon: false,
                segments: const [
                  ButtonSegment(value: false, label: Text('Entraînement seul')),
                  ButtonSegment(value: true, label: Text('Entraînement + test')),
                ],
                selected: {_includeTest || _unlockValidation},
                onSelectionChanged: running || _unlockValidation
                    ? null
                    : (s) => setState(() => _includeTest = s.single),
              ),
              Text(
                (_includeTest || _unlockValidation)
                    ? (used == null || maxTrials == null
                          ? 'Ce run comptera comme un essai de la famille (D62).'
                          : 'Ce run comptera comme l\'essai n° ${used + 1} sur $maxTrials de la '
                                'famille (D62).')
                    : 'Entraînement libre : le compteur d\'essais n\'avance pas.',
                style: TextStyle(fontSize: 12, color: c.muted),
              ),
            ],
          ),
          // Own Material: the panel's background would hide the tile's ink.
          Material(
            type: MaterialType.transparency,
            child: CheckboxListTile(
              value: _unlockValidation,
              onChanged: running ? null : (v) => setState(() => _unlockValidation = v ?? false),
              controlAffinity: ListTileControlAffinity.leading,
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: const Text(
                'Jouer aussi la validation (une seule fois par version, journalisé)',
                style: TextStyle(fontSize: 13),
              ),
            ),
          ),
          if (_unlockValidation)
            const NoticeBanner(
              child: Text(
                'Déverrouillage de la validation (--unlock-validation) : enregistré dans le '
                'journal du run. Ses résultats ne doivent plus servir à régler la stratégie ; '
                'à réserver à la version finale.',
              ),
            ),
          for (final p in problems) NoticeBanner(child: Text(p)),
          if (_error != null) NoticeBanner(child: Text(_error!)),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton(
              onPressed: problems.isEmpty && !_sending && !running ? () => _launch(detail) : null,
              child: Text(running ? 'Run lancé' : 'Lancer le backtest'),
            ),
          ),
        ],
      ),
    );
  }
}

/// The timeline of the periods (warm-up, training, test, validation) and their dates.
class _Periods extends StatelessWidget {
  const _Periods({
    required this.dates,
    required this.warmupSessions,
    required this.includeTest,
    required this.unlockValidation,
    required this.enabled,
    required this.onDate,
  });

  final List<DateTime?> dates;
  final int warmupSessions;
  final bool includeTest;
  final bool unlockValidation;
  final bool enabled;
  final void Function(int index, DateTime? date) onDate;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final rows = [
      ('Entraînement', c.accent, 'réglages autorisés', true),
      ('Test', c.accent.withValues(alpha: 0.55), 'contrôle hors échantillon', includeTest),
      (
        'Validation',
        c.loss,
        unlockValidation ? 'déverrouillée pour ce run' : 'verrouillée',
        unlockValidation,
      ),
    ];
    int days(int i) {
      final from = dates[2 * i], to = dates[2 * i + 1];
      if (from == null || to == null || to.isBefore(from)) return 1;
      return math.max(1, to.difference(from).inDays);
    }

    final warmupDays = (warmupSessions * 365 / 252).round();
    final timeline = Semantics(
      label:
          'Frise des périodes : échauffement de $warmupSessions séances, puis '
          '${rows.map((r) => r.$1.toLowerCase()).join(', ')}',
      child: ExcludeSemantics(
        child: ClipRRect(
          borderRadius: NoamTokens.borderRadius,
          child: SizedBox(
            height: 28,
            child: Row(
              children: [
                if (warmupSessions > 0)
                  Expanded(
                    flex: math.max(1, warmupDays),
                    child: _Segment(color: c.line, text: 'Échauff.', textColor: c.muted),
                  ),
                for (var i = 0; i < rows.length; i++)
                  Expanded(
                    flex: days(i),
                    child: _Segment(
                      color: rows[i].$4 ? rows[i].$2 : rows[i].$2.withValues(alpha: 0.25),
                      text: rows[i].$1,
                      textColor: rows[i].$4 ? c.onAccent : c.muted,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        Text('Découpage des périodes (D62)', style: Theme.of(context).textTheme.titleSmall),
        timeline,
        if (warmupSessions > 0 && dates[0] != null)
          Text(
            'Échauffement : $warmupSessions séances avant le ${Fr.date(dates[0]!)}, non mesurées.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        for (var i = 0; i < rows.length; i++)
          LayoutBuilder(
            builder: (context, constraints) {
              final name = Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 8,
                children: [
                  Container(
                    width: 10,
                    height: 10,
                    decoration: BoxDecoration(color: rows[i].$2, shape: BoxShape.circle),
                  ),
                  Flexible(
                    child: Text(
                      rows[i].$1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                    ),
                  ),
                ],
              );
              final inputs = Row(
                spacing: 8,
                children: [
                  Expanded(
                    child: DateInput(
                      key: ValueKey('period-$i-from'),
                      value: dates[2 * i] ?? DateTime.utc(2018),
                      semanticLabel: '${rows[i].$1} : début',
                      enabled: enabled,
                      onChanged: (d) => onDate(2 * i, d),
                    ),
                  ),
                  Text('→', style: TextStyle(color: c.muted)),
                  Expanded(
                    child: DateInput(
                      key: ValueKey('period-$i-to'),
                      value: dates[2 * i + 1] ?? DateTime.utc(2018),
                      semanticLabel: '${rows[i].$1} : fin',
                      enabled: enabled,
                      onChanged: (d) => onDate(2 * i + 1, d),
                    ),
                  ),
                ],
              );
              final note = Text(rows[i].$3, style: TextStyle(fontSize: 12, color: c.muted));
              if (constraints.maxWidth < 620) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 4,
                  children: [
                    Row(
                      spacing: 8,
                      children: [
                        Expanded(child: name),
                        Flexible(child: note),
                      ],
                    ),
                    inputs,
                  ],
                );
              }
              return Row(
                spacing: 12,
                children: [
                  SizedBox(width: 120, child: name),
                  Expanded(child: inputs),
                  SizedBox(width: 130, child: note),
                ],
              );
            },
          ),
      ],
    );
  }
}

class _Segment extends StatelessWidget {
  const _Segment({required this.color, required this.text, required this.textColor});

  final Color color;
  final String text;
  final Color textColor;

  @override
  Widget build(BuildContext context) => Container(
    color: color,
    margin: const EdgeInsets.only(right: 2),
    alignment: Alignment.center,
    padding: const EdgeInsets.symmetric(horizontal: 4),
    child: Text(
      text,
      maxLines: 1,
      overflow: TextOverflow.clip,
      style: TextStyle(fontSize: 11, color: textColor, fontWeight: FontWeight.w600),
    ),
  );
}

class _NoJob extends StatelessWidget {
  const _NoJob();

  @override
  Widget build(BuildContext context) => Panel(
    title: 'Suivi du run',
    child: Text(
      'La progression du run s\'affiche ici dès son lancement : passes A, B et C, '
      'compteurs, equity partielle et journal.',
      style: TextStyle(fontSize: 13, color: context.noam.muted),
    ),
  );
}

/// The job of a launched run, as `WS /ws/jobs/{id}` reports it.
class _JobPanel extends ConsumerWidget {
  const _JobPanel({super.key, required this.launched, required this.onCancel});

  final LaunchedRun launched;
  final VoidCallback onCancel;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final progress = ref.watch(jobProgressProvider(launched.jobId));
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final p = progress.value;
    final title = switch (p?.status) {
      RunStatus.succeeded => 'Run #${launched.runId} terminé',
      RunStatus.partial => 'Run #${launched.runId} terminé (passes A et B)',
      RunStatus.cancelled => 'Run #${launched.runId} annulé',
      RunStatus.failed => 'Run #${launched.runId} en échec',
      _ => 'Run #${launched.runId} en cours',
    };
    return Semantics(
      label: 'Run en cours',
      container: true,
      child: Panel(
        title: title,
        trailing: illustrative
            ? Text('progression simulée', style: TextStyle(fontSize: 12, color: c.muted))
            : null,
        child: p == null
            ? (progress.hasError
                  ? ErrorNotice(error: progress.error!)
                  : const Center(child: CircularProgressIndicator()))
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 14,
                children: [
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 6,
                    children: [
                      const Text('Progression totale', style: TextStyle(fontSize: 13)),
                      ProgressLine(value: p.progress, remaining: p.remaining),
                    ],
                  ),
                  for (final phase in p.phases)
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 4,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                phase.label,
                                style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                              ),
                            ),
                            Text(
                              phase.state == PhaseState.running
                                  ? Fr.percent(phase.progress, decimals: 0)
                                  : phase.state.label,
                              style: context.mono.copyWith(fontSize: 12, color: c.muted),
                            ),
                          ],
                        ),
                        _Track(value: phase.progress, active: phase.state != PhaseState.waiting),
                        Text(phase.detail, style: TextStyle(fontSize: 12, color: c.muted)),
                      ],
                    ),
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: [
                      for (final (key, label) in const [
                        ('signals', 'Signaux'),
                        ('trades', 'Trades simulés'),
                        ('hard_rule_refusals', 'Refus hard rules'),
                        ('non_executions', 'Non exécutés'),
                      ])
                        _Counter(label: label, value: p.counters[key] ?? 0),
                    ],
                  ),
                  if (p.equity.length > 1)
                    Semantics(
                      label: 'Equity partielle du run en cours',
                      child: SizedBox(
                        height: 70,
                        child: CustomPaint(
                          painter: _Sparkline(p.equity, color: c.accent, base: c.line),
                        ),
                      ),
                    ),
                  Container(
                    constraints: const BoxConstraints(maxHeight: 150),
                    decoration: BoxDecoration(color: c.bg, borderRadius: NoamTokens.borderRadius),
                    padding: const EdgeInsets.all(10),
                    child: SingleChildScrollView(
                      reverse: true,
                      child: Text(
                        p.log.join('\n'),
                        style: context.mono.copyWith(fontSize: 11, color: c.muted, height: 1.5),
                      ),
                    ),
                  ),
                  if (p.status == RunStatus.succeeded && illustrative)
                    const NoticeBanner(
                      info: true,
                      child: Text(
                        'Progression simulée : l\'API factice ne calcule pas de résultats. Les '
                        'écrans de résultats se lisent sur un run d\'illustration.',
                      ),
                    ),
                  Wrap(
                    spacing: 10,
                    runSpacing: 10,
                    children: [
                      if (!p.finished) ...[
                        const Tooltip(
                          message: 'Pas de pause côté backend : annuler puis relancer',
                          child: OutlinedButton(onPressed: null, child: Text('Mettre en pause')),
                        ),
                        OutlinedButton(
                          style: OutlinedButton.styleFrom(
                            foregroundColor: c.loss,
                            side: BorderSide(color: c.loss),
                          ),
                          onPressed: onCancel,
                          child: const Text('Annuler le run'),
                        ),
                      ] else if (p.status == RunStatus.partial)
                        FilledButton(
                          onPressed: () => context.go('/runs/${launched.runId}'),
                          child: const Text('Voir le run'),
                        )
                      else if (p.status == RunStatus.succeeded)
                        FilledButton(
                          onPressed: () =>
                              context.go(illustrative ? '/runs/128' : '/runs/${launched.runId}'),
                          child: Text(
                            illustrative
                                ? 'Voir un run d\'illustration (#128)'
                                : 'Voir les résultats',
                          ),
                        ),
                    ],
                  ),
                ],
              ),
      ),
    );
  }
}

class _Track extends StatelessWidget {
  const _Track({required this.value, required this.active});

  final double value;
  final bool active;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return ClipRRect(
      borderRadius: BorderRadius.circular(4),
      child: LinearProgressIndicator(
        value: value,
        minHeight: 8,
        color: active ? c.accent : c.muted,
        backgroundColor: c.chip,
      ),
    );
  }
}

class _Counter extends StatelessWidget {
  const _Counter({required this.label, required this.value});

  final String label;
  final int value;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Container(
      constraints: const BoxConstraints(minWidth: 120),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        border: Border.all(color: c.line),
        borderRadius: NoamTokens.borderRadius,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 2,
        children: [
          Text(label, style: TextStyle(fontSize: 12, color: c.muted)),
          Text(
            Fr.number(value),
            style: context.mono.copyWith(fontSize: 18, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }
}

/// Line of the partial equity, with the starting level as a thin baseline.
class _Sparkline extends CustomPainter {
  _Sparkline(this.values, {required this.color, required this.base});

  final List<double> values;
  final Color color;
  final Color base;

  @override
  void paint(Canvas canvas, Size size) {
    final lo = values.reduce(math.min), hi = values.reduce(math.max);
    final span = hi - lo == 0 ? 1 : hi - lo;
    Offset at(int i, double v) =>
        Offset(size.width * i / 59, size.height - 4 - (size.height - 8) * (v - lo) / span);
    final y0 = at(0, values.first).dy;
    canvas.drawLine(Offset(0, y0), Offset(size.width, y0), Paint()..color = base);
    final path = Path()..moveTo(0, y0);
    for (var i = 0; i < values.length; i++) {
      final o = at(i, values[i]);
      path.lineTo(o.dx, o.dy);
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2,
    );
  }

  @override
  bool shouldRepaint(_Sparkline old) => old.values.length != values.length || old.color != color;
}
