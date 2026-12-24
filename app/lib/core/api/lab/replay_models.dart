import '../models.dart';
import 'lab_models.dart';

/// Models of the replay review (D88, ADR 0106): a stock shown session by session, then a session
/// in 5-minute candles, without ever a candle of the future. The server holds the state; the
/// application only reads what it has revealed, and checks it.

DateTime _day(Object? v) => DateTime.parse('${v as String}T00:00:00Z');
DateTime? _instant(Object? v) => v == null ? null : DateTime.parse(v as String).toUtc();
double? _number(Object? v) => (v as num?)?.toDouble();
String _date(DateTime d) => d.toIso8601String().substring(0, 10);

DrawnEnd _end(Object? v) {
  final j = v as Json;
  return (
    point: (session: _day(j['date']), price: _number(j['price'])!),
    snapped: j['snapped'] as bool?,
  );
}

Json _endJson(DrawnEnd e) => {
  'date': _date(e.point.session),
  'price': e.point.price,
  'snapped': ?e.snapped,
};

enum ReplayStatus {
  fresh('new', 'À commencer'),
  started('started', 'En cours'),
  done('done', 'Terminé');

  const ReplayStatus(this.wire, this.label);
  final String wire;
  final String label;

  static ReplayStatus parse(Object? v) => values.firstWhere((s) => s.wire == v);
}

/// `GET /lab/replays`: one stock of the replay set, without anything of its future.
class ReplaySummary {
  const ReplaySummary({
    required this.id,
    required this.instrumentId,
    required this.symbol,
    required this.year,
    required this.sessions,
    required this.revealed,
    required this.status,
  });

  factory ReplaySummary.fromJson(Json j) => ReplaySummary(
    id: j['id'] as String,
    instrumentId: j['instrument_id'] as String,
    symbol: j['ticker'] as String,
    year: j['year'] as int,
    sessions: j['sessions'] as int,
    revealed: j['revealed'] as int,
    status: ReplayStatus.parse(j['status']),
  );

  final String id;
  final String instrumentId;
  final String symbol;
  final int year;

  /// Sessions of the window, and those revealed.
  final int sessions;
  final int revealed;
  final ReplayStatus status;
}

/// What the owner marks on the daily chart (D88, level 1). A session without mark is « not yet ».
enum ReplayMarkKind {
  consolidationStart('consolidation_start', 'Début de consolidation', 'C'),

  /// A judgment: the setup is ready. It opens nothing by itself (24/12).
  setupReady('setup_ready', 'Setup prêt', 'S'),

  /// The resistance drawn: it arms an alert, watched in 5 minutes each session until it is
  /// crossed or disarmed. One in sight: a new one replaces it.
  resistance('resistance', 'Résistance', ''),
  missed('missed', 'Raté / trop tard', 'R'),

  /// « J'achète ici, pendant la consolidation » (D90, strategy A, against the breakout B).
  anticipation('anticipation', 'Anticipation', 'A'),

  /// A support of the chart, with its line (the low of the consolidation, or a wider one).
  support('support', 'Support', ''),
  note('note', 'Commentaire', '✎');

  const ReplayMarkKind(this.wire, this.label, this.symbol);
  final String wire;
  final String label;

  /// Under the candle it marks; empty for a line, in sight by itself.
  final String symbol;

  static ReplayMarkKind parse(Object? v) => values.firstWhere((k) => k.wire == v);
}

/// A mark as the server keeps it, with its place in the replay.
class ReplayMark {
  const ReplayMark({
    required this.id,
    required this.kind,
    required this.session,
    required this.position,
    required this.createdAt,
    this.line,
    this.slot,
    this.comment = '',
    this.stop,
    this.entry,
  });

  factory ReplayMark.fromJson(Json j) => ReplayMark(
    id: '${j['id']}', // an integer on the server (ADR 0107)
    kind: ReplayMarkKind.parse(j['kind']),
    session: _day(j['session']),
    position: j['position'] as int,
    createdAt: _instant(j['created_at'])!,
    line: switch (j['line']) {
      null => null,
      final l => (_end((l as Json)['start']), _end(l['end'])),
    },
    slot: switch (j['line']) {
      null => null,
      final l => DrawnSlot.parse(l as Json),
    },
    comment: j['comment'] as String? ?? '',
    stop: _number(j['stop']),
    entry: switch (j['entry']) {
      null => null,
      final e => AnticipationEntry.parse(e),
    },
  );

  final String id;
  final ReplayMarkKind kind;

  /// The candle marked.
  final DateTime session;

  /// Candles of the window revealed when the mark was made.
  final int position;
  final DateTime createdAt;

  /// The resistance of a ready setup, or a support, earlier end first, prolonged to the next session; each
  /// end says whether the magnet placed it (« aimanté ») or not (« libre »).
  final (DrawnEnd, DrawnEnd)? line;

