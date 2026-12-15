import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/kpi.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../runs/data/runs_providers.dart';
import '../../runs/presentation/widgets/run_picker.dart';
import '../data/regime_providers.dart';
import '../domain/regime_stats.dart';
import 'regime_charts.dart';

/// The market regime over a run (`/regime?run=128`, ADR 0103): what the situational awareness
/// allowed each session, why, and the sizes the entries took.
class RegimePage extends ConsumerWidget {
  const RegimePage({super.key, this.runId});

  /// `?run=`; the latest succeeded run when null.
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
            final id = runId ?? defaultRegimeRun(all);
            if (id == null) {
              return const Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 16,
                children: [
                  PageHeader(title: 'Régime de marché'),
                  Text('Aucun run terminé : le régime se lit sur les séances d\'un run.'),
                ],
              );
            }
            // Another run starts again on its whole period.
            return _RegimeView(key: ValueKey(id), runId: id, runs: all);
          },
        ),
      ],
    );
  }
}

class _RegimeView extends ConsumerStatefulWidget {
  const _RegimeView({super.key, required this.runId, required this.runs});

  final String runId;
  final List<RunSummary> runs;

  @override
  ConsumerState<_RegimeView> createState() => _RegimeViewState();
}

class _RegimeViewState extends ConsumerState<_RegimeView> {
  int? _year;

  @override
  Widget build(BuildContext context) {
    final id = widget.runId;
    final regime = ref.watch(runRegimeProvider(id));
    final run = widget.runs.where((r) => r.id == id).firstOrNull;
    final header = PageHeader(
      title: 'Régime de marché du run #$id',
      below: run == null
          ? null
          : Text(
              '${run.strategy.name} v${run.strategy.version} · ${Fr.date(run.period.start)} → '
              '${Fr.date(run.period.end)}',
              style: TextStyle(fontSize: 13, color: context.noam.muted),
            ),
      actions: [
        OutlinedButton(
          onPressed: () => context.go('/runs/$id'),
          child: const Text('Voir les résultats'),
        ),
        RunPicker(
          runs: [
            for (final r in widget.runs)
              if (r.status == RunStatus.succeeded) r,
          ],
          runId: id,
          tooltip: 'Choisir le run',
          onSelected: (id) => context.go('/regime?run=$id'),
        ),
      ],
    );
    // No regime for this run, or not served yet: say so and keep the picker.
    final notice = switch (regime.error) {
      final NoamApiException e when e is NotFoundException || e is NotServedException => e.message,
      _ => regime.value?.points.isEmpty ?? false ? 'Aucune séance dans le régime de ce run.' : null,
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        header,
        if (notice != null)
          NoticeBanner(info: true, child: Text(notice))
        else
          AsyncView(
            value: regime,
            onRetry: () => ref.invalidate(runRegimeProvider(id)),
            data: _content,
          ),
      ],
    );
  }

  Widget _content(RunRegime regime) {
    final years = regimeByYear(regime);
    final summary = years[_year] ?? RegimeSummary(regime, regime.points);
    final reference = ref.watch(runDetailProvider(widget.runId)).value?.reference;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        if (ref.watch(noamApiProvider).isIllustrative)
          const NoticeBanner(
            info: true,
            child: Text(
              'Données d\'illustration : SPY, VIX et participation sont simulés. Ce n\'est pas '
              'le marché réel.',
            ),
          ),
        if (years.length > 1)
          Align(
            alignment: Alignment.centerLeft,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: SegmentedButton<int?>(
                showSelectedIcon: false,
                segments: [
                  const ButtonSegment(value: null, label: Text('Tout')),
                  for (final y in years.keys) ButtonSegment(value: y, label: Text('$y')),
                ],
                selected: {_year},
                onSelectionChanged: (s) => setState(() => _year = s.single),
              ),
            ),
          ),
        _Kpis(regime: regime, summary: summary),
        Panel(
          title: 'Le régime dans le temps',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 14,
            children: [
              Text(
                'Valeurs de la clôture de la veille (D−1), les seules connues avant l\'ouverture. '
                'La taille permise est un maximum : la note de séance, calculée à l\'entrée, ne '
                'peut que la réduire.',
                style: TextStyle(fontSize: 12, color: context.noam.muted),
              ),
              RegimeCharts(regime: regime, summary: summary),
            ],
          ),
        ),
        ResponsiveRow(
          flex: const [3, 2],
          minWidths: const [600, 360],
          children: [
            _YearsPanel(regime: regime, years: years),
            _SizesPanel(
              regime: regime,
              // The results by size are those of the whole run, whatever the year shown.
              whole: RegimeSummary(regime, regime.points),
              results: reference?.byRegime ?? const [],
            ),
          ],
        ),
      ],
    );
  }
}

