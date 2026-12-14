import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/charts/price_chart.dart';
import '../../../core/download/file_saver.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/date_input.dart';
import '../../../core/widgets/kpi.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../data/data_providers.dart';

/// Instrument shown when none is given.
const defaultInstrument = 'tkr:NVDA:2018-01-31';

/// Sessions shown at once in daily bars (about six months).
const dailyWindow = 126;

/// State of DATA_ROOT, an instrument as the base holds it, and quality by year (`/data`).
///
/// Mock-up: `docs/design/Donnees.dc.html`. The prices can be read at the scale of each
/// session (what the engine executes on), adjusted to today (what the indicators use)
/// or raw, before the corrections of the data.
class DataPage extends ConsumerStatefulWidget {
  const DataPage({super.key, this.instrumentId});

  /// `?id=`.
  final String? instrumentId;

  @override
  ConsumerState<DataPage> createState() => _DataPageState();
}

class _DataPageState extends ConsumerState<DataPage> {
  bool _verifying = false;

  Future<void> _verify() async {
    setState(() => _verifying = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final report = await ref.read(noamApiProvider).verifyData();
      ref.invalidate(dataStatusProvider);
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            report.ok
                ? 'Intégrité vérifiée : aucun problème.'
                : 'Intégrité : ${report.problems.length} problème(s) à voir.',
          ),
        ),
      );
    } on Object catch (e) {
      messenger.showSnackBar(SnackBar(content: Text('Vérification impossible : $e')));
    } finally {
      if (mounted) setState(() => _verifying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final status = ref.watch(dataStatusProvider);
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final s = status.value;
    return PageFrame(
      children: [
        PageHeader(
          title: 'Données',
          below: s == null
              ? null
              : Text(
                  [
                    s.dataRoot,
                    'dernière mise à jour le ${Fr.date(s.updatedAt)}',
                    if (illustrative) 'données d\'illustration',
                  ].join(' · '),
                  style: TextStyle(fontSize: 13, color: c.muted),
                ),
          actions: [
            OutlinedButton(
              onPressed: _verifying ? null : _verify,
              child: Text(_verifying ? 'Vérification…' : 'Vérifier l\'intégrité'),
            ),
            const Tooltip(
              message:
                  'Téléchargement et reconstruction depuis l\'écran : avec l\'API locale (P1-14)',
              child: FilledButton(onPressed: null, child: Text('Mettre à jour')),
            ),
          ],
        ),
        AsyncView(
          value: status,
          onRetry: () => ref.invalidate(dataStatusProvider),
          data: (s) => _StatusTiles(status: s),
        ),
        _Explorer(initialId: widget.instrumentId ?? defaultInstrument),
        if (s != null) _QualityPanel(quality: s.quality),
      ],
    );
  }
}

class _StatusTiles extends StatelessWidget {
  const _StatusTiles({required this.status});

  final DataStatus status;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final s = status;
    final i = s.integrity;
    return Semantics(
      label: 'État des données',
      container: true,
      child: KpiWrap(
        minWidth: 170,
        children: [
          KpiTile(
            label: 'Couverture',
            value: Fr.number(s.sessions),
            sub: 'séances · ${Fr.date(s.from)} → ${Fr.date(s.to)}',
          ),
          KpiTile(
            label: 'Minute de séance',
            value: '${Fr.compact(s.minuteSizeGb, maxDecimals: 1)}${Fr.nbsp}Go',
            sub: '${bigCount(s.minuteBars)} barres',
          ),
          KpiTile(
            label: 'Instruments',
            value: Fr.number(s.instruments),
            sub: s.delistedIncluded ? 'radiés inclus' : 'radiés exclus',
          ),
          KpiTile(label: 'Earnings', value: Fr.number(s.earnings), sub: s.earningsForms.join(', ')),
          KpiTile(
            label: 'Calendrier macro',
            value: Fr.number(s.macroEvents),
            sub: s.macroTypes.join(', '),
          ),
          KpiTile(
            label: 'Intégrité',
            value: i.ok ? 'OK' : '${i.problems.length} problème${i.problems.length > 1 ? 's' : ''}',
            sub: i.checkedAt == null ? 'jamais contrôlé' : 'contrôle du ${Fr.date(i.checkedAt!)}',
            color: i.ok ? c.accent : c.loss,
          ),
        ],
      ),
    );
  }
}

