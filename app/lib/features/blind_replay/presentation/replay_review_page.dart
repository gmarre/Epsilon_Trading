import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/lab/replay_models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../laboratory/domain/resistance.dart';
import '../../laboratory/presentation/lab_page_frame.dart' show LabCheckbox, LabView;
import '../../laboratory/presentation/resistance_chart.dart';
import '../../laboratory/presentation/setup_chart.dart';
import '../../laboratory/presentation/setup_sheet.dart' show magnetProvider;
import '../data/replay_providers.dart';
import 'intraday_chart.dart';

/// The replay review (D88, ADR 0106): the list of the replays, or one of them.
class ReplayReviewPage extends ConsumerWidget {
  const ReplayReviewPage({super.key, this.id});

  static const path = '/labo/rejeu';
  static String of([String? id]) => id == null ? path : '$path?id=${Uri.encodeQueryComponent(id)}';

  final String? id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    return PageFrame(
      children: [
        PageHeader(
          title: 'Revue en rejeu',
          below: Text(
            'Un titre avance séance par séance, sans jamais montrer la suite. Une résistance '
            'tracée arme une alerte : chaque séance où elle l\'est se rejoue en bougies de 5 '
            'minutes, jusqu\'au franchissement. Entraînement seulement, aucun résultat de trade.',
            style: TextStyle(fontSize: 13, color: context.noam.muted),
          ),
        ),
        if (illustrative)
          const NoticeBanner(
            info: true,
            child: Text(
              'Données fabriquées : bougies inventées et serveur joué par l\'application, en '
              'attendant la route du moteur (ADR 0106). Les marques durent tant que l\'application '
              'reste ouverte.',
            ),
          ),
        if (id case final id?) _ReplayScreen(key: ValueKey(id), id: id) else const _ReplayList(),
      ],
    );
  }
}

