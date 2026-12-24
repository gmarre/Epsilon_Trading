import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/lab/breakout_api.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../laboratory/presentation/lab_page_frame.dart' show LabView;
import '../../laboratory/presentation/setup_chart.dart';
import '../data/breakout_providers.dart';

/// The owner's confirmation of the breakouts of the inventory (D90, ADR 0108): a mixed sample of
/// breakouts and counter-examples, blind, each with its candles up to D included.
class BreakoutCheckPage extends ConsumerWidget {
  const BreakoutCheckPage({super.key, this.id});

  static const path = '/labo/cassures';
  static String of([String? id]) => id == null ? path : '$path?id=${Uri.encodeQueryComponent(id)}';

  final String? id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    return PageFrame(
      children: [
        PageHeader(
          title: 'Confirmation des cassures',
          below: Text(
            'Le moteur a repéré des journées qui cassent une consolidation et d\'autres qui ne la '
            'cassent pas ; elles sont mêlées et rien ne dit lesquelles. Chaque graphique s\'arrête '
            'à la séance D, rien après. Entraînement seulement, aucun résultat de trade.',
            style: TextStyle(fontSize: 13, color: context.noam.muted),
          ),
        ),
        if (illustrative)
          const NoticeBanner(
            info: true,
            child: Text('Données fabriquées : bougies inventées, réponses gardées en mémoire.'),
          ),
        if (id case final id?) _CheckScreen(key: ValueKey(id), id: id) else const _CheckList(),
      ],
    );
  }
}

Color _verdictColor(BuildContext context, BreakoutVerdict? v) => switch (v) {
  BreakoutVerdict.yes => context.noam.gain,
  BreakoutVerdict.no => context.noam.loss,
  BreakoutVerdict.unsure => context.noam.accent,
  null => context.noam.muted,
};

bool _isTyping() =>
    FocusManager.instance.primaryFocus?.context?.findAncestorWidgetOfExactType<EditableText>() !=
    null;

class _CheckList extends ConsumerWidget {
  const _CheckList();

  @override
  Widget build(BuildContext context, WidgetRef ref) => LabView(
    value: ref.watch(breakoutListProvider),
    onRetry: () => ref.invalidate(breakoutListProvider),
    data: (items) {
      final done = items.where((i) => i.verdict != null).length;
      final next = nextToJudge(items);
      final muted = TextStyle(fontSize: 12, color: context.noam.muted);
      return Panel(
        title: '$done / ${items.length} graphiques jugés',
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 12,
          children: [
            if (items.isEmpty)
              Text('Aucun échantillon : lancer `noam lab breakouts --draw`.', style: muted)
            else if (next != null)
              FilledButton.icon(
                onPressed: () => context.go(BreakoutCheckPage.of(next)),
                icon: const Icon(Icons.play_arrow, size: 18),
                label: Text(done == 0 ? 'Commencer' : 'Continuer'),
              )
            else
              Text('Tout est jugé. Un graphique se rouvre pour changer sa réponse.', style: muted),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final (n, i) in items.indexed)
                  Tooltip(
                    message:
                        '${i.symbol} · ${Fr.date(i.session)}'
                        '${i.verdict == null ? '' : ' · ${i.verdict!.meaning}'}',
                    child: InkWell(
                      onTap: () => context.go(BreakoutCheckPage.of(i.id)),
                      child: Container(
                        width: 34,
                        height: 24,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          border: Border.all(color: _verdictColor(context, i.verdict)),
                          color: i.verdict == null
                              ? null
                              : _verdictColor(context, i.verdict).withValues(alpha: 0.18),
                          borderRadius: BorderRadius.circular(4),
                        ),
                        child: Text('${n + 1}', style: context.mono.copyWith(fontSize: 11)),
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ),
      );
    },
  );
}

class _CheckScreen extends ConsumerStatefulWidget {
  const _CheckScreen({super.key, required this.id});

  final String id;

  @override
  ConsumerState<_CheckScreen> createState() => _CheckScreenState();
}

class _CheckScreenState extends ConsumerState<_CheckScreen> {
  final _focus = FocusNode(debugLabel: 'breakout');
  final _note = TextEditingController();
  bool _busy = false;
  bool _zoomed = true;
  String? _error;
  bool _noteSet = false;

  @override
  void dispose() {
    _focus.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _answer(BreakoutVerdict verdict) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final api = ref.read(breakoutApiProvider);
      await api.setVerdict(widget.id, verdict, note: _note.text);
      final items = await api.listChecks();
      if (!mounted) return;
      ref.invalidate(breakoutListProvider);
      ref.invalidate(breakoutCheckProvider(widget.id));
      final next = nextToJudge(items, widget.id);
      context.go(BreakoutCheckPage.of(next));
    } on NoamApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _step(List<BreakoutCheckItem> items, int by) {
    final at = items.indexWhere((i) => i.id == widget.id);
    final to = at + by;
    if (at < 0 || to < 0 || to >= items.length) return;
    context.go(BreakoutCheckPage.of(items[to].id));
  }