  /// What the line is; null without a line.
  final DrawnSlot? slot;
  final String comment;

  /// Of an anticipation: the stop, under the low of the consolidation, and when it enters.
  final double? stop;
  final AnticipationEntry? entry;
}

/// When an anticipation enters: at the open of the next session, for now the only way (D90).
enum AnticipationEntry {
  nextOpen('next_open', 'à l\'ouverture suivante');

  const AnticipationEntry(this.wire, this.label);
  final String wire;
  final String label;

  static AnticipationEntry parse(Object? v) => values.firstWhere((e) => e.wire == v);
}

/// Body of `POST /lab/replays/{id}/marks`.
class NewReplayMark {
  const NewReplayMark({
    required this.kind,
    required this.session,
    this.line,
    this.comment = '',
    this.stop,
    this.entry,
  }) : slot = DrawnSlot.resistance;

  /// A support drawn on [session], the current one.
  const NewReplayMark.support({
    required this.session,
    required this.slot,
    required (DrawnEnd, DrawnEnd) this.line,
  }) : kind = ReplayMarkKind.support,
       comment = '',
       stop = null,
       entry = null;

  /// « J'achète ici » on [session], the current one, with its stop.
  const NewReplayMark.anticipation({required this.session, required double this.stop})
    : kind = ReplayMarkKind.anticipation,
      line = null,
      slot = DrawnSlot.resistance,
      comment = '',
      entry = AnticipationEntry.nextOpen;

  final ReplayMarkKind kind;
  final DateTime session;
  final (DrawnEnd, DrawnEnd)? line;

  /// What [line] is, sent with it.
  final DrawnSlot slot;
  final String comment;
  final double? stop;
  final AnticipationEntry? entry;

  Json toJson() => {
    'kind': kind.wire,
    'session': _date(session),
    if (line case (final a, final b)?)
      'line': {...slot.toJson(), 'start': _endJson(a), 'end': _endJson(b)},
    if (comment.trim().isNotEmpty) 'comment': comment.trim(),
    'stop': ?stop,
    'entry': ?entry?.wire,
  };
}

/// Why no entry, said in one click (D90); optional.
enum NoEntryReason {
  falseBreakout('false_breakout', 'Fausse cassure'),
  lowRvol('low_rvol', 'RVOL faible'),
  gapTooLarge('gap_too_large', 'Gap trop grand'),
  weakMarket('weak_market', 'Marché faible'),
  other('other', 'Autre');

  const NoEntryReason(this.wire, this.label);
  final String wire;
  final String label;

  static NoEntryReason parse(Object? v) => values.firstWhere((r) => r.wire == v);
}

enum DecisionKind {
  entry('entry'),
  noEntry('no_entry');

  const DecisionKind(this.wire);
  final String wire;

  static DecisionKind parse(Object? v) => values.firstWhere((k) => k.wire == v);
}

/// What the owner decides on the session after a ready setup (D88, level 2).
class IntradayDecision {
  const IntradayDecision.entry({
    required DateTime this.time,
    required double this.price,
    required double this.stop,
    this.revealed,
    this.createdAt,
  }) : kind = DecisionKind.entry,
       reason = null;

  const IntradayDecision.noEntry({this.reason, this.revealed, this.createdAt})
    : kind = DecisionKind.noEntry,
      time = null,
      price = null,
      stop = null;

  factory IntradayDecision.fromJson(Json j) {
    final revealed = j['revealed'] as int?, created = _instant(j['created_at']);
    return switch (DecisionKind.parse(j['kind'])) {
      DecisionKind.entry => IntradayDecision.entry(
        time: _instant(j['time'])!,
        price: _number(j['price'])!,
        stop: _number(j['stop'])!,
        revealed: revealed,
        createdAt: created,
      ),
      DecisionKind.noEntry => IntradayDecision.noEntry(
        reason: switch (j['reason']) {
          null => null,
          final r => NoEntryReason.parse(r),
        },
        revealed: revealed,
        createdAt: created,
      ),
    };
  }

  final DecisionKind kind;

  /// « J'entre ici », at the crossing of the resistance: the server takes its candle, the line
  /// passed by a tick (or the open above it) and the low of the day known then.
  const IntradayDecision.here()
    : kind = DecisionKind.entry,
      time = null,
      price = null,
      stop = null,
      reason = null,
      revealed = null,
      createdAt = null;

  /// Open of the 5-minute candle of the entry (UTC), its price and the stop.
  final DateTime? time;
  final double? price;
  final double? stop;

  /// Of no entry, when said.
  final NoEntryReason? reason;

  /// Set by the server: candles revealed when the decision was taken, and when.
  final int? revealed;
  final DateTime? createdAt;

