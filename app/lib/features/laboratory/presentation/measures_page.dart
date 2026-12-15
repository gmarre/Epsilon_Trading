import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/lab/measure_labels.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/kpi.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/panel.dart';
import '../../regime/presentation/regime_charts.dart' show regimeSizes, sizeLabel;
import '../data/lab_providers.dart';
import '../domain/lab_stats.dart';
import 'correlation_heatmap.dart';
import 'decile_charts.dart';
import 'lab_page_frame.dart';

/// Explorer of the measures (`/labo/mesures?mesure=chan10_width_adr&an=2021&sa=1`): what each
/// tenth of a measure gave, and which measures say the same thing (plan v2, screen 7).
class MeasuresPage extends StatelessWidget {
  const MeasuresPage({
    super.key,
    this.measure,
    this.year,
    this.sa,
    this.reading = (pivot: null, signal: null, d63: null),
  });

  static const path = '/labo/mesures';

  final String? measure;
  final int? year;
  final double? sa;
  final ReadingQuery reading;

  @override
  Widget build(BuildContext context) => LabPageFrame(
    title: 'Explorateur des mesures',
    subtitle: 'Une mesure prise à D−1 sépare-t-elle les bons trades des mauvais ?',
    builder: (context, dataset) {
      final measures = dataset.measures;
      return [
        _Explorer(
          dataset: dataset,
          measure: measures.firstWhere(
            (m) => m.key == measure,
            orElse: () => measures.firstWhere(
              (m) => m.key == 'chan10_width_adr',
              orElse: () => measures.first,
            ),
          ),
          reading: readingOf(dataset, reading),
          year: dataset.years.contains(year) ? year : null,
          sa: regimeSizes.contains(sa) ? sa : null,
        ),
      ];
    },
  );
}

class _Explorer extends ConsumerWidget {
  const _Explorer({
    required this.dataset,
    required this.measure,
    required this.reading,
    required this.year,
    required this.sa,
  });

  final LabDataset dataset;
  final LabMeasure measure;
  final TradeReading reading;
  final int? year;
  final double? sa;

  void _open(
    BuildContext context, {
    String? key,
    TradeReading? reading,
    (int?,)? year,
    (double?,)? sa,
  }) {
    final r = reading ?? this.reading;
    final y = year == null ? this.year : year.$1, s = sa == null ? this.sa : sa.$1;
    context.go(
      labLocation(MeasuresPage.path, {
        'mesure': key ?? measure.key,
        'an': y?.toString(),
        'sa': s?.toString(),
        ...readingParameters(r),
      }),
    );
  }

  /// The same base on the window the closest to the current one.
  String _keyOf(String base) {
    final same = [
      for (final m in dataset.measures)
        if (m.base == base) m,
    ];
    return measuresAtWindow(same, measure.window ?? 10).single.key;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final key = (key: measure.key, reading: reading, year: year, sa: sa);
    final profile = ref.watch(labMeasureProvider(key));
    final bases = {for (final m in dataset.measures) m.base: m};
    final windows = [
      for (final m in dataset.measures)
        if (m.base == measure.base && m.window != null) m,
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 10,
          crossAxisAlignment: WrapCrossAlignment.end,
          children: [
            LabSelect<String>(
              label: 'Mesure',
              width: 300,
              value: measure.base,
              items: [
                for (final m in bases.values)
                  (m.base, '${_capital(m.group)} · ${measureLabel(m.base)}'),
              ],
              onChanged: (base) => _open(context, key: _keyOf(base)),
            ),
            if (windows.length > 1)
              LabSelect<String>(
                label: 'Fenêtre',
                width: 150,
                value: measure.key,
                items: [for (final m in windows) (m.key, '${m.window} séances')],
                onChanged: (k) => _open(context, key: k),
              ),
            LabSelect<int?>(
              label: 'Année',
              width: 115,
              value: year,
              items: [(null, 'Toutes'), for (final y in dataset.years) (y, '$y')],
              onChanged: (y) => _open(context, year: (y,)),
            ),
            LabSelect<double?>(
              label: 'SA à D−1',
              width: 115,
              value: sa,
              items: [(null, 'Tous'), for (final s in regimeSizes) (s, sizeLabel(s))],
              onChanged: (s) => _open(context, sa: (s,)),
            ),
            ReadingPickers(
              dataset: dataset,
              reading: reading,
              onChanged: (r) => _open(context, reading: r),
            ),
          ],
        ),
        LabView(
          value: profile,
          onRetry: () => ref.invalidate(labMeasureProvider(key)),
          data: (p) => _Result(measure: measure, profile: p, reading: reading),
        ),
        NoticeBanner(
          info: true,
          child: Text(
            '${dataset.measures.length} mesures sont proposées : quelques beaux écarts '
            'apparaissent par hasard. Une mesure n\'est à retenir que si elle sépare dans le même '
            'sens chaque année et à chaque niveau de SA.',
          ),
        ),
        _CorrelationsPanel(
          dataset: dataset,
          measure: measure,
          onSelected: (k) => _open(context, key: k),
        ),
      ],
    );
  }

  static String _capital(String s) => '${s[0].toUpperCase()}${s.substring(1)}';
}

class _Result extends StatelessWidget {
  const _Result({required this.measure, required this.profile, required this.reading});

