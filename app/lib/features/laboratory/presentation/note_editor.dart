import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/theme/noam_colors.dart';
import '../data/setup_notes.dart';

/// Quick labels, the shift from the right day and a free comment on a chart. Saved as it is
/// edited.
class NoteEditor extends ConsumerStatefulWidget {
  /// Keyed by chart: the comment field holds its own text.
  NoteEditor({required this.chart, required this.enabled, required this.onLeft})
    : super(key: ValueKey((chart.session, chart.instrumentId)));

  final SetupChart chart;

  /// False while the notes are not read, or when the backend has no place for them.
  final bool enabled;

  /// The comment field lost the focus.
  final VoidCallback onLeft;

  @override
  ConsumerState<NoteEditor> createState() => _NoteEditorState();
}

class _NoteEditorState extends ConsumerState<NoteEditor> {
  late final _comment = TextEditingController(text: _note.comment);

  SetupNote get _note =>
      ref.read(setupNotesProvider).value?.of(widget.chart) ?? SetupNote.of(widget.chart);
  SetupNotesNotifier get _notes => ref.read(setupNotesProvider.notifier);

  @override
  void didUpdateWidget(NoteEditor old) {
    super.didUpdateWidget(old);
    // The notes have just been read.
    if (widget.enabled && !old.enabled) _comment.text = _note.comment;
  }

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  void _tag(SetupTag t, bool on) {
    final tags = {..._note.tags};
    on ? tags.add(t) : tags.remove(t);
    _notes.put(_note.withTags(tags));
  }

  void _time(SetupTiming? t) => _notes.put(_note.withTiming(t));

  @override
  Widget build(BuildContext context) {
    ref.watch(setupNotesProvider);
    final note = _note, timing = note.timing, enabled = widget.enabled;
    const heading = TextStyle(fontSize: 13, fontWeight: FontWeight.w600);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        const Text('Étiquettes rapides', style: heading),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final t in SetupTag.values)
              FilterChip(
                label: Text(t.label),
                selected: note.tags.contains(t),
                onSelected: enabled ? (on) => _tag(t, on) : null,
              ),
            for (final s in SeenWhen.values)
              FilterChip(
                label: Text(s.explained),
                selected: timing?.seen == s,
                onSelected: enabled
                    ? (on) => _time(on ? (seen: s, sessions: timing?.sessions ?? 1) : null)
                    : null,
              ),
          ],
        ),
        if (timing != null) _Sessions(timing: timing, onChanged: enabled ? _time : null),
        const Text('Commentaire', style: heading),
        TextField(
          controller: _comment,
          enabled: enabled,
          minLines: 3,
          maxLines: 8,
          maxLength: 2000,
          decoration: const InputDecoration(
            hintText: 'Ce que vous voyez, ce qui manque…',
            counterText: '',
          ),
          onTapOutside: (_) => widget.onLeft(),
          onChanged: (v) => _notes.put(_note.withComment(v), typing: true),
        ),
        if (enabled)
          SaveState(
            notifier: setupNotesProvider,
            chart: widget.chart,
            empty: 'Les étiquettes et le commentaire s\'enregistrent au fur et à mesure.',
          ),
      ],
    );
  }
}

/// How many sessions separate D from the right day.
class _Sessions extends StatelessWidget {
  const _Sessions({required this.timing, required this.onChanged});

  static const _most = 30;

  final SetupTiming timing;
  final ValueChanged<SetupTiming>? onChanged;

  @override
  Widget build(BuildContext context) {
    final k = timing.sessions, change = onChanged;
    void set(int v) => change!((seen: timing.seen, sessions: v));
    return Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 4,
      children: [
        const Text('Bon jour :', style: TextStyle(fontSize: 13)),
        IconButton(
          tooltip: 'Un jour de moins',
          onPressed: change == null || k <= 1 ? null : () => set(k - 1),
          icon: const Icon(Icons.remove, size: 18),
        ),
        Text('$k', style: context.mono.copyWith(fontSize: 14, fontWeight: FontWeight.w600)),
        IconButton(
          tooltip: 'Un jour de plus',
          onPressed: change == null || k >= _most ? null : () => set(k + 1),
          icon: const Icon(Icons.add, size: 18),
        ),
        Text(
          '${k > 1 ? 'séances' : 'séance'} ${timing.seen.side} D (${timing.seen.label.toLowerCase()}).',
          style: const TextStyle(fontSize: 13),
        ),
      ],
    );
  }
}

/// Whether what was made by hand on a chart reached the backend.
class SaveState<T> extends ConsumerWidget {
  const SaveState({super.key, required this.notifier, required this.chart, required this.empty});

  final AsyncNotifierProvider<KeptNotifier<T>, Kept<T>> notifier;
  final SetupChart chart;

  /// Shown while there is nothing on the chart.
  final String empty;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final kept = ref.watch(notifier).value;
    final key = (chart.session, chart.instrumentId);
    final style = TextStyle(fontSize: 12, color: context.noam.muted);
    if (kept == null) return const SizedBox();
    if (kept.saving.contains(key)) return Text('Enregistrement…', style: style);
    if (kept.errors[key] case final reason?) {
      return Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 8,
        children: [
          Text('Non enregistré : $reason', style: style.copyWith(color: context.noam.loss)),
          TextButton(
            onPressed: () => ref.read(notifier.notifier).retry(key),
            child: const Text('Réessayer'),
          ),
        ],
      );
    }
    return Text(kept.all.containsKey(key) ? 'Enregistré.' : empty, style: style);
  }
}

/// A note in a few words, for a small chart.
class NoteSummary extends StatelessWidget {
  const NoteSummary({super.key, required this.note});

  final SetupNote note;

  @override
  Widget build(BuildContext context) {
    final comment = note.comment.trim();
    final labels = [
      for (final t in SetupTag.values)
        if (note.tags.contains(t)) t.label,
      if (note.timing case final t?) '${t.seen.label} (${t.seen.rightDay(t.sessions)})',
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 2,
      children: [
        if (labels.isNotEmpty)
          Text(
            labels.join(' · '),
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
          ),
        if (comment.isNotEmpty)
          Text(
            '« $comment »',
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 12, color: context.noam.muted),
          ),
      ],
    );
  }
}