class _ReplayList extends ConsumerWidget {
  const _ReplayList();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    return LabView(
      value: ref.watch(replayListProvider),
      onRetry: () => ref.invalidate(replayListProvider),
      data: (replays) => Panel(
        title: '${replays.length} titres à rejouer',
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final r in replays)
              InkWell(
                onTap: () => context.go(ReplayReviewPage.of(r.id)),
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  child: Row(
                    spacing: 16,
                    children: [
                      SizedBox(
                        width: 80,
                        child: Text(r.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                      ),
                      SizedBox(width: 50, child: Text('${r.year}', style: muted)),
                      Expanded(
                        child: Text(
                          '${r.status.label} · ${r.revealed}/${r.sessions} séances',
                          style: muted,
                        ),
                      ),
                      Icon(Icons.chevron_right, size: 18, color: context.noam.muted),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// True while the keys typed go to a text field.
bool _isTyping() =>
    FocusManager.instance.primaryFocus?.context?.findAncestorWidgetOfExactType<EditableText>() !=
    null;

enum _Gesture {
  none,
  drawing(DrawnSlot.resistance),
  support(DrawnSlot.support),
  widerSupport(DrawnSlot.widerSupport),
  picking,
  stop,
  entry;

  const _Gesture([this.slot]);

  /// The line it draws, if any.
  final DrawnSlot? slot;
}

/// A price typed the French way or not: « 12,34 », « 12.34 ».
double? parsePrice(String text) =>
    double.tryParse(text.replaceAll(RegExp(r'[\s\u00a0\u202f]'), '').replaceAll(',', '.'));

String _price(double v) => v.toStringAsFixed(2).replaceAll('.', ',');

/// « 12,34 aimanté » or « 12,34 libre ».
String _end(DrawnEnd e) => [
  _price(e.point.price),
  ?switch (e.snapped) {
    true => 'aimanté',
    false => 'libre',
    null => null,
  },
].join(' ');

class _ReplayScreen extends ConsumerStatefulWidget {
  const _ReplayScreen({super.key, required this.id});

  final String id;

  @override
  ConsumerState<_ReplayScreen> createState() => _ReplayScreenState();
}

class _ReplayScreenState extends ConsumerState<_ReplayScreen> {
  final _focus = FocusNode(debugLabel: 'replay');
  final _comment = TextEditingController();
  final _entryPrice = TextEditingController();
  final _stop = TextEditingController();

  /// The stop of an anticipation being placed (D90).
  final _anticipationStop = TextEditingController();
  _Gesture _gesture = _Gesture.none;
  bool _zoomed = false;
  bool _onLine = true;
  LinePoint? _pointed;

  /// The candle of the entry being chosen, before it is sent.
  int? _entryBar;

  ReplayController get _controller => ref.read(replayProvider(widget.id).notifier);
  ReplayState? get _state => ref.read(replayProvider(widget.id)).value;

  @override
  void dispose() {
    _focus.dispose();
    _comment.dispose();
    _entryPrice.dispose();
    _stop.dispose();
    _anticipationStop.dispose();
    super.dispose();
  }

  /// Runs a call of the controller, the screen showing that it is out, then its refusal if any.
  Future<bool> _call(Future<bool> Function(ReplayController c) call) async {
    final out = call(_controller);
    if (mounted) setState(() {});
    final ok = await out;
    if (mounted) setState(() {});
    return ok;
  }

  void _set(_Gesture g) {
    _focus.requestFocus();
    setState(() {
      _gesture = _gesture == g ? _Gesture.none : g;
      _pointed = null;
      if (_gesture != _Gesture.entry) _entryBar = null;
      if (_gesture != _Gesture.stop) _anticipationStop.clear();
    });
  }

  Future<void> _next() async {
    _focus.requestFocus();
    setState(() {
      _gesture = _Gesture.none;
      _entryBar = null;
    });
    await _call((c) => c.next());
  }

  Future<void> _mark(ReplayMarkKind kind, DateTime? session, {(DrawnEnd, DrawnEnd)? line}) async {
    if (session == null) return;
    _focus.requestFocus();
    setState(() => _gesture = _Gesture.none);
    await _call((c) => c.mark(NewReplayMark(kind: kind, session: session, line: line)));
  }

  /// The two clicks of a line are done: a resistance arms an alert, the low of the consolidation
  /// too (its break), a wider support is kept by itself.
  Future<void> _drawn(DateTime? session, DrawnSlot slot, DrawnEnd a, DrawnEnd b) async {
    if (!slot.isSupport) return _mark(ReplayMarkKind.resistance, session, line: (a, b));
    if (session == null) return;
    _focus.requestFocus();
    setState(() => _gesture = _Gesture.none);
    await _call((c) => c.mark(NewReplayMark.support(session: session, slot: slot, line: (a, b))));
  }

  /// « J'achète ici » on the current session, entry at the next open, with the stop placed.
  Future<void> _anticipate(ReplayState s) async {
    final stop = parsePrice(_anticipationStop.text), session = s.current;
    if (stop == null || session == null) return;
    _focus.requestFocus();
    final ok = await _call((c) => c.mark(NewReplayMark.anticipation(session: session, stop: stop)));
    if (ok && mounted) {
      setState(() {
        _gesture = _Gesture.none;
        _anticipationStop.clear();
      });
    }
  }

  Future<void> _saveComment() async {
    final text = _comment.text.trim(), state = _state;
    if (text.isEmpty || state?.current == null) return;
    final ok = await _call(
      (c) =>
          c.mark(NewReplayMark(kind: ReplayMarkKind.note, session: state!.current!, comment: text)),
    );
    if (ok) _comment.clear();
    _focus.requestFocus();
  }

  /// The candle clicked and a price inside it: the level of the line when it crosses the candle
  /// and the magnet is on.
  void _pick(IntradayReplay day, double? linePrice, int index, double price) {
    final bar = day.bars[index];
    final inside = linePrice != null && linePrice >= bar.low && linePrice <= bar.high;
    final chosen = _onLine && inside
        ? linePrice
        : ((price.clamp(bar.low, bar.high) * 100).roundToDouble() / 100);
    setState(() {
      _entryBar = index;
      _entryPrice.text = _price(chosen);
      _stop.text = _price(day.lowThrough(index)!);
    });
  }

  Future<void> _enter(IntradayReplay day) async {
    final i = _entryBar, price = parsePrice(_entryPrice.text), stop = parsePrice(_stop.text);
    if (i == null || price == null || stop == null) return;
    _focus.requestFocus();
    final ok = await _call(
      (c) => c.decide(IntradayDecision.entry(time: day.bars[i].time, price: price, stop: stop)),
    );
    if (ok && mounted) {
      setState(() {
        _entryBar = null;
        _gesture = _Gesture.none;
      });
    }
  }

  /// « J'entre ici » at the crossing: the server takes its candle and the line passed by a tick.
  Future<void> _enterHere() async {
    _focus.requestFocus();
    setState(() {
      _entryBar = null;
      _gesture = _Gesture.none;
    });
    await _call((c) => c.decide(const IntradayDecision.here()));
  }

  Future<void> _advance() async {
    _focus.requestFocus();
    setState(() {
      _gesture = _Gesture.none;
      _entryBar = null;
    });
    await _call((c) => c.advance());
  }

  Future<void> _disarm(ReplayAlert alert) async {
    _focus.requestFocus();
    await _call((c) => c.disarm(alert.id));
  }

  Future<void> _noEntry([NoEntryReason? reason]) async {
    _focus.requestFocus();
    setState(() {
      _entryBar = null;
      _gesture = _Gesture.none;
    });
    await _call((c) => c.decide(IntradayDecision.noEntry(reason: reason)));
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent || _isTyping()) return KeyEventResult.ignored;
    final keyboard = HardwareKeyboard.instance;
    if (keyboard.isControlPressed || keyboard.isMetaPressed || keyboard.isAltPressed) {
      return KeyEventResult.ignored;
    }
    final state = _state;
    if (state == null) return KeyEventResult.ignored;
    final day = state.intraday;
    switch (event.logicalKey) {
      case LogicalKeyboardKey.arrowRight:
        _next();
      case LogicalKeyboardKey.escape:
        setState(() {
          _gesture = _Gesture.none;
          _entryBar = null;
          _pointed = null;
          _anticipationStop.clear();
        });
      case LogicalKeyboardKey.keyZ when day == null:
        setState(() => _zoomed = !_zoomed);
      case LogicalKeyboardKey.keyC when day == null:
        _set(_Gesture.picking);
      case LogicalKeyboardKey.keyT when day == null && !state.done:
        _set(_Gesture.drawing);
      case LogicalKeyboardKey.keyS when day == null && !state.done:
        _mark(ReplayMarkKind.setupReady, state.current);
      case LogicalKeyboardKey.keyB when day == null && !state.done:
        _set(_Gesture.support);
      case LogicalKeyboardKey.keyL when day == null && !state.done:
        _set(_Gesture.widerSupport);
      case LogicalKeyboardKey.keyR when day == null:
        _mark(ReplayMarkKind.missed, state.current);
      case LogicalKeyboardKey.keyA when day == null && !state.done:
        _set(_Gesture.stop);
      case LogicalKeyboardKey.enter || LogicalKeyboardKey.numpadEnter
          when day == null && _gesture == _Gesture.stop && _anticipationStop.text.isNotEmpty:
        _anticipate(state);
      case LogicalKeyboardKey.keyV when day != null && !day.awaitingDecision:
        _advance();
      case LogicalKeyboardKey.keyE when day != null && day.awaitingDecision:
        _enterHere();
      case LogicalKeyboardKey.keyE when day != null && day.bars.isNotEmpty:
        _set(_Gesture.entry);
      case LogicalKeyboardKey.keyN when day != null:
        _noEntry();
      case LogicalKeyboardKey.enter || LogicalKeyboardKey.numpadEnter
          when day != null && _entryBar != null:
        _enter(day);
      default:
        return KeyEventResult.ignored;
    }
    return KeyEventResult.handled;
  }

  @override
  Widget build(BuildContext context) {
    final value = ref.watch(replayProvider(widget.id));
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    return Focus(
      focusNode: _focus,
      autofocus: true,
      onKeyEvent: _onKey,
      child: LabView(
        value: value,
        onRetry: () => ref.invalidate(replayProvider(widget.id)),
        data: (s) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 16,
          children: [
            _header(s),
            if (_controller.error case final message?) NoticeBanner(child: Text(message)),
            ResponsiveRow(
              flex: const [7, 3],
              minWidths: const [560, 300],
              children: [s.intraday == null ? _daily(s) : _intraday(s, s.intraday!), _marks(s)],
            ),
            Text(
              s.intraday == null
                  ? 'Clavier : → séance suivante, T tracer la résistance (deux clics, arme '
                        'l\'alerte), S setup prêt, C début de consolidation (puis un clic), B bas '
                        'de la consolidation, L support large (deux clics), R raté / trop tard, A '
                        'anticipation (puis un clic pour le stop, Entrée), Z zoom sur les '
                        '${ResistanceChart.zoomSessions} dernières séances, Échap pour annuler.'
                  : 'Clavier : V avancer jusqu\'à l\'alerte, → bougie suivante ; au franchissement, '
                        'E j\'entre ici ou N pas d\'entrée (raison facultative d\'un clic). Hors '
                        'franchissement, E puis un clic choisit une bougie, Entrée valide. Échap pour '
                        'annuler.',
              style: muted,
            ),
          ],
        ),
      ),
    );
  }

  Widget _header(ReplayState s) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    return Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 12,
      runSpacing: 8,
      children: [
        TextButton.icon(
          onPressed: () => context.go(ReplayReviewPage.of()),
          icon: const Icon(Icons.list, size: 18),
          label: const Text('Tous les rejeux'),
        ),
        Text.rich(
          TextSpan(
            text: s.symbol,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
            children: [
              TextSpan(
                text:
                    '  séance ${s.revealed}/${s.sessions}'
                    '${s.current == null ? '' : ' · dernière bougie ${Fr.date(s.current!)}'}',
                style: muted,
              ),
            ],
          ),
        ),
      ],
    );
  }

  List<ChartMarker> _markers(ReplayState s) => [
    for (final m in s.marks)
      if (m.kind.symbol.isNotEmpty)
        (
          session: m.session,
          sign: m.kind.symbol,
          color: switch (m.kind) {
            ReplayMarkKind.setupReady || ReplayMarkKind.resistance => drawnLineColor(context),
            ReplayMarkKind.missed => context.noam.loss,
            ReplayMarkKind.consolidationStart => context.noam.accent,
            ReplayMarkKind.anticipation => context.noam.gain,
            ReplayMarkKind.support || ReplayMarkKind.note => context.noam.muted,
          },
        ),
  ];

  Widget _daily(ReplayState s) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    final magnet = ref.watch(magnetProvider);
    final resistance = s.resistance;
    final busy = _controller.busy;
    final canMark = !s.done && !s.trial && s.current != null;
    final setupToday = s.marks.any(
      (m) => m.kind == ReplayMarkKind.setupReady && m.session == s.current,
    );
    final c = context.noam;
    final anticipation = s.marks
        .where((m) => m.kind == ReplayMarkKind.anticipation && m.session == s.current)
        .lastOrNull;
    final placed = parsePrice(_anticipationStop.text);
    final supports = s.supports;
    final supportTomorrow = switch (supports[DrawnSlot.support]) {
      null => null,
      (final a, final b) => lineAtD(s.bars, a.point, b.point),
    };
    final guides = <ChartGuide>[
      if (_gesture == _Gesture.stop) ...[
        if (_consolidationLow(s) case final low?) (price: low, name: 'bas conso.', color: c.muted),
        if (placed != null) (price: placed, name: 'stop A', color: c.loss),
      ] else if (anticipation?.stop case final stop?)
        (price: stop, name: 'stop A', color: c.loss),
    ];
    return Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              FilledButton.icon(
                onPressed: s.done || s.trial || busy ? null : _next,
                iconAlignment: IconAlignment.end,
                icon: const Icon(Icons.arrow_forward, size: 18),
                label: Text(
                  s.watching && s.nextSession != null
                      ? 'Séance du ${Fr.date(s.nextSession!)} en 5 min'
                      : 'Séance suivante',
                ),
              ),
              OutlinedButton(
                onPressed: canMark ? () => _set(_Gesture.picking) : null,
                child: Text(
                  _gesture == _Gesture.picking
                      ? 'Annuler (cliquez une bougie)'
                      : 'Début de consolidation',
                ),
              ),
              OutlinedButton(
                onPressed: canMark ? () => _set(_Gesture.drawing) : null,
                child: Text(
                  _gesture == _Gesture.drawing
                      ? 'Annuler le tracé'
                      : (resistance == null ? 'Tracer la résistance' : 'Retracer la résistance'),
                ),
              ),
              OutlinedButton(
                onPressed: canMark && !setupToday
                    ? () => _mark(ReplayMarkKind.setupReady, s.current)
                    : null,
                child: Text(setupToday ? 'Setup prêt (noté)' : 'Setup prêt'),
              ),
              for (final g in const [_Gesture.support, _Gesture.widerSupport])
                OutlinedButton(
                  onPressed: canMark ? () => _set(g) : null,
                  child: Text(
                    _gesture == g
                        ? 'Annuler le ${g.slot!.label}'
                        : '${supports.containsKey(g.slot) ? 'Retracer' : 'Tracer'} '
                              'le ${g.slot!.label}',
                  ),
                ),
              OutlinedButton(
                onPressed: canMark ? () => _mark(ReplayMarkKind.missed, s.current) : null,
                child: const Text('Raté / trop tard'),
              ),
              OutlinedButton(
                onPressed: canMark ? () => _set(_Gesture.stop) : null,
                child: Text(
                  _gesture == _Gesture.stop
                      ? 'Annuler l\'anticipation'
                      : (anticipation == null ? 'Anticipation' : 'Reprendre l\'anticipation'),
                ),
              ),
              OutlinedButton.icon(
                onPressed: () => setState(() => _zoomed = !_zoomed),
                icon: Icon(_zoomed ? Icons.zoom_out : Icons.zoom_in, size: 18),
                label: Text(
                  _zoomed ? 'Vue entière' : '${ResistanceChart.zoomSessions} dernières séances',
                ),
              ),
              LabCheckbox(
                label: 'Aimanter sur les corps',
                value: magnet,
                onChanged: (v) => ref.read(magnetProvider.notifier).set(v),
              ),
            ],
          ),
          if (_gesture == _Gesture.picking || _gesture == _Gesture.stop)
            _PickChart(
              bars: s.bars,
              zoomed: _zoomed,
              markers: _markers(s),
              guides: guides,
              supports: _points(supports),
              pointed: _pointed,
              onHover: (p) => setState(() => _pointed = p),
              onPicked: (p) => _gesture == _Gesture.picking
                  ? _mark(ReplayMarkKind.consolidationStart, p.session)
                  : setState(() => _anticipationStop.text = _price(p.price)),
            )
          else
            ResistanceChart(
              bars: s.bars,
              drawn: resistance?.line,
              supports: supports,
              drawing: _gesture.slot,
              magnet: magnet,
              onDrawn: canMark ? (slot, a, b) => _drawn(s.current, slot, a, b) : null,
              markers: _markers(s),
              guides: guides,
              slotLabel: 'demain',
              zoomed: _zoomed,
              howToDraw: canMark
                  ? 'Pour tracer : cliquez « Tracer la résistance » (touche T), puis deux points '
                        'sur le graphique. Le trait arme une alerte.'
                  : null,
            ),
          for (final cross in s.crossings)
            if (cross.direction == AlertDirection.down)
              NoticeBanner(
                child: Text(
                  'Bas de la consolidation cassé ce jour : plus bas à ${_price(cross.threshold)} '
                  'ou dessous (la ligne à ${_price(cross.level)}). Setup invalidé ; retracez ou '
                  'désarmez la résistance s\'il y a lieu.',
                ),
              ),
          if (s.alerts.isNotEmpty) _alerts(s),
          if (_gesture == _Gesture.stop && placed != null)
            Wrap(
              spacing: 10,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text('J\'achète ici, entrée ${AnticipationEntry.nextOpen.label}'),
                SizedBox(
                  width: 110,
                  child: TextField(
                    controller: _anticipationStop,
                    decoration: const InputDecoration(labelText: 'Stop'),
                    onChanged: (_) => setState(() {}),
                    onSubmitted: (_) => _anticipate(s),
                  ),
                ),
                FilledButton(
                  onPressed: busy ? null : () => _anticipate(s),
                  child: const Text('Valider l\'anticipation'),
                ),
              ],
            ),
          Text(switch (_gesture) {
            _ when s.done => 'Fin du rejeu : toute la fenêtre est révélée.',
            _Gesture.support => 'Support : le bas de la consolidation, en deux clics. L\'aimant prend le bas des corps.',
            _Gesture.widerSupport =>
              'Support large : plus bas ou plus long que la consolidation, si besoin, en deux '
                  'clics. L\'aimant prend le bas des corps.',
            _Gesture.picking => 'Cliquez la bougie où la consolidation commence.',
            _Gesture.stop when placed == null =>
              'Anticipation : « j\'achète ici, pendant la consolidation », entrée à l\'ouverture '
                  'suivante. Cliquez le niveau du stop, sous le bas de la consolidation.'
                  '${supportTomorrow == null ? '' : ' Votre support vaut ${_price(supportTomorrow)} demain.'}',
            _Gesture.stop =>
              'Le stop se modifie dans le champ ou d\'un autre clic ; Entrée pour valider.',
            _ when anticipation != null =>
              'Anticipation enregistrée : entrée à l\'ouverture suivante, stop '
                  '${_price(anticipation.stop!)}.',
            _ when s.trial =>
              'Rejeu d\'essai, ouvert avant les alertes : mis de côté, il se lit seulement.',
            _Gesture.drawing =>
              'Deux clics tracent la résistance ; elle arme une alerte, active de séance en '
                  'séance jusqu\'au franchissement ou jusqu\'à ce que vous la désarmiez.',
            _ when s.watching =>
              'Alerte armée : → ouvre la séance suivante en bougies de 5 minutes, vide, à 09:30. '
                  '« Setup prêt » reste un jugement, il n\'ouvre rien seul.',
            _ => 'Aucune marque aujourd\'hui vaut « pas encore ».',
          }, style: muted),
        ],
      ),
    );
  }

  static Map<DrawnSlot, (LinePoint, LinePoint)> _points(
    Map<DrawnSlot, (DrawnEnd, DrawnEnd)> lines,
  ) => {for (final MapEntry(:key, :value) in lines.entries) key: (value.$1.point, value.$2.point)};

  /// The low from the last start of consolidation to the current session, a guide for the stop.
  static double? _consolidationLow(ReplayState s) {
    final start = s.marks
        .where((m) => m.kind == ReplayMarkKind.consolidationStart)
        .map((m) => m.session)
        .fold<DateTime?>(null, (a, b) => a == null || b.isAfter(a) ? b : a);
    if (start == null) return null;
    final lows = [
      for (final b in s.bars)
        if (!b.bar.time.isBefore(start)) b.bar.low,
    ];
    return lows.isEmpty ? null : lows.reduce(math.min);
  }

  Widget _intraday(ReplayState s, IntradayReplay day) {
    final c = context.noam, muted = TextStyle(fontSize: 12, color: c.muted);
    final setup = s.resistance?.line ?? s.openSetup?.line;
    final breakout = day.breakout;
    final up = s.alerts.where((a) => a.direction == AlertDirection.up).firstOrNull;
    final linePrice = breakout?.level ?? up?.level;
    final consolidationLow = [
      for (final c in day.crossings)
        if (c.direction == AlertDirection.down) c.level,
      for (final a in s.alerts)
        if (a.direction == AlertDirection.down && a.level != null) a.level!,
    ].firstOrNull;
    final yesterday = s.bars.lastOrNull?.bar;
    final decision = day.decision;
    final draft = _entryBar;
    final draftPrice = parsePrice(_entryPrice.text);
    final stop = draft != null ? parsePrice(_stop.text) : decision?.stop;
    final kept = decision?.kind == DecisionKind.entry
        ? day.bars.indexWhere((b) => b.time == decision!.time)
        : -1;
    final busy = _controller.busy;
    final levels = <IntradayLevel>[
      if (linePrice != null)
        (price: linePrice, name: 'résistance', color: drawnLineColor(context), dashed: false),
      if (consolidationLow != null)
        (price: consolidationLow, name: 'bas conso.', color: c.muted, dashed: false),
      if (yesterday != null) ...[
        (price: yesterday.high, name: 'haut veille', color: c.muted, dashed: true),
        (price: yesterday.close, name: 'clôt. veille', color: c.muted, dashed: true),
      ],
      if (day.lowThrough(day.bars.length - 1) case final low?)
        (price: low, name: 'bas du jour', color: c.text, dashed: true),
      if (stop != null) (price: stop, name: 'stop', color: c.loss, dashed: false),
    ];
    final last = day.bars.lastOrNull;
    return Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Text(
            'Séance du ${Fr.date(day.session)} en 5 minutes · ${day.bars.length}/${day.slots} '
            'bougies${last == null ? '' : ' · dernière à ${marketTime(last.time)}'}',
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              if (decision != null)
                FilledButton.icon(
                  onPressed: busy ? null : _next,
                  iconAlignment: IconAlignment.end,
                  icon: const Icon(Icons.arrow_forward, size: 18),
                  label: const Text('Fermer la séance'),
                )
              else if (day.awaitingDecision)
                FilledButton(
                  onPressed: busy ? null : _enterHere,
                  child: const Text('J\'entre ici (E)'),
                )
              else ...[
                FilledButton.icon(
                  onPressed: busy ? null : _advance,
                  iconAlignment: IconAlignment.end,
                  icon: const Icon(Icons.fast_forward, size: 18),
                  label: const Text('Avancer jusqu\'à l\'alerte'),
                ),
                OutlinedButton(
                  onPressed: busy ? null : _next,
                  child: Text(day.bars.isEmpty ? '09:30' : 'Bougie suivante'),
                ),
              ],
              OutlinedButton(
                onPressed: day.bars.isEmpty || decision != null ? null : () => _set(_Gesture.entry),
                child: Text(
                  _gesture == _Gesture.entry ? 'Annuler l\'entrée' : 'Entrée sur une autre bougie',
                ),
              ),
              OutlinedButton(onPressed: busy ? null : _noEntry, child: const Text('Pas d\'entrée')),
              LabCheckbox(
                label: 'Aimanter sur ma ligne',
                value: _onLine,
                onChanged: (v) => setState(() => _onLine = v),
              ),
            ],
          ),
          if (breakout != null)
            NoticeBanner(
              info: true,
              child: Text(
                'Résistance franchie à ${marketTime(breakout.time!)} : un plus haut à '
                '${_price(breakout.threshold)} ou plus (la ligne à ${_price(breakout.level)} et '
                'un tick). E : j\'entre ici ; N : pas d\'entrée, avec sa raison.',
              ),
            ),
          for (final cross in day.crossings)
            if (cross.direction == AlertDirection.down)
              NoticeBanner(
                child: Text(
                  'Bas de la consolidation cassé à ${marketTime(cross.time!)} (sous '
                  '${_price(cross.level)}) : setup invalidé. Désarmez la résistance, ou avancez ; '
                  'vous pourrez retracer à la clôture.',
                ),
              ),
          if (s.alerts.isNotEmpty) _alerts(s),
          IntradayChart(
            bars: day.bars,
            slots: day.slots,
            levels: levels,
            entry: draft != null && draftPrice != null
                ? (draft, draftPrice)
                : (kept >= 0 ? (kept, decision!.price!) : null),
            onPick: _gesture == _Gesture.entry
                ? (i, price) => _pick(day, linePrice, i, price)
                : null,
          ),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text('Pas d\'entrée, raison :', style: muted),
              for (final r in NoEntryReason.values)
                ChoiceChip(
                  label: Text(r.label),
                  selected: decision?.kind == DecisionKind.noEntry && decision?.reason == r,
                  onSelected: busy ? null : (_) => _noEntry(r),
                ),
            ],
          ),
          if (draft != null)
            Wrap(
              spacing: 10,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text('Entrée sur la bougie de ${marketTime(day.bars[draft].time)}'),
                SizedBox(
                  width: 110,
                  child: TextField(
                    controller: _entryPrice,
                    decoration: const InputDecoration(labelText: 'Prix'),
                    onChanged: (_) => setState(() {}),
                    onSubmitted: (_) => _enter(day),
                  ),
                ),
                SizedBox(
                  width: 110,
                  child: TextField(
                    controller: _stop,
                    decoration: const InputDecoration(labelText: 'Stop'),
                    onChanged: (_) => setState(() {}),
                    onSubmitted: (_) => _enter(day),
                  ),
                ),
                FilledButton(
                  onPressed: busy ? null : () => _enter(day),
                  child: const Text('Valider l\'entrée'),
                ),
              ],
            ),
          Text(switch (decision) {
            _ when draft != null =>
              'Stop par défaut : plus bas du jour connu jusqu\'à cette bougie '
                  '(${_price(day.lowThrough(draft)!)}). Il se modifie avant de valider.',
            _ when _gesture == _Gesture.entry => 'Cliquez la bougie et le niveau de l\'entrée.',
            null when day.awaitingDecision =>
              'Stop par défaut : plus bas du jour connu jusqu\'à la bougie du franchissement '
                  '(${_price(day.lowThrough(day.bars.length - 1)!)}). Après la décision, rien '
                  'n\'est montré de plus en 5 minutes.',
            null =>
              '« Avancer jusqu\'à l\'alerte » révèle les bougies une à une et s\'arrête sur la '
                  'première qui franchit une alerte (jamais avant 09:35 pour la résistance) ; sans '
                  'franchissement, la séance se termine et sa bougie journalière apparaît.',
            IntradayDecision(kind: DecisionKind.noEntry) =>
              'Pas d\'entrée${decision.reason == null ? '' : ' (${decision.reason!.label.toLowerCase()})'}, '
                  'décidé après ${decision.revealed} bougies. → ferme la séance et révèle sa bougie '
                  'journalière.',
            final d =>
              'Entrée à ${_price(d.price!)} à ${marketTime(d.time!)}, stop ${_price(d.stop!)}, '
                  'décidée après ${d.revealed} bougies. → ferme la séance et révèle sa bougie '
                  'journalière ; la suite en 5 minutes n\'est pas montrée.',
          }, style: muted),
          Text('Contexte journalier', style: muted),
          SetupChartView(
            bars: s.bars,
            drawn: setup == null ? null : (setup.$1.point, setup.$2.point),
            supports: _points(s.supports),
            markers: _markers(s),
            slotLabel: 'ce jour',
            height: 200,
            first: (s.bars.length - ResistanceChart.zoomSessions).clamp(0, s.bars.length - 1),
          ),
        ],
      ),
    );
  }

  /// The armed alerts, each with its level of the session watched and a way to disarm it.
  Widget _alerts(ReplayState s) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    final busy = _controller.busy;
    final watched = s.intraday == null ? 'demain' : 'ce jour';
    return Wrap(
      spacing: 10,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        for (final a in s.alerts) ...[
          Text(
            'Alerte armée : ${a.direction.label}'
            '${a.level == null ? '' : ' à ${_price(a.level!)} $watched (déclenche à '
                      '${_price(a.threshold!)})'}',
            style: muted,
          ),
          TextButton(
            onPressed: busy || s.trial ? null : () => _disarm(a),
            child: const Text('Désarmer'),
          ),
        ],
      ],
    );
  }

  Widget _marks(ReplayState s) {
    final muted = TextStyle(fontSize: 12, color: context.noam.muted);
    final busy = _controller.busy;
    return Panel(
      title: 'Marques',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          TextField(
            controller: _comment,
            maxLength: 2000,
            minLines: 2,
            maxLines: 6,
            decoration: InputDecoration(
              labelText: 'Commentaire libre',
              helperText: s.current == null ? null : 'Enregistré au ${Fr.date(s.current!)}',
            ),
            onChanged: (_) => setState(() {}),
          ),
          Align(
            alignment: Alignment.centerLeft,
            child: OutlinedButton(
              onPressed: busy || _comment.text.trim().isEmpty ? null : _saveComment,
              child: const Text('Enregistrer le commentaire'),
            ),
          ),
          if (s.marks.isEmpty)
            Text('Aucune marque. Un jour sans marque vaut « pas encore ».', style: muted)
          else
            for (final m in s.marks.reversed)
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 8,
                children: [
                  Expanded(
                    child: Text.rich(
                      TextSpan(
                        text:
                            '${Fr.date(m.session)}  '
                            '${m.slot == DrawnSlot.widerSupport ? 'Support large' : m.kind.label}'
                            '${s.alertOf(m) == null ? '' : ' · alerte armée'}',
                        style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                        children: [
                          if (m.line case (final a, final b)?)
                            TextSpan(text: '\nTrait ${_end(a)} → ${_end(b)}', style: muted),
                          if (m.stop case final stop?)
                            TextSpan(
                              text: '\nEntrée ${m.entry?.label ?? ''}, stop ${_price(stop)}',
                              style: muted,
                            ),
                          if (m.comment.isNotEmpty) TextSpan(text: '\n${m.comment}', style: muted),
                          TextSpan(
                            text: '\nPosée à la séance ${m.position}/${s.sessions}',
                            style: muted,
                          ),
                        ],
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Effacer la marque',
                    onPressed: busy || s.trial || m.id == s.intraday?.setupMarkId
                        ? null
                        : () async {
                            await _call((c) => c.unmark(m.id));
                            _focus.requestFocus();
                          },
                    icon: const Icon(Icons.delete_outline, size: 18),
                  ),
                ],
              ),
        ],
      ),
    );
  }
}