/// `3,53 Md`, `311,6 M`: large counts in French short scale.
String bigCount(num v) {
  if (v >= 1e9) return '${Fr.number(v / 1e9, decimals: 2)}${Fr.nbsp}Md';
  if (v >= 1e6) return '${Fr.number(v / 1e6, decimals: 1)}${Fr.nbsp}M';
  return Fr.number(v);
}

/// `38,2 Md$`, `640,0 M$`.
String bigUsd(num v) {
  if (v >= 1e9) return '${Fr.number(v / 1e9, decimals: 1)}${Fr.nbsp}Md\$';
  if (v >= 1e6) return '${Fr.number(v / 1e6, decimals: 1)}${Fr.nbsp}M\$';
  return Fr.usd(v);
}

class _Explorer extends ConsumerStatefulWidget {
  const _Explorer({required this.initialId});

  final String initialId;

  @override
  ConsumerState<_Explorer> createState() => _ExplorerState();
}

class _ExplorerState extends ConsumerState<_Explorer> {
  late String _id = widget.initialId;
  Timeframe _tf = Timeframe.d1;
  PriceScale _prices = PriceScale.session;
  DateTime? _from;
  bool _averages = true;
  bool _events = true;
  bool _corrections = true;

  void _select(InstrumentRef r) {
    setState(() {
      _id = r.id;
      _from = null;
    });
    context.go('/data?id=${Uri.encodeQueryComponent(r.id)}');
  }

  @override
  void didUpdateWidget(_Explorer old) {
    super.didUpdateWidget(old);
    if (old.initialId != widget.initialId) _id = widget.initialId;
  }

  @override
  Widget build(BuildContext context) {
    final detail = ref.watch(instrumentProvider(_id));
    return ResponsiveRow(
      flex: const [3, 1],
      minWidths: const [560, 260],
      children: [
        Panel(
          child: AsyncView(
            value: detail,
            onRetry: () => ref.invalidate(instrumentProvider(_id)),
            data: (d) => _chartArea(context, d),
          ),
        ),
        switch (detail) {
          AsyncData(:final value) => _Card(detail: value, onExport: () => _export(value)),
          _ => const SizedBox.shrink(),
        },
      ],
    );
  }

  ({DateTime from, DateTime to})? _coverage(InstrumentDetail d) => d.coverage[_tf];

  DateTime _start(InstrumentDetail d) {
    final cov = _coverage(d)!;
    final from = _from;
    if (from != null && !from.isBefore(cov.from) && !from.isAfter(cov.to)) return from;
    // Daily: the last six months; intraday: the last sessions held (5 min: about a week).
    final back = switch (_tf) {
      Timeframe.d1 => const Duration(days: 182),
      Timeframe.m5 => const Duration(days: 6),
      Timeframe.m1 => Duration.zero,
    };
    final start = cov.to.subtract(back);
    return start.isBefore(cov.from) ? cov.from : start;
  }

  /// The bars to load: the daily history, or the intraday window from the chosen date
  /// (the backend serves a few sessions at a time).
  ScaledBarsQuery _query(InstrumentDetail d, PriceScale prices) => (
    instrumentId: d.ref.id,
    tf: _tf,
    prices: prices,
    from: _tf == Timeframe.d1 ? null : _start(d),
  );

