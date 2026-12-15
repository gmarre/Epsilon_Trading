import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/lab/measure_labels.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../data/lab_providers.dart';

/// Frame shared by the screens of the laboratory: title, what the data are, and the state of
/// the dataset. Until the backend serves it, the page says so.
class LabPageFrame extends ConsumerWidget {
  const LabPageFrame({
    super.key,
    required this.title,
    required this.subtitle,
    required this.builder,
    this.actions = const [],
  });

  final String title;
  final String subtitle;
  final List<Widget> actions;
  final List<Widget> Function(BuildContext context, LabDataset dataset) builder;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final dataset = ref.watch(labDatasetProvider);
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    return PageFrame(
      children: [
        PageHeader(
          title: title,
          below: Text(
            [
              subtitle,
              if (dataset.value case final d?)
                'Entraînement ${Fr.date(d.start)} → ${Fr.date(d.end)}, '
                    '${Fr.number(d.rows)} candidats.',
            ].join(' '),
            style: TextStyle(fontSize: 13, color: context.noam.muted),
          ),
          actions: actions,
        ),
        if (illustrative)
          const NoticeBanner(
            info: true,
            child: Text(
              'Données d\'illustration : candidats, bougies et résultats sont fabriqués. Rien ici '
              'ne dit ce qui marche sur le marché.',
            ),
          ),
        LabView(
          value: dataset,
          onRetry: () => ref.invalidate(labDatasetProvider),
          data: (d) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 16,
            children: builder(context, d),
          ),
        ),
      ],
    );
  }
}

/// [AsyncView] where a missing resource is an information, not a failure.
class LabView<T> extends StatelessWidget {
  const LabView({super.key, required this.value, required this.data, this.onRetry});

  final AsyncValue<T> value;
  final Widget Function(T data) data;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) => switch (value.error) {
    final NoamApiException e when e is NotFoundException || e is NotServedException => NoticeBanner(
      info: true,
      child: Text(e.message),
    ),
    _ => AsyncView(value: value, data: data, onRetry: onRetry),
  };
}

/// A labelled drop-down of fixed width that follows its [value].
class LabSelect<T> extends StatelessWidget {
  const LabSelect({
    super.key,
    required this.label,
    required this.value,
    required this.items,
    required this.onChanged,
    this.width = 170,
  });

  final String label;
  final T value;
  final List<(T, String)> items;
  final ValueChanged<T> onChanged;
  final double width;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: width,
    child: DropdownButtonFormField<T>(
      key: ValueKey(value), // the field keeps its own value otherwise
      initialValue: value,
      isExpanded: true,
      decoration: InputDecoration(labelText: label),
      items: [
        for (final (v, text) in items)
          DropdownMenuItem(
            value: v,
            child: Text(text, overflow: TextOverflow.ellipsis),
          ),
      ],
      onChanged: (v) => onChanged(v as T),
    ),
  );
}

/// A number with the decimals its size deserves: `0,053`, `1,24`, `87`.
String labNumber(double v) {
  final a = v.abs();
  return Fr.number(
    v,
    decimals: a >= 100 || v == v.roundToDouble() ? 0 : (a >= 10 ? 1 : (a >= 0.1 ? 2 : 3)),
  );
}

/// Units that say nothing beside a number.
const _unitless = {'ratio', 'rapport', 'part', 'vrai/faux', 'multiplicateur', 'nombre'};

/// Value of a measure with its unit; `oui` or `non` for a flag.
String measureValue(LabMeasure m, double v) => m.isFlag
    ? (v >= 1 ? 'oui' : 'non')
    : [labNumber(v), if (!_unitless.contains(m.unit)) _shortUnit(m.unit)].join(Fr.nbsp);

String _shortUnit(String unit) => switch (unit) {
  'ADR par séance' => 'ADR/séance',
  'part par séance' => '/séance',
  final u when u.startsWith('0 à ') => '',
  final u => u,
};

/// The trades read, as given by the URL (`?pivot=pivot3&signal=sig&d63=exclu`).
typedef ReadingQuery = ({String? pivot, String? signal, String? d63});

ReadingQuery readingQuery(Map<String, String> query) =>
    (pivot: query['pivot'], signal: query['signal'], d63: query['d63']);

