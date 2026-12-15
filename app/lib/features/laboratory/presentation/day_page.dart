import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/lab/measure_labels.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/layout/breakpoints.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/date_input.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/panel.dart';
import '../../../core/widgets/verdict_text.dart';
import '../../regime/presentation/regime_charts.dart' show sizeLabel;
import '../../replay/presentation/replay_view.dart';
import '../data/lab_providers.dart';
import 'day_chart.dart';
import 'lab_page_frame.dart';

/// A stock on a day (`/labo/titre?date=2022-11-18&id=…`): 5-minute bars, the prices that
/// trigger the entry, every signal with its filters, and the simulated trade (plan v2).
class DayPage extends StatelessWidget {
  const DayPage({
    super.key,
    this.instrumentId,
    this.session,
    this.reading = (pivot: null, signal: null, d63: null),
  });

  static const path = '/labo/titre';

  /// Location of the day of a candidate.
  static String of(String instrumentId, DateTime session, [TradeReading? reading]) => labLocation(
    path,
    {'date': isoDate(session), 'id': instrumentId, ...readingParameters(reading)},
  );

  final String? instrumentId;
  final DateTime? session;
  final ReadingQuery reading;

  @override
  Widget build(BuildContext context) => LabPageFrame(
    title: 'Titre × jour',
    subtitle: 'Ce que l\'entrée a vu ce jour-là, et ce que le trade simulé a donné.',
    builder: (context, dataset) => [
      _Day(
        dataset: dataset,
        session: session ?? dataset.reviewedSessions.lastOrNull ?? dataset.end,
        instrumentId: instrumentId,
        reading: readingOf(dataset, reading),
      ),
    ],
  );
}

class _Day extends ConsumerWidget {
  const _Day({
    required this.dataset,
    required this.session,
    required this.instrumentId,
    required this.reading,
  });

  final LabDataset dataset;
  final DateTime session;
  final String? instrumentId;
  final TradeReading reading;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final key = (reading: reading, session: session, month: null, status: null);
    final candidates = ref.watch(labCandidatesProvider(key));
    final outside = session.isBefore(dataset.start) || session.isAfter(dataset.end);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        LabView(
          value: candidates,
          onRetry: () => ref.invalidate(labCandidatesProvider(key)),
          data: (all) {
            // A trade first: there is more to see.
            final selected =
                all.where((x) => x.instrumentId == instrumentId).firstOrNull ??
                all.where((x) => x.status == CandidateStatus.trade).firstOrNull ??
                all.firstOrNull;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 16,
              children: [
                Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  crossAxisAlignment: WrapCrossAlignment.end,
                  children: [
                    SizedBox(
                      width: 170,
                      child: DateInput(
                        value: session,
                        semanticLabel: 'Séance',
                        onChanged: (d) {
                          if (d != null && d != session) {
                            context.go(
                              labLocation(DayPage.path, {
                                'date': isoDate(d),
                                ...readingParameters(reading),
                              }),
                            );
                          }
                        },
                      ),
                    ),
                    if (selected != null)
                      LabSelect<String>(
                        label: 'Candidat (${all.length})',
                        width: 260,
                        value: selected.instrumentId,
                        items: [
                          for (final x in all)
                            (
                              x.instrumentId,
                              '${x.symbol} · ${x.resultR == null ? x.status.label : Fr.r(x.resultR!)}',
                            ),
                        ],
                        onChanged: (id) => context.go(DayPage.of(id, session, reading)),
                      ),
                    ReadingPickers(
                      dataset: dataset,
                      reading: reading,
                      results: false,
                      onChanged: (r) => context.go(
                        labLocation(DayPage.path, {
                          'date': isoDate(session),
                          'id': selected?.instrumentId,
                          ...readingParameters(r),
                        }),
                      ),
                    ),
                  ],
                ),
                if (selected == null)
                  Text(
                    outside
                        ? 'Séance hors de l\'entraînement : le laboratoire ne la lit pas (D62).'
                        : 'Aucun candidat pour la séance du ${Fr.date(session)} (tendance et '
                              'momentum à D−1).',
                  )
                else
                  _DayView(candidate: selected, reading: reading),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _DayView extends ConsumerWidget {
  const _DayView({required this.candidate, required this.reading});

  final LabCandidate candidate;
  final TradeReading reading;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final x = candidate;
    final key = (instrumentId: x.instrumentId, session: x.session, reading: reading);
    final day = ref.watch(labDayProvider(key));
    final narrow = MediaQuery.sizeOf(context).width < Breakpoints.wide;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              x.symbol,
              style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w600),
            ),
            Text(Fr.longDate(x.session), style: TextStyle(color: c.muted)),
            NoamChip('SA ${x.sa == null ? 'inconnu' : sizeLabel(x.sa)}'),
            if (x.resultR case final r?)
              NoamChip('Trade simulé : ${Fr.r(r)}', color: c.signed(r))
            else
              NoamChip(x.status.label),
            for (final m in x.marks) Tooltip(message: m.help, child: NoamChip(m.label)),
            if (x.resultR != null && !x.counted) const NoamChip('écarté de l\'espérance'),
          ],
        ),
        LabView(
          value: day,
          onRetry: () => ref.invalidate(labDayProvider(key)),
          data: (d) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 16,
            children: [
              Panel(
                title: 'La séance en bougies de 5 minutes',
                trailing: Text(
                  'Pivot : ${pivotLabel(d.pivotKey)}',
                  style: TextStyle(fontSize: 12, color: c.muted),
                ),
                child: DayChart(day: d, height: narrow ? 320 : 420),
              ),
              _SignalsPanel(day: d),
              if (d.replay case final replay?) ...[
                Semantics(
                  header: true,
                  child: Text(
                    'Le trade simulé, jour après jour',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                ReplayView(key: ValueKey(replay.trade.tradeId), replay: replay),
              ],
            ],
          ),
        ),
      ],
    );
  }
}

class _SignalsPanel extends StatelessWidget {
  const _SignalsPanel({required this.day});

  final LabDay day;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Signaux et filtres',
      child: day.signals.isEmpty
          ? Text(
              'Le cours n\'a pas franchi le seuil'
              '${day.threshold == null ? '' : ' de ${Fr.price(day.threshold!)}'} : aucun signal.',
            )
          : DataGrid(
              minWidth: 760,
              columns: const [
                GridColumn('Heure', flex: 11),
                GridColumn('Prix', flex: 10, numeric: true),
                GridColumn('', flex: 2),
                GridColumn('Filtre', flex: 30),
                GridColumn('Condition', flex: 12),
                GridColumn('Valeur', flex: 11, numeric: true),
                GridColumn('', flex: 2),
                GridColumn('Verdict', flex: 13),
              ],
              rows: [
                for (final s in day.signals)
                  for (final (i, f) in s.filters.indexed)
                    GridRow(
                      cells: [
                        Text(
                          i == 0
                              ? '${Fr.time(newYorkWallClock(s.time))}${Fr.nbsp}${Fr.nyZone}'
                              : '',
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                        Text(i == 0 ? Fr.price(s.price) : ''),
                        const SizedBox(),
                        Text('${f.id} · ${f.label}'),
                        Text(
                          f.when ?? '—',
                          style: context.mono.copyWith(fontSize: 12, color: c.muted),
                        ),
                        Text(checkValue(f)),
                        const SizedBox(),
                        VerdictText(f.verdict),
                      ],
                    ),
              ],
            ),
    );
  }
}