  Future<void> _export(InstrumentDetail d) async {
    final series = await ref.read(scaledBarsProvider(_query(d, _prices)).future);
    final bars = _window(series.bars, _start(d)).bars;
    final csv = StringBuffer('time,open,high,low,close,volume\n');
    for (final b in bars) {
      final t = _tf == Timeframe.d1
          ? b.time.toIso8601String().substring(0, 10)
          : b.time.toIso8601String();
      csv.writeln('$t,${b.open},${b.high},${b.low},${b.close},${b.volume}');
    }
    final name =
        '${d.ref.symbol}_${_tf.wire}_${_prices.wire}_${_start(d).toIso8601String().substring(0, 10)}.csv';
    final message = await ref
        .read(fileSaverProvider)
        .saveText(name, csv.toString(), mimeType: 'text/csv');
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  /// Bars shown from [start], with the index of the first one in the series.
  ({List<Bar> bars, int offset}) _window(List<Bar> all, DateTime start) {
    final first = all.indexWhere((b) => !b.time.isBefore(start));
    if (first < 0) return (bars: const [], offset: 0);
    if (_tf == Timeframe.d1) {
      final end = (first + dailyWindow).clamp(0, all.length);
      return (bars: all.sublist(first, end), offset: first);
    }
    final sessions = _tf == Timeframe.m5 ? 5 : 1;
    final days = <DateTime>{};
    final out = <Bar>[];
    for (final b in all.skip(first)) {
      days.add(DateTime.utc(b.time.year, b.time.month, b.time.day));
      if (days.length > sessions) break;
      out.add(b);
    }
    return (bars: out, offset: first);
  }

  Widget _chartArea(BuildContext context, InstrumentDetail d) {
    final c = context.noam;
    final cov = _coverage(d);
    final controls = Wrap(
      spacing: 12,
      runSpacing: 12,
      crossAxisAlignment: WrapCrossAlignment.end,
      children: [
        SizedBox(
          width: 170,
          child: _InstrumentField(
            key: ValueKey('search:${d.ref.id}'),
            initial: d.ref.symbol,
            onSelected: _select,
          ),
        ),
        SegmentedButton<Timeframe>(
          showSelectedIcon: false,
          segments: const [
            ButtonSegment(value: Timeframe.d1, label: Text('1 jour')),
            ButtonSegment(value: Timeframe.m5, label: Text('5 min')),
            ButtonSegment(value: Timeframe.m1, label: Text('1 min')),
          ],
          selected: {_tf},
          onSelectionChanged: (s) => setState(() {
            _tf = s.single;
            _from = null;
          }),
        ),
        if (cov != null)
          SizedBox(
            width: 150,
            child: DateInput(
              key: ValueKey('from:${d.ref.id}:${_tf.wire}:${_start(d)}'),
              value: _start(d),
              semanticLabel: 'Du',
              onChanged: (v) => v == null ? null : setState(() => _from = v),
            ),
          ),
        SizedBox(
          width: 200,
          child: DropdownButtonFormField<PriceScale>(
            initialValue: _prices,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Prix'),
            items: [
              for (final p in PriceScale.values) DropdownMenuItem(value: p, child: Text(p.label)),
            ],
            onChanged: (p) => p == null ? null : setState(() => _prices = p),
          ),
        ),
      ],
    );
    final toggles = Wrap(
      spacing: 4,
      runSpacing: 0,
      children: [
        if (_tf == Timeframe.d1)
          _Toggle('MM20 / 50 / 200', _averages, (v) => setState(() => _averages = v)),
        _Toggle('Splits et earnings', _events, (v) => setState(() => _events = v)),
        _Toggle('Corrections de données', _corrections, (v) => setState(() => _corrections = v)),
      ],
    );
    if (cov == null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          controls,
          Text(
            'Pas de barres ${_tfLabel(_tf)} pour ${d.ref.symbol} dans ces données.',
            style: TextStyle(color: c.muted),
          ),
        ],
      );
    }
    final series = ref.watch(scaledBarsProvider(_query(d, _prices)));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        controls,
        toggles,
        AsyncView(
          value: series,
          onRetry: () => ref.invalidate(scaledBarsProvider(_query(d, _prices))),
          data: (s) => _chart(context, d, s.bars, adjusted: _adjustedCloses(d)),
        ),
      ],
    );
  }

  /// Daily bars adjusted to today, the base of the indicators (ADR 0009); null while
  /// they load.
  List<Bar>? _adjustedCloses(InstrumentDetail d) {
    if (_tf != Timeframe.d1 || !_averages) return null;
    return ref.watch(scaledBarsProvider(_query(d, PriceScale.adjusted))).value?.bars;
  }

  Widget _chart(
    BuildContext context,
    InstrumentDetail d,
    List<Bar> all, {
    required List<Bar>? adjusted,
  }) {
    final c = context.noam;
    final w = _window(all, _start(d));
    final bars = w.bars;
    if (bars.isEmpty) {
      return Text('Aucune barre à partir de cette date.', style: TextStyle(color: c.muted));
    }
    final daily = _tf == Timeframe.d1;
    final first = bars.first.time, last = bars.last.time;
    bool inside(DateTime day) =>
        !day.isBefore(DateTime.utc(first.year, first.month, first.day)) && !day.isAfter(last);
    // Averages on adjusted closes over the whole series (the first bars shown have their
    // MM200), then put back at the scale of each bar: MM(t) × divisor(t), the value the
    // engine reads at t (ADR 0009). No jump at a split.
    final base = adjusted != null && adjusted.length == all.length ? adjusted : null;
    double scale(int i) => _prices == PriceScale.adjusted ? 1 : d.divisorAt(all[i].time);
    List<double?> average(int n) {
      final values = sma(base!, n);
      return [
        for (var i = w.offset; i < w.offset + bars.length; i++)
          values[i] == null ? null : values[i]! * scale(i),
      ];
    }

    final overlays = daily && _averages && base != null
        ? [
            for (final (n, color, dashed) in [
              (20, c.text, false),
              (50, c.accent, false),
              (200, c.muted, true),
            ])
              PriceOverlay('MM$n', average(n), color, dashed: dashed),
          ]
        : const <PriceOverlay>[];
    final corrections = [
      for (final k in d.corrections)
        if (inside(k.date)) k,
    ];
    final marks = daily
        ? [
            if (_events)
              for (final s in d.splits)
                if (inside(s.date)) PriceEvent(s.date, 'Split ${s.ratio} · ${_dm(s.date)}', c.text),
            if (_events)
              for (final e in d.earnings)
                if (inside(e.date)) PriceEvent(e.date, 'E · ${_dm(e.date)}', c.muted),
            if (_corrections)
              for (final k in corrections) PriceEvent(k.date, '${k.fieldLabel} corrigé', c.loss),
          ]
        : const <PriceEvent>[];
    // One mark per session: labels of the same day joined, a correction wins the colour.
    final byDay = <DateTime, PriceEvent>{};
    for (final e in marks) {
      final prev = byDay[e.date];
      byDay[e.date] = prev == null
          ? e
          : PriceEvent(
              e.date,
              '${prev.label} · ${e.label}',
              e.color == c.loss ? e.color : prev.color,
            );
    }
    final events = byDay.values.toList();
    final notes = [
      if (_corrections)
        for (final k in corrections)
          _prices == PriceScale.raw
              ? '${k.fieldLabel} brut du ${Fr.date(k.date)} affiché : ${Fr.price(k.raw)} '
                    '(corrigé : ${Fr.price(k.corrected)}, ${k.reason}).'
              : '${k.fieldLabel} corrigé le ${Fr.date(k.date)} : ${Fr.price(k.raw)} → '
                    '${Fr.price(k.corrected)} (${k.reason}).',
      if (_prices == PriceScale.adjusted && d.splits.any((s) => inside(s.date))) 'Prix d\'avant le split divisés par son ratio, volumes multipliés : lecture des indicateurs.',
      if (_prices == PriceScale.session && d.splits.any((s) => inside(s.date)))
        'Chaque séance à son échelle : le split crée un saut, comme sur le marché.',
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 8,
      children: [
        PriceChart(
          bars: bars,
          intraday: !daily,
          overlays: overlays,
          events: events,
          label:
              'Graphique ${_tfLabel(_tf)} de ${d.ref.symbol}, ${_prices.label.toLowerCase()}'
              '${daily ? '' : ', heure de New York'}',
        ),
        if (overlays.isNotEmpty)
          Wrap(
            spacing: 16,
            children: [
              for (final o in overlays)
                LegendDash(color: o.color, label: o.label, dashed: o.dashed),
            ],
          ),
        if (!daily) Text('Heures de New York.', style: TextStyle(fontSize: 12, color: c.muted)),
        for (final n in notes) Text(n, style: TextStyle(fontSize: 12, color: c.muted)),
        if (daily) _PresenceBand(bars: bars, presence: d.funnel),
      ],
    );
  }

  static String _dm(DateTime d) => Fr.date(d).substring(0, 5);

  static String _tfLabel(Timeframe tf) => switch (tf) {
    Timeframe.d1 => 'journalières',
    Timeframe.m5 => '5 min',
    Timeframe.m1 => '1 min',
  };
}