  final LabMeasure measure;
  final MeasureProfile profile;
  final TradeReading reading;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final p = profile, all = LabSummary.ofProfile(profile), gap = spread(profile);
    final muted = TextStyle(fontSize: 12, color: c.muted);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        KpiWrap(
          label: 'Résultat du filtre',
          minWidth: 220,
          children: [
            KpiTile(
              label: 'Trades simulés',
              value: Fr.number(all.trades),
              sub: 'sur ${Fr.number(p.candidates)} candidats',
            ),
            KpiTile(
              label: 'Espérance',
              value: all.expectancyR == null ? '—' : Fr.r(all.expectancyR!),
              color: c.signed(all.expectancyR),
              sub: 'par trade, sans limite de portefeuille',
            ),
            KpiTile(
              label: 'Taux de réussite',
              value: all.winRate == null ? '—' : Fr.percent(all.winRate!),
            ),
            KpiTile(
              label: 'Écartés de ces résultats',
              value: Fr.number(p.setAside.total),
              sub: [
                if (reading.signal == EntrySignal.entered) '${p.setAside.hardRules} HR-03 ou HR-04',
                '${p.setAside.atStop} au stop',
                if (reading.excludeFlagged) '${p.setAside.flagged} D63',
              ].join(', '),
            ),
            KpiTile(
              label: 'Écart du plus haut au plus bas décile',
              value: gap == null ? '—' : Fr.r(gap.value),
              sub: gap == null
                  ? null
                  : '±${Fr.nbsp}${Fr.number(gap.margin, decimals: 2)} : '
                        '${gap.value.abs() > gap.margin ? 'au-delà de la marge' : 'dans le bruit'}',
            ),
          ],
        ),
        Panel(
          title: measure.title,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 14,
            children: [
              Text(
                '${measure.help}. ${measure.atOpen ? 'Connu à l\'ouverture de D.' : 'Connu à D−1.'}'
                '${p.missing == 0 ? '' : ' Valeur inconnue pour ${Fr.number(p.missing)} candidats, '
                          'écartés ici.'}',
                style: muted,
              ),
              Text(setAsideNote(reading, flagged: p.flagged), style: muted),
              ResponsiveRow(
                flex: const [1, 1],
                minWidths: const [400, 540],
                gap: 24,
                children: [
                  DecileCharts(measure: measure, profile: p),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 10,
                    children: [
                      _table(c),
                      Text(
                        'Déciles calculés sur tout l\'entraînement : un décile est la même plage '
                        'de valeurs quel que soit le filtre. Barres pâles : moins de $fewTrades '
                        'trades. La marge suppose des trades indépendants ; deux trades du même '
                        'titre peuvent se chevaucher, elle est donc un peu trop étroite.',
                        style: muted,
                      ),
                    ],
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _table(NoamColors c) => DataGrid(
    minWidth: 540,
    columns: const [
      GridColumn('Décile', flex: 10),
      GridColumn('Valeurs', flex: 22),
      GridColumn('Candidats', flex: 14, numeric: true),
      GridColumn('Trades', flex: 10, numeric: true),
      GridColumn('Réussite', flex: 11, numeric: true),
      GridColumn('Espérance (R)', flex: 18, numeric: true),
    ],
    rows: [
      for (final b in profile.bins)
        GridRow(
          cells: [
            Text('${b.rank}', style: const TextStyle(fontWeight: FontWeight.w500)),
            Text(binRange(measure, b)),
            Text(Fr.number(b.candidates)),
            Text(Fr.number(b.trades)),
            Text(b.winRate == null ? '—' : Fr.percent(b.winRate!, decimals: 0)),
            Text(
              binExpectancy(b),
              style: TextStyle(color: b.trades < fewTrades ? c.muted : c.signed(b.expectancyR)),
            ),
          ],
        ),
    ],
  );
}

class _CorrelationsPanel extends ConsumerWidget {
  const _CorrelationsPanel({
    required this.dataset,
    required this.measure,
    required this.onSelected,
  });

  final LabDataset dataset;
  final LabMeasure measure;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final correlations = ref.watch(labCorrelationsProvider);
    final titles = {for (final m in dataset.measures) m.key: m.title};
    final window = measure.window ?? 10;
    return Panel(
      title: 'Corrélations entre les mesures',
      child: LabView(
        value: correlations,
        onRetry: () => ref.invalidate(labCorrelationsProvider),
        data: (all) {
          final shown = subset(all, [
            for (final m in measuresAtWindow(dataset.measures, window)) m.key,
          ]);
          final muted = TextStyle(fontSize: 12, color: c.muted);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 14,
            children: [
              Text(
                'Corrélation des rangs (Spearman) sur tout l\'entraînement. Deux mesures très '
                'liées disent la même chose : une seule suffit. Les mesures à fenêtre sont lues '
                'sur $window séances, ou sur la fenêtre indiquée.',
                style: muted,
              ),
              ResponsiveRow(
                flex: const [3, 1],
                minWidths: const [780, 250],
                gap: 24,
                children: [
                  CorrelationHeatmap(
                    correlations: shown,
                    titles: {
                      for (final m in dataset.measures)
                        m.key: m.window == null || m.window == window
                            ? m.label
                            : '${m.label} (${m.window})',
                    },
                    selected: measure.key,
                    onSelected: onSelected,
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 8,
                    children: [
                      Text(
                        'Les plus liées à « ${measure.title} »',
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      DataGrid(
                        columns: const [
                          GridColumn('Mesure', flex: 24),
                          GridColumn('Corrélation', flex: 14, numeric: true),
                        ],
                        rows: [
                          for (final s in shown.strongest(measure.key, count: 8))
                            GridRow(
                              onTap: () => onSelected(s.key),
                              semanticLabel: 'Choisir ${titles[s.key]}',
                              cells: [
                                Text(titles[s.key] ?? s.key),
                                Text(Fr.number(s.value, decimals: 2, signed: true)),
                              ],
                            ),
                        ],
                      ),
                    ],
                  ),
                ],
              ),
            ],
          );
        },
      ),
    );
  }
}
