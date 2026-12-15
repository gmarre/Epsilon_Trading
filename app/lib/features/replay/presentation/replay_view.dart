import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/format/fr_format.dart';
import '../../../core/layout/breakpoints.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';
import '../../../core/widgets/panel.dart';
import '../domain/replay_timeline.dart';
import 'replay_chart.dart';
import 'replay_panels.dart';

/// The player of a trade: transport, chart, and the state of the position at the cursor.
class ReplayView extends StatefulWidget {
  const ReplayView({super.key, required this.replay});

  final TradeReplay replay;

  @override
  State<ReplayView> createState() => _ReplayViewState();
}

class _ReplayViewState extends State<ReplayView> {
  late final ReplayTimeline _timeline = ReplayTimeline(widget.replay);
  ReplayStep _step = ReplayStep.daily;
  late int _index = _timeline.steps(_step).length - 1; // the whole trade first
  Timer? _timer;
  int _speed = 1;

  List<ReplayCursor> get _steps => _timeline.steps(_step);
  ReplayCursor get _cursor => _steps[_index];

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _goTo(int index) => setState(() => _index = index.clamp(0, _steps.length - 1));

  void _move(int delta) {
    _pause();
    _goTo(_index + delta);
  }

  void _pause() {
    if (_timer == null) return;
    setState(() {
      _timer?.cancel();
      _timer = null;
    });
  }

  /// Plays from the cursor, or from the first step when it is at the end.
  void _play() {
    final pace = _step == ReplayStep.daily ? 800 : 240;
    setState(() {
      if (_index == _steps.length - 1) _index = 0;
      _timer?.cancel();
      _timer = Timer.periodic(Duration(milliseconds: pace ~/ _speed), (_) {
        _goTo(_index + 1);
        if (_index == _steps.length - 1) _pause();
      });
    });
  }

  void _toggle() => _timer == null ? _play() : _pause();

  void _setSpeed(int speed) {
    setState(() => _speed = speed);
    if (_timer != null) _play();
  }

  void _setStep(ReplayStep step) {
    if (step == _step) return;
    _pause();
    setState(() {
      _index = _timeline.convert(_cursor, step);
      _step = step;
    });
  }

  void _showEvent(ReplayEvent e) {
    _pause();
    _goTo(_timeline.stepSeeing(_step, e.time));
  }

  @override
  Widget build(BuildContext context) {
    final narrow = MediaQuery.sizeOf(context).width < Breakpoints.wide;
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.arrowLeft): () => _move(-1),
        const SingleActivator(LogicalKeyboardKey.arrowRight): () => _move(1),
      },
      child: Focus(
        autofocus: true,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 16,
          children: [
            Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 10,
                children: [
                  _transport(context),
                  ReplayChart(
                    timeline: _timeline,
                    cursor: _cursor,
                    step: _step,
                    height: narrow ? 320 : 420,
                  ),
                  _Legend(average: _step == ReplayStep.daily ? widget.replay.averageLabel : null),
                ],
              ),
            ),
            ResponsiveRow(
              flex: const [1, 1],
              minWidths: const [460, 460],
              children: [
                PositionPanel(timeline: _timeline, cursor: _cursor),
                JournalPanel(timeline: _timeline, cursor: _cursor, onTap: _showEvent),
              ],
            ),
            if (widget.replay.averageLabel case final label?)
              FollowPanel(timeline: _timeline, cursor: _cursor, average: label),
          ],
        ),
      ),
    );
  }

  Widget _transport(BuildContext context) {
    final playing = _timer != null;
    final last = _steps.length - 1;
    Widget button(IconData icon, String tooltip, VoidCallback? onPressed) => IconButton(
      icon: Icon(icon),
      tooltip: tooltip,
      onPressed: onPressed,
      constraints: const BoxConstraints.tightFor(
        width: NoamTokens.tapTarget,
        height: NoamTokens.tapTarget,
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 16,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SegmentedButton<ReplayStep>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: ReplayStep.daily, label: Text('Journalier')),
                ButtonSegment(value: ReplayStep.intraday, label: Text('5 minutes')),
              ],
              selected: {_step},
              onSelectionChanged: (s) => _setStep(s.single),
            ),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                button(Icons.first_page, 'Au début', _index == 0 ? null : () => _move(-last)),
                button(
                  Icons.chevron_left,
                  'Barre précédente',
                  _index == 0 ? null : () => _move(-1),
                ),
                button(
                  playing ? Icons.pause : Icons.play_arrow,
                  playing ? 'Pause' : 'Rejouer',
                  _toggle,
                ),
                button(
                  Icons.chevron_right,
                  'Barre suivante',
                  _index == last ? null : () => _move(1),
                ),
                button(Icons.last_page, 'À la fin', _index == last ? null : () => _move(last)),
              ],
            ),
            SegmentedButton<int>(
              showSelectedIcon: false,
              segments: [
                for (final s in const [1, 2, 4])
                  ButtonSegment(value: s, label: Text('×$s'), tooltip: 'Vitesse ×$s'),
              ],
              selected: {_speed},
              onSelectionChanged: (s) => _setSpeed(s.single),
            ),
            Text(cursorLabel(_timeline, _cursor), style: context.mono.copyWith(fontSize: 13)),
          ],
        ),
        Slider(
          value: _index.toDouble(),
          max: last.toDouble(),
          divisions: last,
          semanticFormatterCallback: (v) => cursorLabel(_timeline, _steps[v.round()]),
          onChanged: (v) {
            _pause();
            _goTo(v.round());
          },
        ),
      ],
    );
  }
}

/// `J3 · mer. 29/08 · 13:05 NY`, or `clôture` once the session is over.
String cursorLabel(ReplayTimeline t, ReplayCursor c) {
  final day = t.dayOf(c.session);
  final held = day != null && day <= t.held.length;
  return [
    if (day == null) 'Avant l\'entrée' else if (held) 'J$day' else 'Après la sortie',
    Fr.shortDay(c.session),
    c.until == null ? 'clôture' : '${Fr.time(newYorkWallClock(c.until!))}${Fr.nbsp}${Fr.nyZone}',
  ].join(' · ');
}

class _Legend extends StatelessWidget {
  const _Legend({this.average});

  final String? average;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final muted = TextStyle(fontSize: 12, color: c.muted);
    Widget mark(IconData icon, Color color, String label) => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 18, color: color),
        Text(label, style: muted),
      ],
    );
    return Wrap(
      spacing: 16,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        LegendDash(color: c.text, label: 'Stop chez le courtier (× actions)'),
        LegendDash(color: c.text, label: 'Stop tenu par le logiciel', dashed: true),
        LegendDash(color: c.accent, label: 'Prix d\'entrée', dashed: true),
        if (average != null) LegendDash(color: c.muted, label: average!),
        mark(Icons.arrow_drop_up, c.gain, 'Achat'),
        mark(Icons.arrow_drop_down, c.loss, 'Vente'),
      ],
    );
  }
}
