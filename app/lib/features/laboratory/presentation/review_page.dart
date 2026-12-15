import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/charts/equity_chart.dart' show LegendDash;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/panel.dart';
import '../../../core/widgets/progress_line.dart';
import '../../../core/widgets/verdict_text.dart';
import '../data/lab_providers.dart';
import 'day_page.dart';
import 'lab_page_frame.dart';
import 'setup_chart.dart';

/// Review of the setups (`/labo/revue?date=2022-11-14`): label daily charts that stop at D−1,
/// without seeing the rules nor what came next (plan v2, screen 3).
class ReviewPage extends StatelessWidget {
  const ReviewPage({super.key, this.session});

  static const path = '/labo/revue';

  static String of(DateTime session) => labLocation(path, {'date': isoDate(session)});

  final DateTime? session;

  @override
  Widget build(BuildContext context) => LabPageFrame(
    title: 'Revue des setups',
    subtitle: 'Est-ce une consolidation que vous achèteriez ? Les graphiques s\'arrêtent à D−1.',
    builder: (context, dataset) {
      final sessions = dataset.reviewedSessions;
      if (sessions.isEmpty) return const [Text('Aucune séance à étiqueter.')];
      final shown = session ?? sessions.first;
      return [_Review(key: ValueKey(shown), sessions: sessions, session: shown)];
    },
  );
}

class _Review extends ConsumerWidget {
  const _Review({super.key, required this.sessions, required this.session});

  final List<DateTime> sessions;
  final DateTime session;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final charts = ref.watch(labReviewProvider(session));
    final labels = ref.watch(labLabelsProvider);
    // A refresh after each answer keeps the last list in sight.
    final known = labels.value;
    int count(DateTime d) => known?.where((l) => l.session == d).length ?? 0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 16,
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: LabSelect<DateTime>(
            label: 'Séance D',
            width: 260,
            value: session,
            items: [
              for (final d in {...sessions, session})
                (
                  d,
                  '${Fr.shortDay(d)}/${d.year} · ${switch (count(d)) {
                    0 => 'à faire',
                    1 => '1 réponse',
                    final n => '$n réponses',
                  }}',
                ),
            ],
            onChanged: (d) => context.go(ReviewPage.of(d)),
          ),
        ),
        LabView(
          value: charts,
          onRetry: () => ref.invalidate(labReviewProvider(session)),
          data: (all) => known == null
              ? LabView(
                  value: labels,
                  onRetry: () => ref.invalidate(labLabelsProvider),
                  data: (_) => const SizedBox(),
                )
              : _Board(
                  charts: all,
                  labels: {
                    for (final l in known)
                      if (l.session == session) l.instrumentId: l,
                  },
                  next: sessions.where((d) => d != session && count(d) == 0).firstOrNull,
                ),
        ),
      ],
    );
  }
}

class _Board extends ConsumerStatefulWidget {
  const _Board({required this.charts, required this.labels, required this.next});

  final List<SetupChart> charts;

  /// Answers of the session, by instrument.
  final Map<String, SetupLabel> labels;

  /// A session without any answer yet.
  final DateTime? next;

  @override
  ConsumerState<_Board> createState() => _BoardState();
}

class _BoardState extends ConsumerState<_Board> {
  static const _pageSize = 12, _minimumWidth = 340.0, _gap = 16.0;

  final _focus = FocusNode(debugLabel: 'setup review');
  late int _selected = math.max(0, _charts.indexWhere((x) => !_labels.containsKey(x.instrumentId)));
  final _keys = <int, GlobalKey>{};
  int _columns = 1;
  bool _rules = false;

  /// Charts whose rules were in sight: their label is never blind again.
  final _seen = <String>{};
  String? _error;

  List<SetupChart> get _charts => widget.charts;
  Map<String, SetupLabel> get _labels => widget.labels;
  int get _page => _selected ~/ _pageSize;
  Iterable<int> get _shown => Iterable.generate(
    math.min(_pageSize, _charts.length - _page * _pageSize),
    (i) => _page * _pageSize + i,
  );

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  void _note() {
    if (_rules) _seen.addAll([for (final i in _shown) _charts[i].instrumentId]);
  }

  void _select(int index) {
    if (_charts.isEmpty) return;
    setState(() {
      _selected = index.clamp(0, _charts.length - 1);
      _note();
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final card = _keys[_selected]?.currentContext;
      if (card != null && card.mounted) {
        Scrollable.ensureVisible(
          card,
          alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
        );
        Scrollable.ensureVisible(
          card,
          alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtStart,
        );
      }
    });
  }