  /// Body of `PUT /lab/replays/{id}/decision`.
  Json toJson() => {
    'kind': kind.wire,
    'time': ?time?.toUtc().toIso8601String(),
    'price': ?price,
    'stop': ?stop,
    'reason': ?reason?.wire,
  };
}

enum AlertDirection {
  /// A resistance: crossed when a candle passes it by a tick, never before 09:35.
  up('up', 'résistance'),

  /// The low of the consolidation: its break invalidates the setup.
  down('down', 'bas de la consolidation');

  const AlertDirection(this.wire, this.label);
  final String wire;
  final String label;

  static AlertDirection parse(Object? v) => values.firstWhere((d) => d.wire == v);
}

/// An armed alert: each session it watches opens in 5 minutes, empty, at 09:30.
class ReplayAlert {
  const ReplayAlert({
    required this.id,
    required this.markId,
    required this.direction,
    required this.armedAt,
    required this.position,
    this.level,
    this.threshold,
  });

  factory ReplayAlert.fromJson(Json j) => ReplayAlert(
    id: '${j['id']}',
    markId: '${j['mark_id']}',
    direction: AlertDirection.parse(j['direction']),
    armedAt: _instant(j['armed_at'])!,
    position: j['position'] as int,
    level: _number(j['level']),
    threshold: _number(j['threshold']),
  );

  final String id;

  /// The line that arms it.
  final String markId;
  final AlertDirection direction;
  final DateTime armedAt;
  final int position;

  /// The line at the session watched (in 5 minutes, or « tomorrow »), and the price that
  /// triggers it: the line passed by a tick.
  final double? level;
  final double? threshold;
}

/// An alert triggered in the session in 5 minutes, at the candle of the crossing.
class AlertCrossing {
  const AlertCrossing({
    required this.alertId,
    required this.direction,
    required this.time,
    required this.level,
    required this.threshold,
  });

  factory AlertCrossing.fromJson(Json j) => AlertCrossing(
    alertId: '${j['alert_id']}',
    direction: AlertDirection.parse(j['direction']),
    time: _instant(j['time']),
    level: _number(j['level'])!,
    threshold: _number(j['threshold'])!,
  );

  final String alertId;
  final AlertDirection direction;

  /// The 5-minute candle of the crossing; null when seen on the daily candle (the low of the
  /// consolidation, a session without 5 minutes).
  final DateTime? time;
  final double level;
  final double threshold;
}

/// A session in 5-minute candles revealed one by one: one watched by an armed alert.
class IntradayReplay {
  const IntradayReplay({
    required this.session,
    required this.setupMarkId,
    required this.slots,
    required this.bars,
    this.decision,
    this.alertId,
    this.crossings = const [],
    this.awaitingDecision = false,
    this.lineLevel,
  });

  factory IntradayReplay.fromJson(Json j) {
    final slots = j['slots'] as int;
    final bars = [for (final b in j['bars'] as List<Object?>) Bar.fromJson(b as Json)];
    return IntradayReplay(
      session: _day(j['session']),
      setupMarkId: '${j['setup_mark_id']}',
      slots: slots,
      // Never more candles than the session holds, in the order of time.
      bars: (bars..sort((a, b) => a.time.compareTo(b.time))).take(slots).toList(),
      decision: switch (j['decision']) {
        null => null,
        final d => IntradayDecision.fromJson(d as Json),
      },
      alertId: j['alert_id'] == null ? null : '${j['alert_id']}',
      crossings: [
        for (final c in j['crossings'] as List<Object?>? ?? const [])
          AlertCrossing.fromJson(c as Json),
      ],
      awaitingDecision: j['awaiting_decision'] as bool? ?? false,
      lineLevel: _number(j['line_level']),
    );
  }

  final DateTime session;

  /// The line that opened it.
  final String setupMarkId;

  /// The alert that opened it; null for a session opened by a ready setup (trial).
  final String? alertId;

  /// Alerts triggered in the session.
  final List<AlertCrossing> crossings;

  /// The resistance is crossed: E or N before anything else.
  final bool awaitingDecision;

  /// The line that opened it, at this session.
  final double? lineLevel;

  /// The crossing of the resistance, if any.
  AlertCrossing? get breakout =>
      crossings.where((c) => c.direction == AlertDirection.up).firstOrNull;

  /// Candles of the whole session: 78, or 42 on a half day.
  final int slots;

  /// Revealed so far, from 09:30.
  final List<Bar> bars;
  final IntradayDecision? decision;

  bool get complete => bars.length >= slots;

  /// Low of the day known at the candle [index] included: the default stop (D88).
  double? lowThrough(int index) {
    if (bars.isEmpty || index < 0) return null;
    return bars.take(index + 1).map((b) => b.low).reduce((a, b) => a < b ? a : b);
  }
}