/// The daily chart while a candle or a level is chosen: the point under the pointer is ringed, a
/// click takes it.
class _PickChart extends StatelessWidget {
  const _PickChart({
    required this.bars,
    required this.zoomed,
    required this.markers,
    required this.pointed,
    required this.onHover,
    required this.onPicked,
    this.supports = const {},
    this.guides = const [],
  });

  final List<SetupBar> bars;
  final bool zoomed;
  final List<ChartMarker> markers;
  final List<ChartGuide> guides;
  final Map<DrawnSlot, (LinePoint, LinePoint)> supports;
  final LinePoint? pointed;
  final ValueChanged<LinePoint?> onHover;

  /// The session under the pointer and its exact price, to the cent.
  final ValueChanged<LinePoint> onPicked;

  static const _height = 420.0;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final named = constraints.maxWidth >= 560;
      final first = zoomed
          ? (bars.length - ResistanceChart.zoomSessions).clamp(0, bars.length - 1)
          : 0;
      final s = SetupScale(bars, Size(constraints.maxWidth, _height), named: named, first: first);
      LinePoint at(Offset p) {
        final b = bars[s.barAt(p.dx)];
        final price = (s.priceAt(p.dy.clamp(0, s.bottom)) * 100).roundToDouble() / 100;
        return (session: b.bar.time, price: math.max(price, 0.01));
      }

      return MouseRegion(
        cursor: SystemMouseCursors.precise,
        onHover: (e) => onHover(at(e.localPosition)),
        onExit: (_) => onHover(null),
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTapUp: (d) => onPicked(at(d.localPosition)),
          child: SetupChartView(
            bars: bars,
            markers: markers,
            guides: guides,
            supports: supports,
            pointed: pointed,
            named: named,
            height: _height,
            first: first,
            slotLabel: 'demain',
          ),
        ),
      );
    },
  );
}