  Future<void> _answer(int index, SetupAnswer? answer) async {
    final chart = _charts[index], api = ref.read(labApiProvider);
    final held = _labels[chart.instrumentId];
    if (answer == null && held == null) return;
    final rules = _seen.contains(chart.instrumentId) || (held?.rulesShown ?? false);
    // The next chart without an answer, after this one first.
    final waiting = [for (var k = 1; k < _charts.length; k++) (index + k) % _charts.length]
        .where((i) => !_labels.containsKey(_charts[i].instrumentId));
    if (answer != null && waiting.isNotEmpty) {
      _select(waiting.first);
    } else {
      _select(index);
    }
    try {
      if (answer == null) {
        await api.deleteLabel(chart);
      } else {
        await api.saveLabel(chart, answer, rulesShown: rules);
      }
      if (mounted) setState(() => _error = null);
    } on NoamApiException catch (e) {
      if (mounted) {
        setState(() => _error = 'Réponse non enregistrée pour ${chart.symbol} : ${e.message}');
      }
    }
    ref.invalidate(labLabelsProvider);
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is KeyUpEvent) return KeyEventResult.ignored;
    final keyboard = HardwareKeyboard.instance;
    if (keyboard.isControlPressed || keyboard.isMetaPressed || keyboard.isAltPressed) {
      return KeyEventResult.ignored;
    }
    // Position of the key, not its character: on an AZERTY keyboard, the 1 key gives « & ».
    final answer = switch (event.physicalKey) {
      PhysicalKeyboardKey.digit1 || PhysicalKeyboardKey.numpad1 => SetupAnswer.yes,
      PhysicalKeyboardKey.digit2 || PhysicalKeyboardKey.numpad2 => SetupAnswer.no,
      PhysicalKeyboardKey.digit3 || PhysicalKeyboardKey.numpad3 => SetupAnswer.maybe,
      _ => null,
    };
    if (answer != null) {
      // A key held down must not label the whole page.
      if (event is KeyDownEvent) _answer(_selected, answer);
      return KeyEventResult.handled;
    }
    switch (event.logicalKey) {
      case LogicalKeyboardKey.arrowLeft:
        _select(_selected - 1);
      case LogicalKeyboardKey.arrowRight:
        _select(_selected + 1);
      case LogicalKeyboardKey.arrowUp:
        _select(_selected - _columns);
      case LogicalKeyboardKey.arrowDown:
        _select(_selected + _columns);
      case LogicalKeyboardKey.backspace || LogicalKeyboardKey.delete:
        if (event is KeyDownEvent) _answer(_selected, null);
      default:
        return KeyEventResult.ignored;
    }
    return KeyEventResult.handled;
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    if (_charts.isEmpty) return const Text('Aucun candidat pour cette séance.');
    final muted = TextStyle(fontSize: 12, color: c.muted);
    final done = _charts.where((x) => _labels.containsKey(x.instrumentId)).length;
    final pages = (_charts.length / _pageSize).ceil();
    final counts = [
      for (final a in SetupAnswer.values)
        '${_labels.values.where((l) => l.answer == a).length} ${a.label.toLowerCase()}',
    ].join(', ');
    return Focus(
      focusNode: _focus,
      autofocus: true,
      onKeyEvent: _onKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 10,
              children: [
                Wrap(
                  spacing: 20,
                  runSpacing: 10,
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(
                      '$done graphiques jugés sur ${_charts.length}${done == 0 ? '' : ' : $counts'}',
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    MergeSemantics(
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        spacing: 8,
                        children: [
                          const Text('Montrer les règles', style: TextStyle(fontSize: 13)),
                          Switch(
                            value: _rules,
                            onChanged: (v) {
                              setState(() {
                                _rules = v;
                                _note();
                              });
                              _focus.requestFocus();
                            },
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                ProgressLine(value: done / _charts.length),
                Text(
                  _rules
                      ? 'Règles visibles : les réponses données ici ne compteront plus comme un '
                            'avis à l\'aveugle.'
                      : 'Clavier : 1 = oui, 2 = non, 3 = bof, flèches pour changer de graphique, '
                            'retour arrière pour effacer.',
                  style: muted,
                ),
                Wrap(
                  spacing: 16,
                  runSpacing: 6,
                  children: [
                    LegendDash(color: c.text, label: 'MM10'),
                    LegendDash(color: c.muted, label: 'MM20'),
                    LegendDash(color: c.muted, label: 'MM50', dashed: true),
                    if (_rules) LegendDash(color: c.accent, label: 'Pivot', dashed: true),
                  ],
                ),
              ],
            ),
          ),
          if (_error case final message?) NoticeBanner(child: Text(message)),
          if (done == _charts.length)
            NoticeBanner(
              info: true,
              icon: Icons.check_circle_outline,
              child: Wrap(
                spacing: 12,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text('Séance terminée : $counts.'),
                  if (widget.next case final d?)
                    TextButton(
                      onPressed: () => context.go(ReviewPage.of(d)),
                      child: Text('Passer au ${Fr.date(d)}'),
                    ),
                ],
              ),
            ),
          LayoutBuilder(
            builder: (context, constraints) {
              _columns = math.max(1, (constraints.maxWidth + _gap) ~/ (_minimumWidth + _gap));
              final width = (constraints.maxWidth - _gap * (_columns - 1)) / _columns;
              return Wrap(
                spacing: _gap,
                runSpacing: _gap,
                children: [
                  for (final i in _shown)
                    SizedBox(
                      key: _keys.putIfAbsent(i, GlobalKey.new),
                      width: width,
                      child: _Card(
                        chart: _charts[i],
                        position: '${i + 1}/${_charts.length}',
                        label: _labels[_charts[i].instrumentId],
                        selected: i == _selected,
                        rules: _rules,
                        onSelect: () {
                          _focus.requestFocus();
                          _select(i);
                        },
                        onAnswer: (a) {
                          _focus.requestFocus();
                          _answer(i, a);
                        },
                      ),
                    ),
                ],
              );
            },
          ),
          if (pages > 1)
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              spacing: 12,
              children: [
                OutlinedButton(
                  onPressed: _page == 0 ? null : () => _select((_page - 1) * _pageSize),
                  child: const Text('Page précédente'),
                ),
                Text('${_page + 1} / $pages', style: context.mono.copyWith(fontSize: 13)),
                OutlinedButton(
                  onPressed: _page == pages - 1 ? null : () => _select((_page + 1) * _pageSize),
                  child: const Text('Page suivante'),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

class _Card extends StatelessWidget {
  const _Card({
    required this.chart,
    required this.position,
    required this.label,
    required this.selected,
    required this.rules,
    required this.onSelect,
    required this.onAnswer,
  });

  final SetupChart chart;
  final String position;
  final SetupLabel? label;
  final bool selected;
  final bool rules;
  final VoidCallback onSelect;
  final ValueChanged<SetupAnswer?> onAnswer;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final held = label;
    final muted = TextStyle(fontSize: 12, color: c.muted);
    return Semantics(
      container: true,
      selected: selected,
      label:
          '${chart.symbol}, graphique $position, '
          '${held == null ? 'à juger' : held.answer.label.toLowerCase()}',
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onSelect,
        child: Container(
          // The border grows inwards: a selected card keeps its size.
          padding: EdgeInsets.all(selected ? 12 : 13),
          decoration: BoxDecoration(
            color: c.panel,
            border: Border.all(color: selected ? c.accent : c.line, width: selected ? 2 : 1),
            borderRadius: NoamTokens.borderRadius,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 10,
            children: [
              Row(
                spacing: 8,
                children: [
                  Text(chart.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                  Expanded(child: Text(position, style: muted)),
                  if (held?.rulesShown ?? false) Text('règles vues', style: muted),
                ],
              ),
              SetupChartView(bars: chart.bars, pivot: rules ? chart.pivot : null),
              Row(
                spacing: 8,
                children: [
                  for (final (i, a) in SetupAnswer.values.indexed)
                    Expanded(
                      child: _AnswerButton(
                        answer: a,
                        shortcut: '${i + 1}',
                        chosen: held?.answer == a,
                        // Pressing the answer given takes it back.
                        onPressed: () => onAnswer(held?.answer == a ? null : a),
                      ),
                    ),
                ],
              ),
              if (rules)
                for (final r in chart.rules)
                  Row(
                    spacing: 8,
                    children: [
                      Expanded(child: Text(r.label, style: const TextStyle(fontSize: 12))),
                      Text(checkValue(r), style: context.mono.copyWith(fontSize: 12)),
                      SizedBox(width: 80, child: VerdictText(r.verdict)),
                    ],
                  ),
              // What came next would give the answer away: only once it is given.
              if (held != null)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: () => context.go(DayPage.of(chart.instrumentId, chart.session)),
                    child: const Text('Voir ce qui s\'est passé à D'),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AnswerButton extends StatelessWidget {
  const _AnswerButton({
    required this.answer,
    required this.shortcut,
    required this.chosen,
    required this.onPressed,
  });

  final SetupAnswer answer;
  final String shortcut;
  final bool chosen;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final child = Text.rich(
      TextSpan(
        text: answer.label,
        children: [
          TextSpan(
            text: '  $shortcut',
            style: TextStyle(fontSize: 11, color: chosen ? c.onAccent : c.muted),
          ),
        ],
      ),
    );
    const size = Size(0, NoamTokens.tapTarget);
    return Semantics(
      selected: chosen,
      child: chosen
          ? FilledButton(
              style: FilledButton.styleFrom(minimumSize: size, padding: EdgeInsets.zero),
              onPressed: onPressed,
              child: child,
            )
          : OutlinedButton(
              style: OutlinedButton.styleFrom(minimumSize: size, padding: EdgeInsets.zero),
              onPressed: onPressed,
              child: child,
            ),
    );
  }
}