  @override
  Widget build(BuildContext context) {
    final items = ref.watch(breakoutListProvider).value ?? const <BreakoutCheckItem>[];
    final at = items.indexWhere((i) => i.id == widget.id);
    return LabView(
      value: ref.watch(breakoutCheckProvider(widget.id)),
      onRetry: () => ref.invalidate(breakoutCheckProvider(widget.id)),
      data: (check) {
        if (!_noteSet) {
          _noteSet = true;
          _note.text = check.note ?? '';
        }
        final c = context.noam;
        final muted = TextStyle(fontSize: 12, color: c.muted);
        final consolidation = [
          for (final b in check.bars)
            if (!b.bar.time.isBefore(check.consolidationFirst) &&
                !b.bar.time.isAfter(check.consolidationLast))
              (session: b.bar.time, sign: '·', color: c.muted),
        ];
        final first = _zoomed ? (check.bars.length - 30).clamp(0, check.bars.length) : 0;
        KeyEventResult onKey(FocusNode node, KeyEvent event) {
          if (event is! KeyDownEvent || _isTyping()) return KeyEventResult.ignored;
          final key = event.logicalKey;
          if (key == LogicalKeyboardKey.keyO) {
            _answer(BreakoutVerdict.yes);
          } else if (key == LogicalKeyboardKey.keyN) {
            _answer(BreakoutVerdict.no);
          } else if (key == LogicalKeyboardKey.keyD) {
            _answer(BreakoutVerdict.unsure);
          } else if (key == LogicalKeyboardKey.arrowLeft) {
            _step(items, -1);
          } else if (key == LogicalKeyboardKey.arrowRight) {
            _step(items, 1);
          } else {
            return KeyEventResult.ignored;
          }
          return KeyEventResult.handled;
        }

        return Focus(
          focusNode: _focus,
          autofocus: true,
          onKeyEvent: onKey,
          child: Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 10,
              children: [
                Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 12,
                  runSpacing: 8,
                  children: [
                    TextButton.icon(
                      onPressed: () => context.go(BreakoutCheckPage.of()),
                      icon: const Icon(Icons.list, size: 18),
                      label: const Text('Tout l\'échantillon'),
                    ),
                    Text.rich(
                      TextSpan(
                        text: check.symbol,
                        style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                        children: [
                          TextSpan(
                            text:
                                '  D = ${Fr.date(check.session)}'
                                '${at < 0 ? '' : ' · ${at + 1} / ${items.length}'}',
                            style: muted,
                          ),
                        ],
                      ),
                    ),
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        IconButton(
                          tooltip: 'Précédent (←)',
                          onPressed: at > 0 ? () => _step(items, -1) : null,
                          icon: const Icon(Icons.chevron_left),
                        ),
                        IconButton(
                          tooltip: 'Suivant (→)',
                          onPressed: at >= 0 && at < items.length - 1
                              ? () => _step(items, 1)
                              : null,
                          icon: const Icon(Icons.chevron_right),
                        ),
                        TextButton(
                          onPressed: () => setState(() => _zoomed = !_zoomed),
                          child: Text(_zoomed ? '60 séances' : '30 séances'),
                        ),
                      ],
                    ),
                  ],
                ),
                SetupChartView(
                  bars: check.bars,
                  first: first,
                  height: 340,
                  slotLabel: '',
                  markers: [...consolidation, (session: check.session, sign: 'D', color: c.accent)],
                ),
                Text(
                  'La séance D (dernière bougie) casse-t-elle une consolidation ? Les points '
                  'marquent les 5 séances avant D, celles que lit le moteur.',
                  style: const TextStyle(fontSize: 14),
                ),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    for (final (v, key) in [
                      (BreakoutVerdict.yes, 'O'),
                      (BreakoutVerdict.no, 'N'),
                      (BreakoutVerdict.unsure, 'D'),
                    ])
                      check.verdict == v
                          ? FilledButton(
                              onPressed: _busy ? null : () => _answer(v),
                              child: Text('${v.label} ($key)'),
                            )
                          : OutlinedButton(
                              onPressed: _busy ? null : () => _answer(v),
                              child: Text('${v.label} ($key)'),
                            ),
                    if (check.verdict case final v?)
                      Text('Réponse enregistrée : ${v.meaning}', style: muted),
                  ],
                ),
                TextField(
                  controller: _note,
                  decoration: const InputDecoration(
                    labelText: 'Note (facultative), envoyée avec la réponse',
                    isDense: true,
                  ),
                  onSubmitted: (_) => _focus.requestFocus(),
                ),
                if (_error case final e?) Text(e, style: TextStyle(color: c.loss)),
                Text(
                  'Clavier : O oui, N non, D douteux (la réponse passe au suivant à juger), '
                  '← → précédent et suivant.',
                  style: muted,
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}