/// `GET /lab/replays/{id}`: a replay as far as the server has revealed it.
class ReplayState {
  const ReplayState({
    required this.id,
    required this.instrumentId,
    required this.symbol,
    required this.sessions,
    required this.revealed,
    required this.context,
    required this.bars,
    required this.marks,
    required this.done,
    this.nextSession,
    this.intraday,
    this.alerts = const [],
    this.crossings = const [],
    this.trial = false,
  });

  factory ReplayState.fromJson(Json j) {
    final revealed = j['revealed'] as int;
    final all = [
      for (final b in j['daily'] as List<Object?>)
        (
          bar: Bar.fromJson(b as Json),
          ma10: _number(b['ma10']),
          ma20: _number(b['ma20']),
          ma50: _number(b['ma50']),
          revealedAt: _instant(b['revealed_at']),
        ),
    ];
    final context = all.takeWhile((b) => b.revealedAt == null).length;
    // The context, then the revealed candles of the window: anything past them is dropped, as
    // is a candle of the next session or later.
    final next = j['next_session'] == null ? null : _day(j['next_session']);
    final kept = [
      for (final b in all.take(context + revealed))
        if (next == null || b.bar.time.isBefore(next)) b,
    ];
    final last = kept.lastOrNull?.bar.time;
    return ReplayState(
      id: j['id'] as String,
      instrumentId: j['instrument_id'] as String,
      symbol: j['ticker'] as String,
      sessions: j['sessions'] as int,
      revealed: kept.length - context,
      context: context,
      bars: [for (final b in kept) (bar: b.bar, ma10: b.ma10, ma20: b.ma20, ma50: b.ma50)],
      marks: [
        for (final m in j['marks'] as List<Object?>)
          if (ReplayMark.fromJson(m as Json) case final mark
              when last == null || !mark.session.isAfter(last))
            mark,
      ],
      done: j['done'] as bool,
      nextSession: next,
      intraday: switch (j['intraday']) {
        null => null,
        final i => IntradayReplay.fromJson(i as Json),
      },
      alerts: [
        for (final a in j['alerts'] as List<Object?>? ?? const []) ReplayAlert.fromJson(a as Json),
      ],
      crossings: [
        for (final c in j['crossings'] as List<Object?>? ?? const [])
          AlertCrossing.fromJson(c as Json),
      ],
      trial: j['trial'] as bool? ?? false,
    );
  }

  final String id;
  final String instrumentId;
  final String symbol;

  /// Sessions of the window, and those revealed.
  final int sessions;
  final int revealed;

  /// Candles before the window, shown from the start.
  final int context;

  /// The context, then the revealed candles: nothing after the current session.
  final List<SetupBar> bars;
  final List<ReplayMark> marks;
  final bool done;

  /// The slot after the last candle, « tomorrow »: its date only.
  final DateTime? nextSession;
  final IntradayReplay? intraday;

  /// The armed alerts: while one is, each session opens in 5 minutes.
  final List<ReplayAlert> alerts;

  /// Out of 5 minutes: alerts triggered at the current session, seen on its daily candle.
  final List<AlertCrossing> crossings;

  /// Opened before the protocol of the alerts, set aside (24/12): read only.
  final bool trial;

  DateTime? get current => bars.lastOrNull?.bar.time;

  /// The supports in force: of each, the last one drawn. The earlier ones stay in [marks], for
  /// what was in sight then.
  Map<DrawnSlot, (DrawnEnd, DrawnEnd)> get supports {
    final last = <DrawnSlot, ReplayMark>{};
    for (final m in marks) {
      final slot = m.slot;
      if (m.kind != ReplayMarkKind.support || slot == null || m.line == null) continue;
      final held = last[slot];
      if (held == null || !m.createdAt.isBefore(held.createdAt)) last[slot] = m;
    }
    return {for (final MapEntry(:key, :value) in last.entries) key: value.line!};
  }

  /// The resistance in sight, the last one drawn.
  ReplayMark? get resistance =>
      marks.where((m) => m.kind == ReplayMarkKind.resistance && m.line != null).lastOrNull;

  /// The armed alert of [mark], if any.
  ReplayAlert? alertOf(ReplayMark mark) => alerts.where((a) => a.markId == mark.id).firstOrNull;

  /// A resistance is armed and no session is open: the next step opens « tomorrow » in 5
  /// minutes. The low of the consolidation alone opens nothing (24/12).
  bool get watching => intraday == null && alerts.any((a) => a.direction == AlertDirection.up);

  /// The mark of the open intraday session.
  ReplayMark? get openSetup {
    final i = intraday;
    return i == null ? null : marks.where((m) => m.id == i.setupMarkId).firstOrNull;
  }
}
