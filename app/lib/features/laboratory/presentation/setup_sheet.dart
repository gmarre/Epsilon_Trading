import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/settings/settings_store.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/panel.dart';
import '../data/lab_providers.dart';
import '../data/setup_notes.dart';
import 'answer_row.dart';
import 'day_page.dart';
import 'engine_lines.dart';
import 'lab_page_frame.dart';
import 'note_editor.dart';
import 'resistance_chart.dart';
import 'review_page.dart';
import 'setup_details.dart';

/// A click of the owner goes to the top of the body under it; without the magnet, to the price
/// under the pointer. On at first, then as last chosen, from a visit to the next.
final magnetProvider = NotifierProvider<MagnetNotifier, bool>(MagnetNotifier.new);

class MagnetNotifier extends Notifier<bool> {
  static const key = 'resistance_magnet';

  @override
  bool build() => ref.watch(settingsStoreProvider).read(key) != 'false';

  void set(bool on) {
    state = on;
    ref.read(settingsStoreProvider).write(key, '$on');
  }
}

/// The large chart shows the last 30 sessions only; off at first, kept from a chart to the next.
final zoomProvider = NotifierProvider<ZoomNotifier, bool>(ZoomNotifier.new);

class ZoomNotifier extends Notifier<bool> {
  @override
  bool build() => false;

  void toggle() => state = !state;
}

/// True while the keys typed go to a text field.
bool _isTyping() =>
    FocusManager.instance.primaryFocus?.context?.findAncestorWidgetOfExactType<EditableText>() !=
    null;

/// One chart of the review in large: the answer, the drawn resistance, the quick labels, the
/// comment, and the days beside on the same stock. Everything is kept for the day shown.
class SetupSheet extends ConsumerStatefulWidget {
  const SetupSheet({
    super.key,
    required this.charts,
    required this.index,
    required this.day,
    required this.measures,
    required this.labels,
  });

  /// Charts of the drawn session.
  final List<SetupChart> charts;
  final int index;

  /// Session shown: the drawn one, or another of the same stock.
  final DateTime day;
  final List<LabMeasure> measures;
  final Map<SetupKey, SetupLabel> labels;

  @override
  ConsumerState<SetupSheet> createState() => _SetupSheetState();
}

class _SetupSheetState extends ConsumerState<SetupSheet> {
  final _focus = FocusNode(debugLabel: 'setup sheet');
  DrawnSlot? _drawing;
  String? _error;

  SetupChart get _reviewed => widget.charts[widget.index];
  bool get _moved => widget.day != _reviewed.session;
  SetupKey get _key => (widget.day, _reviewed.instrumentId);
  SetupLabel? get _label => widget.labels[_key];

  /// Chart of the day shown; null while it is read.
  SetupChart? get _chart => _moved ? ref.read(labChartProvider(_key)).value : _reviewed;

  @override
  void didUpdateWidget(SetupSheet old) {
    super.didUpdateWidget(old);
    if (old.day != widget.day || old.index != widget.index) {
      _drawing = null;
      _error = null;
    }
  }

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  void _open(int index) {
    if (index < 0 || index >= widget.charts.length) return;
    final to = widget.charts[index];
    context.go(ReviewPage.of(to.session, instrumentId: to.instrumentId));
  }

  void _goTo(DateTime? day) {
    if (day == null) return;
    _focus.requestFocus();
    context.go(ReviewPage.of(_reviewed.session, instrumentId: _reviewed.instrumentId, day: day));
  }

  void _close() => context.go(ReviewPage.of(_reviewed.session));

  Future<void> _answer(SetupAnswer? answer) async {
    final chart = _chart;
    if (chart == null) return;
    _focus.requestFocus();
    String? error;
    try {
      await saveAnswer(ref, chart, answer, held: _label);
    } on NoamApiException catch (e) {
      error = 'Réponse non enregistrée : ${e.message}';
    }
    if (mounted) setState(() => _error = error);
  }

  void _toggleDrawing(DrawnSlot slot) {
    _focus.requestFocus();
    setState(() => _drawing = _drawing == slot ? null : slot);
  }

  bool get _keepsSupports => ref.read(labApiProvider).keepsSupports;

  bool _canDraw(DrawnSlot slot) =>
      _chart != null &&
      (!slot.isSupport || _keepsSupports) &&
      ref.read(drawnSlotProvider(slot)).hasValue;

