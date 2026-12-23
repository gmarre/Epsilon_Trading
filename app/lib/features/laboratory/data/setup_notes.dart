import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/lab/lab_api.dart';
import '../../../core/api/lab/lab_models.dart';
import '../../../core/api/noam_api.dart';
import 'lab_providers.dart';

/// What the owner made by hand, by chart, with what is on its way to the backend and what did
/// not get there.
class Kept<T> {
  const Kept({required this.all, this.saving = const {}, this.errors = const {}});

  final Map<SetupKey, T> all;
  final Set<SetupKey> saving;
  final Map<SetupKey, String> errors;

  T? of(SetupChart chart) => all[(chart.session, chart.instrumentId)];
}

/// Comments and quick labels of the charts.
final setupNotesProvider = AsyncNotifierProvider<SetupNotesNotifier, Kept<SetupNote>>(
  SetupNotesNotifier.new,
);

/// Lines drawn on the charts, by what they are: the resistance, or one of the two supports.
final drawnSlotProvider =
    AsyncNotifierProvider.family<DrawnLinesNotifier, Kept<DrawnLine>, DrawnSlot>(
      DrawnLinesNotifier.new,
    );

/// Resistances drawn on the charts.
final drawnLinesProvider = drawnSlotProvider(DrawnSlot.resistance);

/// An edit is in sight at once, then sent. One that was refused stays in sight, with the
/// reason; the next edit of the chart sends it again.
abstract class KeptNotifier<T> extends AsyncNotifier<Kept<T>> {
  final _waiting = <SetupKey, Timer>{};

  /// One request at a time: two edits of a chart cannot arrive in the wrong order.
  Future<void> _queue = Future.value();

  Future<Map<SetupKey, T>> read(LabApi api);

  /// The value as the backend kept it, with its mark (ADR 0105).
  Future<T> save(LabApi api, T value);
  Future<void> delete(LabApi api, SetupKey key);

  /// What was sent, with the mark of the backend: the text being typed is left as it is.
  T marked(T sent, T kept);

  @override
  Future<Kept<T>> build() async {
    ref.onDispose(() {
      for (final t in _waiting.values) {
        t.cancel();
      }
      _waiting.clear();
    });
    return Kept(all: await read(ref.watch(labApiProvider)));
  }

  /// Null deletes. [typing]: more is coming, the value is sent after a pause.
  void edit(SetupKey key, T? value, {bool typing = false}) {
    final now = state.value;
    if (now == null) return;
    state = AsyncData(
      Kept(
        all: {
          for (final e in now.all.entries)
            if (e.key != key) e.key: e.value,
          key: ?value,
        },
        saving: {...now.saving, key},
        errors: now.errors,
      ),
    );
    _waiting.remove(key)?.cancel();
    if (typing) {
      _waiting[key] = Timer(const Duration(milliseconds: 600), () => _enqueue(key));
    } else {
      _enqueue(key);
    }
  }

  /// Sends the value in sight again.
  void retry(SetupKey key) => edit(key, state.value?.all[key]);

  void _enqueue(SetupKey key) {
    _waiting.remove(key)?.cancel();
    _queue = _queue.then((_) => _send(key));
  }

  Future<void> _send(SetupKey key) async {
    if (!ref.mounted || !state.hasValue) return;
    final value = state.value!.all[key], api = ref.read(labApiProvider);
    String? refused;
    T? kept;
    try {
      value == null ? await delete(api, key) : kept = await save(api, value);
    } on NotFoundException catch (e) {
      // Nothing to delete: it is gone, as asked.
      if (value != null) refused = e.message;
    } on NoamApiException catch (e) {
      refused = e.message;
    } on Object catch (e) {
      refused = '$e';
    }
    final now = ref.mounted ? state.value : null;
    // Edited since: the next request tells how it ends.
    if (now == null || now.all[key] != value) return;
    state = AsyncData(
      Kept(
        all: {...now.all, key: ?(kept == null ? null : marked(value as T, kept))},
        saving: {...now.saving}..remove(key),
        errors: {
          for (final e in now.errors.entries)
            if (e.key != key) e.key: e.value,
          key: ?refused,
        },
      ),
    );
  }
}

class SetupNotesNotifier extends KeptNotifier<SetupNote> {
  @override
  Future<Map<SetupKey, SetupNote>> read(LabApi api) async => {
    for (final n in await api.listNotes()) (n.session, n.instrumentId): n,
  };

  @override
  Future<SetupNote> save(LabApi api, SetupNote value) => api.saveNote(value);

  @override
  Future<void> delete(LabApi api, SetupKey key) => api.deleteNote(key.$1, key.$2);

  @override
  SetupNote marked(SetupNote sent, SetupNote kept) => sent.withBlind(kept.blind);

  /// An empty note is no note.
  void put(SetupNote note, {bool typing = false}) =>
      edit((note.session, note.instrumentId), note.isEmpty ? null : note, typing: typing);
}

class DrawnLinesNotifier extends KeptNotifier<DrawnLine> {
  DrawnLinesNotifier(this.slot);

  final DrawnSlot slot;

  @override
  Future<Map<SetupKey, DrawnLine>> read(LabApi api) async => {
    for (final l in await api.listDrawnLines())
      if (l.slot == slot) (l.session, l.instrumentId): l,
  };

  @override
  Future<DrawnLine> save(LabApi api, DrawnLine value) => api.saveDrawnLine(value);

  @override
  Future<void> delete(LabApi api, SetupKey key) => api.deleteDrawnLine(key.$1, key.$2, slot: slot);

  @override
  DrawnLine marked(DrawnLine sent, DrawnLine kept) => sent.marked(kept);
}