class _Kpis extends StatelessWidget {
  const _Kpis({required this.regime, required this.summary});

  final RunRegime regime;
  final RegimeSummary summary;

  @override
  Widget build(BuildContext context) {
    final s = summary;
    KpiTile tile(String label, int count) => KpiTile(
      label: label,
      value: Fr.percent(s.share(count), decimals: 0),
      sub: '${Fr.number(count)} séances sur ${Fr.number(s.sessions)}',
    );
    final blocked = s.bySize[null] ?? 0;
    return KpiWrap(
      label: 'Régime de la période',
      minWidth: 170,
      children: [
        tile('Taille ×1 ou plus', s.sessionsWhere((x) => x >= 1)),
        tile('Taille ×0,5 ou moins', s.sessionsWhere((x) => x < 1)),
        if (blocked > 0) tile('Entrées bloquées', blocked),
        if (s.highVix case final n?) tile('VIX trop haut', n),
        if (s.lowParticipation case final n?) tile('Participation faible', n),
        if (s.extended case final n?) tile('${regime.reference} trop étendu', n),
        KpiTile(
          label: 'Réduite par la note',
          value: s.entrySessions == 0
              ? '—'
              : Fr.percent(s.loweredSessions / s.entrySessions, decimals: 0),
          sub:
              '${Fr.number(s.loweredSessions)} séances sur ${Fr.number(s.entrySessions)} '
              'avec entrée',
        ),
      ],
    );
  }
}

class _YearsPanel extends StatelessWidget {
  const _YearsPanel({required this.regime, required this.years});

  final RunRegime regime;
  final Map<int, RegimeSummary> years;

  @override
  Widget build(BuildContext context) {
    String part(RegimeSummary s, int? n) => n == null ? '—' : Fr.percent(s.share(n), decimals: 0);
    return Panel(
      title: 'Par année (part des séances)',
      child: DataGrid(
        minWidth: 600,
        columns: [
          const GridColumn('Année', flex: 8),
          const GridColumn('×1 et plus', flex: 11, numeric: true),
          const GridColumn('×0,5', flex: 8, numeric: true),
          const GridColumn('×0,25', flex: 8, numeric: true),
          const GridColumn('VIX haut', flex: 10, numeric: true),
          const GridColumn('Participation', flex: 13, numeric: true),
          const GridColumn('Extension', flex: 11, numeric: true),
          const GridColumn('Entrées', flex: 9, numeric: true),
        ],
        rows: [
          for (final MapEntry(key: year, value: s) in years.entries)
            GridRow(
              cells: [
                Text('$year', style: const TextStyle(fontWeight: FontWeight.w500)),
                Text(part(s, s.sessionsWhere((x) => x >= 1))),
                Text(part(s, s.sessionsWhere((x) => x >= 0.5 && x < 1))),
                Text(part(s, s.sessionsWhere((x) => x < 0.5))),
                Text(part(s, s.highVix)),
                Text(part(s, s.lowParticipation)),
                Text(part(s, s.extended)),
                Text(Fr.number(s.entries)),
              ],
            ),
        ],
      ),
    );
  }
}

/// Results of the reference profile per size taken (the « par régime » of the run).
class _SizesPanel extends StatelessWidget {
  const _SizesPanel({required this.regime, required this.whole, required this.results});

  final RunRegime regime;
  final RegimeSummary whole;
  final List<RegimeStats> results;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final sorted = [...results]..sort((a, b) => b.sizeMultiplier.compareTo(a.sizeMultiplier));
    return Panel(
      title: 'Résultat selon la taille prise',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          DataGrid(
            minWidth: 320,
            columns: const [
              GridColumn('Taille', flex: 8),
              GridColumn('Trades', flex: 8, numeric: true),
              GridColumn('Gagnants', flex: 10, numeric: true),
              GridColumn('Espérance', flex: 12, numeric: true),
            ],
            rows: [
              for (final r in sorted)
                GridRow(
                  cells: [
                    Text(sizeLabel(r.sizeMultiplier)),
                    Text(Fr.number(r.trades)),
                    Text(r.winRate == null ? '—' : Fr.percent(r.winRate!, decimals: 0)),
                    Text(
                      r.expectancyR == null ? '—' : Fr.r(r.expectancyR!),
                      style: TextStyle(color: c.signed(r.expectancyR)),
                    ),
                  ],
                ),
            ],
          ),
          Text(
            'Profil de référence, run entier (${Fr.number(whole.sessions)} séances). Une taille '
            'prise sur peu de trades ne prouve rien.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }
}