class _Toggle extends StatelessWidget {
  const _Toggle(this.label, this.value, this.onChanged);

  final String label;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: () => onChanged(!value),
    borderRadius: NoamTokens.borderRadius,
    child: ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 44),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Checkbox(value: value, onChanged: (v) => onChanged(v ?? false)),
          Flexible(child: Text(label, style: const TextStyle(fontSize: 13))),
          const SizedBox(width: 8),
        ],
      ),
    ),
  );
}

/// Symbol search: type a few letters, pick an instrument.
class _InstrumentField extends ConsumerWidget {
  const _InstrumentField({super.key, required this.initial, required this.onSelected});

  final String initial;
  final ValueChanged<InstrumentRef> onSelected;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Autocomplete<InstrumentRef>(
      initialValue: TextEditingValue(text: initial),
      displayStringForOption: (r) => r.symbol,
      optionsBuilder: (value) => ref
          .read(instrumentSearchProvider(value.text).future)
          .catchError((_) => <InstrumentRef>[]),
      onSelected: onSelected,
      fieldViewBuilder: (context, controller, focus, onSubmit) => TextField(
        key: const ValueKey('instrument-search'),
        controller: controller,
        focusNode: focus,
        decoration: const InputDecoration(labelText: 'Titre', prefixIcon: Icon(Icons.search)),
        onSubmitted: (_) => onSubmit(),
      ),
      optionsViewBuilder: (context, onPick, options) => Align(
        alignment: Alignment.topLeft,
        child: Material(
          elevation: 4,
          borderRadius: NoamTokens.borderRadius,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 280, maxWidth: 320),
            child: ListView(
              padding: EdgeInsets.zero,
              shrinkWrap: true,
              children: [
                for (final r in options)
                  ListTile(
                    title: Text(r.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                    subtitle: Text('${r.name} · ${r.exchange}'),
                    onTap: () => onPick(r),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// One cell per session: where the instrument stood in the NOAM funnel.
class _PresenceBand extends StatelessWidget {
  const _PresenceBand({required this.bars, required this.presence});

  final List<Bar> bars;
  final List<FunnelPresence> presence;

  PresenceLevel? _level(DateTime day) {
    for (final p in presence) {
      if (!day.isBefore(p.from) && !day.isAfter(p.to)) return p.level;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    Color color(PresenceLevel? l) => switch (l) {
      null => Colors.transparent,
      PresenceLevel.universe => c.chip,
      PresenceLevel.watchlist => c.accent.withValues(alpha: 0.45),
      PresenceLevel.actionable => c.accent,
    };
    final counts = <PresenceLevel, int>{};
    for (final b in bars) {
      final l = _level(b.time);
      if (l != null) counts[l] = (counts[l] ?? 0) + 1;
    }
    return Semantics(
      label:
          'Présence dans l\'entonnoir NOAM : '
          '${PresenceLevel.values.map((l) => '${counts[l] ?? 0} séances ${l.label}').join(', ')}',
      container: true,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 6,
        children: [
          Text('Présence dans l\'entonnoir NOAM', style: TextStyle(fontSize: 12, color: c.muted)),
          ExcludeSemantics(
            child: SizedBox(
              height: 12,
              child: Row(
                children: [
                  for (final b in bars)
                    Expanded(
                      child: ColoredBox(
                        color: color(_level(b.time)),
                        child: const SizedBox.expand(),
                      ),
                    ),
                ],
              ),
            ),
          ),
          Wrap(
            spacing: 16,
            runSpacing: 4,
            children: [
              for (final l in PresenceLevel.values)
                Row(
                  mainAxisSize: MainAxisSize.min,
                  spacing: 6,
                  children: [
                    Container(width: 12, height: 12, color: color(l)),
                    Flexible(
                      child: Text(
                        '${l.label[0].toUpperCase()}${l.label.substring(1)} · ${counts[l] ?? 0} s.',
                        style: TextStyle(fontSize: 12, color: c.muted),
                      ),
                    ),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Card extends StatelessWidget {
  const _Card({required this.detail, required this.onExport});

  final InstrumentDetail detail;
  final VoidCallback onExport;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final d = detail;
    final lastBar = d.coverage[Timeframe.d1]?.to;
    final next = d.earnings.where((e) => lastBar == null || e.date.isAfter(lastBar)).firstOrNull;
    final facts = <(String, String)>[
      ('Identifiant', d.ref.id),
      ('Nom', d.ref.name),
      ('Place · type', '${d.ref.exchange} · ${d.type}'),
      ('Coté depuis', d.listedBeforeData ? 'avant ${d.listedSince.year}' : Fr.date(d.listedSince)),
      if (d.delistedAt != null) ('Radié le', Fr.date(d.delistedAt!)),
      (
        'Splits',
        d.splits.isEmpty ? 'aucun' : d.splits.map((s) => '${s.ratio} (${s.date.year})').join(' · '),
      ),
      ('Prochains résultats', next == null ? 'inconnus' : '${Fr.date(next.date)} · ${next.form}'),
      if (d.sic != null) ('Secteur (SIC)', d.sic!),
      if (d.dvol20 != null) ('DVOL20', bigUsd(d.dvol20!)),
      (
        'Corrections',
        d.corrections.isEmpty
            ? 'aucune'
            : '${d.corrections.length} (${d.corrections.map((k) => '${k.fieldLabel} du ${Fr.date(k.date)}').join(', ')})',
      ),
    ];
    return Panel(
      title: 'Fiche ${d.ref.symbol}',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          for (final (k, v) in facts)
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 2,
              children: [
                Text(k, style: TextStyle(fontSize: 12, color: c.muted)),
                Text(v, style: const TextStyle(fontSize: 13)),
              ],
            ),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton(onPressed: onExport, child: const Text('Exporter en CSV')),
          ),
        ],
      ),
    );
  }
}

class _QualityPanel extends StatelessWidget {
  const _QualityPanel({required this.quality});

  final List<YearQuality> quality;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Qualité par année',
      trailing: Text(
        'Sauts exclus : hausses de type split sans split validé, titre retiré de l\'univers '
        '252 séances (ADR 0009)',
        style: TextStyle(fontSize: 12, color: c.muted),
      ),
      child: DataGrid(
        minWidth: 720,
        columns: const [
          GridColumn('Année', flex: 6),
          GridColumn('Séances', flex: 6, numeric: true),
          GridColumn('Univers / séance', flex: 8, numeric: true),
          GridColumn('Barres minute', flex: 8, numeric: true),
          GridColumn('Bad ticks corrigés', flex: 8, numeric: true),
          GridColumn('Earnings connus', flex: 8, numeric: true),
          GridColumn('Sauts exclus', flex: 7, numeric: true),
        ],
        rows: [
          for (final q in quality)
            GridRow(
              cells: [
                Text('${q.year}', style: const TextStyle(fontWeight: FontWeight.w500)),
                Text(Fr.number(q.sessions)),
                Text(Fr.number(q.universePerSession)),
                Text(bigCount(q.minuteBars)),
                Text(Fr.number(q.badTicksFixed)),
                Text(Fr.percent(q.earningsKnown, decimals: 0)),
                Text(Fr.number(q.jumpsExcluded)),
              ],
            ),
        ],
      ),
    );
  }
}