/// The default reading stands for what the URL leaves out, or gets wrong.
TradeReading readingOf(LabDataset d, ReadingQuery q) => (
  pivot: d.pivots.contains(q.pivot) ? q.pivot! : d.defaultReading.pivot,
  signal: EntrySignal.parse(q.signal) ?? d.defaultReading.signal,
  excludeFlagged: q.d63 == 'exclu',
);

/// The parameters of a reading in a location.
Map<String, String?> readingParameters(TradeReading? r) => {
  'pivot': r?.pivot,
  'signal': r?.signal.wire,
  'd63': r?.excludeFlagged ?? false ? 'exclu' : null,
};

/// Location of a page of the laboratory; null parameters are left out.
String labLocation(String path, Map<String, String?> parameters) {
  final query = {
    for (final e in parameters.entries)
      if (e.value != null) e.key: e.value!,
  };
  return Uri(path: path, queryParameters: query.isEmpty ? null : query).toString();
}

String isoDate(DateTime d) => d.toIso8601String().substring(0, 10);

/// Which simulated trades are read: the pivot broken, the signal taken and, where results are
/// added up, whether those on a corrected bar count.
class ReadingPickers extends StatelessWidget {
  const ReadingPickers({
    super.key,
    required this.dataset,
    required this.reading,
    required this.onChanged,
    this.results = true,
  });

  final LabDataset dataset;
  final TradeReading reading;
  final ValueChanged<TradeReading> onChanged;

  /// Shows the choice on the trades marked D63.
  final bool results;

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 10,
    runSpacing: 10,
    crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      LabSelect<String>(
        label: 'Pivot cassé',
        width: 250,
        value: reading.pivot,
        items: [for (final p in dataset.pivots) (p, pivotLabel(p))],
        onChanged: (p) =>
            onChanged((pivot: p, signal: reading.signal, excludeFlagged: reading.excludeFlagged)),
      ),
      LabSelect<EntrySignal>(
        label: 'Signal',
        width: 220,
        value: reading.signal,
        items: [for (final s in EntrySignal.values) (s, s.label)],
        onChanged: (s) =>
            onChanged((pivot: reading.pivot, signal: s, excludeFlagged: reading.excludeFlagged)),
      ),
      if (results)
        LabCheckbox(
          label: 'Exclure les trades marqués D63',
          value: reading.excludeFlagged,
          onChanged: (v) =>
              onChanged((pivot: reading.pivot, signal: reading.signal, excludeFlagged: v)),
        ),
    ],
  );
}

/// What the results count and leave out; [flagged] trades marked D63 among those counted.
String setAsideNote(TradeReading r, {required int flagged}) => [
  'Les trades exécutés au stop ou en dessous ne comptent pas : leur R n\'a pas de sens.',
  if (r.signal == EntrySignal.entered)
    'Ceux que HR-03 ou HR-04 aurait refusés non plus.'
  else
    'Sans filtre, ceux que HR-03 ou HR-04 aurait refusés comptent.',
  if (r.excludeFlagged)
    'Les trades marqués D63 (barre corrigée ou exemptée) sont exclus à votre demande.'
  else if (flagged > 0)
    '${Fr.number(flagged)} trade${flagged > 1 ? 's' : ''} marqué${flagged > 1 ? 's' : ''} D63 '
        '(barre corrigée ou exemptée) compte${flagged > 1 ? 'nt' : ''}.',
].join(' ');

/// A check box and its label, both a target.
class LabCheckbox extends StatelessWidget {
  const LabCheckbox({super.key, required this.label, required this.value, required this.onChanged});

  final String label;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => MergeSemantics(
    child: InkWell(
      onTap: () => onChanged(!value),
      borderRadius: NoamTokens.borderRadius,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: NoamTokens.tapTarget),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Checkbox(value: value, onChanged: (v) => onChanged(v ?? false)),
            Flexible(child: Text(label, style: const TextStyle(fontSize: 13))),
            const SizedBox(width: 8),
          ],
        ),
      ),
    ),
  );
}

/// Value of a rule with its unit: `0,42 ADR`.
String checkValue(RuleCheck r) => switch (r.value) {
  null => '—',
  final num v => [
    labNumber(v.toDouble()),
    if (r.unit != null && !_unitless.contains(r.unit)) r.unit!,
  ].join(Fr.nbsp),
  final v => '$v',
};