  void _draw(SetupChart chart, DrawnSlot slot, DrawnEnd start, DrawnEnd end) {
    final line = DrawnLine(
      session: chart.session,
      instrumentId: chart.instrumentId,
      symbol: chart.symbol,
      start: start.point,
      end: end.point,
      startSnapped: start.snapped,
      endSnapped: end.snapped,
      slot: slot,
    );
    ref.read(drawnSlotProvider(slot).notifier).edit(_key, line);
    setState(() => _drawing = null);
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent || _isTyping()) return KeyEventResult.ignored;
    final keyboard = HardwareKeyboard.instance;
    if (keyboard.isControlPressed || keyboard.isMetaPressed || keyboard.isAltPressed) {
      return KeyEventResult.ignored;
    }
    if (answerOfKey(event.physicalKey) case final answer?) {
      _answer(answer);
      return KeyEventResult.handled;
    }
    final chart = _chart, byDay = keyboard.isShiftPressed;
    switch (event.logicalKey) {
      case LogicalKeyboardKey.arrowLeft:
        byDay ? _goTo(chart?.previousSession) : _open(widget.index - 1);
      case LogicalKeyboardKey.arrowRight:
        byDay ? _goTo(chart?.nextSession) : _open(widget.index + 1);
      case LogicalKeyboardKey.backspace || LogicalKeyboardKey.delete:
        _answer(null);
      case LogicalKeyboardKey.keyT when _canDraw(DrawnSlot.resistance):
        _toggleDrawing(DrawnSlot.resistance);
      case LogicalKeyboardKey.keyB when _canDraw(DrawnSlot.support):
        _toggleDrawing(DrawnSlot.support);
      case LogicalKeyboardKey.keyL when _canDraw(DrawnSlot.widerSupport):
        _toggleDrawing(DrawnSlot.widerSupport);
      case LogicalKeyboardKey.keyZ:
        ref.read(zoomProvider.notifier).toggle();
      case LogicalKeyboardKey.escape:
        _drawing == null ? _close() : setState(() => _drawing = null);
      default:
        return KeyEventResult.ignored;
    }
    return KeyEventResult.handled;
  }

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    final notes = ref.watch(setupNotesProvider), drawn = ref.watch(drawnLinesProvider);
    ref.read(lastSetupProvider)[_reviewed.session] = _reviewed.instrumentId;
    return Focus(
      focusNode: _focus,
      autofocus: true,
      onKeyEvent: _onKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 8,
            children: [
              TextButton.icon(
                onPressed: _close,
                icon: const Icon(Icons.grid_view, size: 18),
                label: const Text('Tous les graphiques'),
              ),
              Text.rich(
                TextSpan(
                  text: _reviewed.symbol,
                  style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                  children: [
                    TextSpan(text: '  ${widget.index + 1}/${widget.charts.length}', style: muted),
                  ],
                ),
              ),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  OutlinedButton(
                    onPressed: widget.index == 0 ? null : () => _open(widget.index - 1),
                    child: const Text('Titre précédent'),
                  ),
                  OutlinedButton(
                    onPressed: widget.index == widget.charts.length - 1
                        ? null
                        : () => _open(widget.index + 1),
                    child: const Text('Titre suivant'),
                  ),
                ],
              ),
            ],
          ),
          if (notes.error case final e?)
            NoticeBanner(child: Text('Étiquettes et commentaires indisponibles : ${_words(e)}')),
          if (drawn.error case final e?)
            NoticeBanner(child: Text('Tracé indisponible : ${_words(e)}')),
          if (_error case final message?) NoticeBanner(child: Text(message)),
          if (_moved)
            LabView(
              value: ref.watch(labChartProvider(_key)),
              onRetry: () => ref.invalidate(labChartProvider(_key)),
              data: (chart) => _content(chart, notes.value, drawn.value),
            )
          else
            _content(_reviewed, notes.value, drawn.value),
          Text(
            'Clavier : 1 = oui, 2 = non, 3 = bof, flèches pour changer de titre, Maj + flèches pour '
            'changer de jour, T pour tracer la résistance, B le support, L un support large, Z pour le zoom, Échap pour annuler le tracé ou revenir à '
            'la liste.',
            style: muted,
          ),
        ],
      ),
    );
  }

  static String _words(Object e) => e is NoamApiException ? e.message : '$e';

  /// The marks of the backend (ADR 0105): only what is blind tunes the detector (D85).
  static String _labelMark(bool blind) => blind
      ? 'À l\'aveugle : réponse enregistrée avant que les droites du moteur ou la bougie de ce '
            'jour soient montrées.'
      : 'Pas à l\'aveugle : réponse enregistrée après que les droites du moteur, le détail ou la '
            'bougie de ce jour ont été montrés. Elle ne sert pas au réglage du détecteur.';

  static String _lineMark(bool blind) => blind
      ? 'Trait tracé à l\'aveugle.'
      : 'Trait tracé après que les droites du moteur ou la bougie de ce jour ont été montrées : '
            'il ne sert pas au réglage du détecteur.';

  static (DrawnEnd, DrawnEnd)? _ends(DrawnLine? l) => l == null
      ? null
      : drawnEnds(l.start, l.end, aSnapped: l.startSnapped, bSnapped: l.endSnapped);

  /// Whether a support reached the backend, and its mark; nothing for one never drawn.
  Widget _supportState(SetupChart chart, DrawnSlot slot) {
    final kept = ref.watch(drawnSlotProvider(slot)).value;
    final touched =
        kept != null &&
        (kept.of(chart) != null || kept.saving.contains(_key) || kept.errors.containsKey(_key));
    if (!touched) return const SizedBox();
    final name = slot == DrawnSlot.support ? 'Support' : 'Support large';
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    return Wrap(
      spacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text('$name :', style: muted),
        SaveState(notifier: drawnSlotProvider(slot), chart: chart, empty: 'effacé.'),
        if (kept.of(chart)?.blind case final blind?)
          Text(blind ? 'Tracé à l\'aveugle.' : 'Tracé après coup, pas à l\'aveugle.', style: muted),
      ],
    );
  }

  Widget _content(SetupChart chart, Kept<SetupNote>? notes, Kept<DrawnLine>? drawn) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    final label = _label, judged = label != null;
    ref.read(seenChartsProvider).showBars(chart);
    final line = drawn?.of(chart);
    final shown = ref.watch(engineLinesProvider);
    final keepsSupports = _keepsSupports;
    final supports = {
      if (keepsSupports)
        for (final slot in DrawnSlot.supports)
          slot: ref.watch(drawnSlotProvider(slot)).value?.of(chart),
    };
    final lines = judged ? ref.watch(pivotLinesProvider(_key)) : null;
    final magnet = ref.watch(magnetProvider), zoomed = ref.watch(zoomProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        ResponsiveRow(
          flex: const [7, 3],
          minWidths: const [560, 300],
          children: [
            Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 10,
                children: [
                  _Days(chart: chart, reviewed: _reviewed.session, onChanged: _goTo),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      OutlinedButton.icon(
                        onPressed: drawn == null
                            ? null
                            : () => _toggleDrawing(DrawnSlot.resistance),
                        icon: Icon(
                          _drawing == DrawnSlot.resistance ? Icons.close : Icons.show_chart,
                          size: 18,
                        ),
                        label: Text(
                          _drawing == DrawnSlot.resistance
                              ? 'Annuler le tracé'
                              : (line == null ? 'Tracer la résistance' : 'Retracer'),
                        ),
                      ),
                      if (line != null && _drawing == null)
                        OutlinedButton.icon(
                          onPressed: () => ref.read(drawnLinesProvider.notifier).edit(_key, null),
                          icon: const Icon(Icons.delete_outline, size: 18),
                          label: const Text('Effacer le tracé'),
                        ),
                      for (final MapEntry(key: slot, value: support) in supports.entries) ...[
                        OutlinedButton(
                          onPressed: _canDraw(slot) ? () => _toggleDrawing(slot) : null,
                          child: Text(
                            _drawing == slot
                                ? 'Annuler le ${slot.label}'
                                : '${support == null ? 'Tracer' : 'Retracer'} le ${slot.label}',
                          ),
                        ),
                        if (support != null && _drawing == null)
                          IconButton(
                            tooltip: 'Effacer le ${slot.label}',
                            onPressed: () =>
                                ref.read(drawnSlotProvider(slot).notifier).edit(_key, null),
                            icon: const Icon(Icons.delete_outline, size: 18),
                          ),
                      ],
                      OutlinedButton.icon(
                        onPressed: ref.read(zoomProvider.notifier).toggle,
                        icon: Icon(zoomed ? Icons.zoom_out : Icons.zoom_in, size: 18),
                        label: Text(
                          zoomed
                              ? 'Vue entière'
                              : '${ResistanceChart.zoomSessions} dernières séances',
                        ),
                      ),
                      LabCheckbox(
                        label: 'Aimanter sur les corps',
                        value: magnet,
                        onChanged: (v) => ref.read(magnetProvider.notifier).set(v),
                      ),
                    ],
                  ),
                  ResistanceChart(
                    bars: chart.bars,
                    drawn: _ends(line),
                    supports: {
                      for (final MapEntry(key: slot, value: support) in supports.entries)
                        slot: ?_ends(support),
                    },
                    drawing: _drawing,
                    magnet: magnet,
                    onDrawn: drawn == null ? null : (slot, a, b) => _draw(chart, slot, a, b),
                    // The pivots come with the lines: the backend has then recorded that they
                    // were shown (ADR 0105).
                    levels: lines?.value == null ? const {} : shown.pivots,
                    lines: shown.among(lines?.value),
                    zoomed: zoomed,
                    howToDraw: drawn == null
                        ? null
                        : 'Pour tracer : cliquez « ${line == null ? 'Tracer la résistance' : 'Retracer'} » '
                              '(touche T), puis deux points sur le graphique.',
                  ),
                  if (drawn != null)
                    SaveState(
                      notifier: drawnLinesProvider,
                      chart: chart,
                      empty:
                          'Deux clics tracent la résistance ; chaque bout se déplace ensuite. Pour '
                          'régler le détecteur, tracez avant de répondre.',
                    ),
                  if (_drawing?.isSupport ?? false)
                    Text(
                      _drawing == DrawnSlot.support
                          ? 'Support : le bas de la consolidation, en deux clics. L\'aimant prend le '
                                'bas des corps.'
                          : 'Support large : plus bas ou plus long que la consolidation, si besoin, '
                                'en deux clics. L\'aimant prend le bas des corps.',
                      style: muted,
                    ),
                  for (final slot in supports.keys) _supportState(chart, slot),
                  if (drawn != null && !keepsSupports)
                    Text('Les supports se traceront quand le serveur les gardera.', style: muted),
                  if (line?.blind case final blind?) Text(_lineMark(blind), style: muted),
                  if (lines?.error case final e?)
                    Text(
                      'Droites du moteur indisponibles : ${_words(e)} Les pivots s\'affichent avec '
                      'elles.',
                      style: muted,
                    ),
                  if (lines?.value case final known?)
                    EngineLinePicker(bars: chart.bars, lines: known)
                  else if (judged)
                    Text('Droites et pivots du moteur : chargement…', style: muted)
                  else
                    Text(
                      'Les droites et les pivots du moteur apparaissent après la réponse.',
                      style: muted,
                    ),
                ],
              ),
            ),
            Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 14,
                children: [
                  Text(
                    'L\'achèteriez-vous le ${Fr.date(chart.session)} ?',
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                  if (label == null) const DrawFirstHint(),
                  AnswerRow(chosen: label?.answer, onAnswer: _answer),
                  if (label != null) Text(_labelMark(label.blind), style: muted),
                  NoteEditor(chart: chart, enabled: notes != null, onLeft: _focus.requestFocus),
                ],
              ),
            ),
          ],
        ),
        if (judged)
          Panel(
            title: 'Ce que le moteur mesure',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 10,
              children: [
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 560),
                  child: SetupDetails(chart: chart, measures: widget.measures),
                ),
                TextButton(
                  onPressed: () => context.go(DayPage.of(chart.instrumentId, chart.session)),
                  child: const Text('Voir ce qui s\'est passé à D'),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

/// The day shown and the days beside, on the same stock.
class _Days extends StatelessWidget {
  const _Days({required this.chart, required this.reviewed, required this.onChanged});

  final SetupChart chart;
  final DateTime reviewed;
  final ValueChanged<DateTime?> onChanged;

  @override
  Widget build(BuildContext context) {
    final previous = chart.previousSession, next = chart.nextSession;
    final last = chart.bars.lastOrNull?.bar.time;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            OutlinedButton.icon(
              onPressed: previous == null ? null : () => onChanged(previous),
              icon: const Icon(Icons.chevron_left, size: 18),
              label: const Text('Jour précédent'),
            ),
            Text(
              'D = ${Fr.date(chart.session)}',
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            OutlinedButton.icon(
              onPressed: next == null ? null : () => onChanged(next),
              iconAlignment: IconAlignment.end,
              icon: const Icon(Icons.chevron_right, size: 18),
              label: const Text('Jour suivant'),
            ),
            if (chart.session != reviewed)
              TextButton(
                onPressed: () => onChanged(reviewed),
                child: Text('Revenir au ${Fr.date(reviewed)}'),
              ),
          ],
        ),
        Text(
          [
            if (last != null) 'Dernière bougie : ${Fr.date(last)}.',
            'Réponse, étiquettes, commentaire et tracé s\'enregistrent pour le '
                '${Fr.date(chart.session)}.',
            if (next != null)
              'Le jour suivant montre la bougie de D : répondre ensuite pour D n\'est plus à '
                  'l\'aveugle.',
          ].join(' '),
          style: TextStyle(fontSize: 12, color: context.noam.muted),
        ),
      ],
    );
  }
}
