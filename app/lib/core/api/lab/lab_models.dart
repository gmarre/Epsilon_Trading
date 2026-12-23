import '../models.dart';
import 'measure_labels.dart';

/// Models of the laboratory: the dataset is the engine's (`candidates_v1.parquet`, ADR 0032),
/// the views on it are proposed in ADR 0104. Everything is read on the training only (D62).

DateTime _day(Object? v) => DateTime.parse('${v as String}T00:00:00Z');
double? _number(Object? v) => (v as num?)?.toDouble();
List<T> _list<T>(Object? v, T Function(Json) read) => [
  for (final x in v as List<Object?>? ?? const []) read(x as Json),
];

/// A measure of the dataset: a column of its dictionary known before the entry.
class LabMeasure {
  const LabMeasure({
    required this.key,
    required this.base,
    required this.window,
    required this.unit,
    required this.group,
    required this.help,
    required this.atOpen,
  });

  /// Null for a column that is not a measure: identity, or a result of a pivot.
  static LabMeasure? fromColumn(Json j) {
    final key = j['name'] as String, group = j['group'] as String;
    if (group == 'identité' || group.startsWith('pivot ')) return null;
    final (:base, :window) = splitMeasure(key);
    return LabMeasure(
      key: key,
      base: base,
      window: window,
      unit: j['unit'] as String,
      group: group,
      help: j['text'] as String,
      atOpen: j['known_at'] == 'open',
    );
  }

  final String key;

  /// The same measure on other windows has the same base.
  final String base;

  /// Sessions it is computed on, when it exists for several.
  final int? window;
  final String unit;
  final String group;

  /// Full definition, from the dictionary.
  final String help;

  /// Known at the open of D, not at the close of D−1.
  final bool atOpen;

  String get label => measureLabel(base);
  String get title => window == null ? label : '$label, $window séances';
  bool get isFlag => unit == 'vrai/faux';
}

/// Signal of the day whose simulated trade is read.
enum EntrySignal {
  entered('ent', 'premier accepté'),
  first('sig', 'premier, sans filtre');

  const EntrySignal(this.wire, this.label);

  /// As in the columns `<pivot>_<sig | ent>_r_net`.
  final String wire;
  final String label;

  static EntrySignal? parse(String? v) => values.where((x) => x.wire == v).firstOrNull;
}

/// Which simulated trades are read: the dataset has one per pivot and signal. Those on a
/// corrected bar (D63) count in the results unless [excludeFlagged].
typedef TradeReading = ({String pivot, EntrySignal signal, bool excludeFlagged});

/// What marks a simulated trade.
enum TradeMark {
  /// Refused by a hard rule: out of the results of the accepted signal.
  hr03('hr03', 'HR-03', 'veille d\'un événement macro'),
  hr04('hr04', 'HR-04', 'annonce de résultats trop proche'),

  /// Filled at its stop or under it: its R has no meaning, always out of the results.
  atStop('at_stop', 'au stop', 'exécuté au stop ou en dessous'),

  /// On a corrected or exempted bar: the reader chooses.
  flagged('flagged', 'D63', 'barre corrigée ou exemptée');

  const TradeMark(this.wire, this.label, this.help);
  final String wire;
  final String label;
  final String help;

  static TradeMark parse(Object? v) => values.firstWhere((x) => x.wire == v);
}

/// Trades left out of the results, each counted once, in this order.
class SetAside {
  const SetAside({required this.hardRules, required this.atStop, required this.flagged});

  factory SetAside.fromJson(Json j) => SetAside(
    hardRules: j['hard_rules'] as int,
    atStop: j['at_stop'] as int,
    flagged: j['flagged'] as int,
  );

  final int hardRules;
  final int atStop;

  /// Zero unless they are excluded on demand.
  final int flagged;

  int get total => hardRules + atStop + flagged;
}

/// `GET /lab/dataset`: manifest and dictionary of the file.
class LabDataset {
  const LabDataset({
    required this.version,
    required this.start,
    required this.end,
    required this.rows,
    required this.pivots,
    required this.measures,
    required this.reviewedSessions,
  });

  factory LabDataset.fromJson(Json j) => LabDataset(
    version: j['version'] as String,
    start: _day((j['period'] as Json)['from']),
    end: _day((j['period'] as Json)['to']),
    rows: j['rows'] as int,
    pivots: [...j['pivots'] as List<Object?>].cast<String>(),
    measures: _list(j['dictionary'], LabMeasure.fromColumn).nonNulls.toList(),
    reviewedSessions: [for (final d in j['reviewed_sessions'] as List<Object?>) _day(d)],
  );

  final String version;
  final DateTime start;
  final DateTime end;

  /// Stocks that pass trend and momentum, one row per stock and session.
  final int rows;
  final List<String> pivots;
  final List<LabMeasure> measures;

  /// Sessions chosen for the review of the setups.
  final List<DateTime> reviewedSessions;

  List<int> get years => [for (var y = start.year; y <= end.year; y++) y];

  /// The level the strategy breaks (provisional in breakout_lab 0.1.0), with its filters.
  TradeReading get defaultReading => (
    pivot: pivots.contains('pivot5') ? 'pivot5' : pivots.first,
    signal: EntrySignal.entered,
    excludeFlagged: false,
  );
}

/// A tenth of the candidates, by increasing value of a measure.
class MeasureBin {
  const MeasureBin({
    required this.rank,
    required this.from,
    required this.to,
    required this.candidates,
    required this.trades,
    required this.winRate,
    required this.expectancyR,
    required this.standardError,
  });

  factory MeasureBin.fromJson(Json j) => MeasureBin(
    rank: j['rank'] as int,
    from: _number(j['from'])!,
    to: _number(j['to'])!,
    candidates: j['candidates'] as int,
    trades: j['trades'] as int,
    winRate: _number(j['win_rate']),
    expectancyR: _number(j['expectancy_r']),
    standardError: _number(j['expectancy_se']),
  );

  /// 1 for the lowest values.
  final int rank;
  final double from;
  final double to;
  final int candidates;
  final int trades;

  /// Null without trade.
  final double? winRate;
  final double? expectancyR;

  /// Of the expectancy; null under two trades.
  final double? standardError;

  /// Half width of the 95 % interval of the expectancy.
  double? get margin => standardError == null ? null : 1.96 * standardError!;
}

/// `GET /lab/measures/{key}?pivot=&signal=&exclude_flagged=&year=&sa=`.
class MeasureProfile {
  const MeasureProfile({
    required this.key,
    required this.missing,
    required this.bins,
    required this.setAside,
    required this.flagged,
  });

  factory MeasureProfile.fromJson(Json j) => MeasureProfile(
    key: j['key'] as String,
    missing: j['missing'] as int,
    bins: _list(j['bins'], MeasureBin.fromJson),
    setAside: SetAside.fromJson(j['set_aside'] as Json),
    flagged: j['flagged'] as int,
  );

  final String key;

  /// Candidates of the filter without this measure.
  final int missing;

  /// Ten at most. The bounds are those of the whole training, whatever the filter: a decile
  /// is the same range of values every year.
  final List<MeasureBin> bins;

  /// Simulated trades of these candidates that the bins do not count.
  final SetAside setAside;

  /// Trades the bins count although they touch a corrected bar (D63).
  final int flagged;

  int get trades => bins.fold(0, (s, b) => s + b.trades);
  int get candidates => bins.fold(0, (s, b) => s + b.candidates);
}

/// `GET /lab/correlations`: rank correlations (Spearman) between the measures.
class MeasureCorrelations {
  const MeasureCorrelations({required this.keys, required this.matrix});

  factory MeasureCorrelations.fromJson(Json j) => MeasureCorrelations(
    keys: [...j['keys'] as List<Object?>].cast<String>(),
    matrix: [
      for (final row in j['matrix'] as List<Object?>)
        [for (final v in row as List<Object?>) _number(v)],
    ],
  );

  final List<String> keys;
  final List<List<double?>> matrix;

  /// The measures most linked to [key], strongest first, itself left out.
  List<({String key, double value})> strongest(String key, {int count = 5}) {
    final i = keys.indexOf(key);
    if (i < 0) return const [];
    final out = [
      for (final (j, k) in keys.indexed)
        if (j != i && matrix[i][j] != null) (key: k, value: matrix[i][j]!),
    ]..sort((a, b) => b.value.abs().compareTo(a.value.abs()));
    return out.take(count).toList();
  }
}

/// What the day of a candidate gave.
enum CandidateStatus {
  trade('trade', 'trade simulé'),
  rejected('rejected', 'signal sans entrée'),
  noBreakout('no_breakout', 'pas de cassure');

  const CandidateStatus(this.wire, this.label);
  final String wire;
  final String label;

  static CandidateStatus parse(Object? v) => values.firstWhere((x) => x.wire == v);
}

/// A stock that passes trend and momentum at D−1, for the session D.
class LabCandidate {
  const LabCandidate({
    required this.instrumentId,
    required this.symbol,
    required this.session,
    required this.sa,
    required this.status,
    required this.resultR,
    required this.marks,
    required this.counted,
  });

  factory LabCandidate.fromJson(Json j) => LabCandidate(
    instrumentId: j['instrument_id'] as String,
    symbol: j['ticker'] as String,
    session: _day(j['session']),
    sa: _number(j['sa_d1']),
    status: CandidateStatus.parse(j['status']),
    resultR: _number(j['r_net']),
    marks: [for (final m in j['marks'] as List<Object?>) TradeMark.parse(m)],
    counted: j['counted'] as bool,
  );

  final String instrumentId;
  final String symbol;
  final DateTime session;

  /// Size the situational awareness allows at D−1; null when it is unknown.
  final double? sa;
  final CandidateStatus status;
  final double? resultR;
  final List<TradeMark> marks;

  /// Whether the results count its trade; false without a trade.
  final bool counted;
}

/// A month of `GET /lab/regime`.
class LabMonth {
  const LabMonth({
    required this.month,
    required this.sessionsBySize,
    required this.blocked,
    required this.trades,
    required this.setAside,
    required this.expectancyR,
  });

  factory LabMonth.fromJson(Json j) => LabMonth(
    month: _day('${j['month']}-01'),
    sessionsBySize: {
      for (final e in (j['sessions_by_size'] as Json).entries) double.parse(e.key): e.value! as int,
    },
    blocked: j['blocked'] as int,
    trades: j['trades'] as int,
    setAside: j['set_aside'] as int,
    expectancyR: _number(j['expectancy_r']),
  );

  /// First day of the month.
  final DateTime month;
  final Map<double, int> sessionsBySize;

  /// Sessions without a known size.
  final int blocked;

  /// Trades in the expectancy, then those left out of it.
  final int trades;
  final int setAside;
  final double? expectancyR;
}

/// An entry signal with its filters (EXE-007).
class DaySignal {
  const DaySignal({
    required this.time,
    required this.price,
    required this.entered,
    required this.filters,
  });

  factory DaySignal.fromJson(Json j) => DaySignal(
    time: DateTime.parse(j['time'] as String),
    price: _number(j['price'])!,
    entered: j['entered'] as bool,
    filters: _list(j['filters'], RuleCheck.fromJson),
  );

  final DateTime time;
  final double price;
  final bool entered;
  final List<RuleCheck> filters;
}

/// `GET /lab/days/{instrument_id}/{session}?pivot=&signal=`: a stock on a day, bar by bar.
class LabDay {
  const LabDay({
    required this.instrumentId,
    required this.symbol,
    required this.session,
    required this.sa,
    required this.status,
    required this.pivot,
    required this.pivotKey,
    required this.rangeMinutes,
    required this.rangeHigh,
    required this.rangeLow,
    required this.threshold,
    required this.bars,
    required this.signals,
    required this.replay,
  });

  factory LabDay.fromJson(Json j) {
    final pivot = j['pivot'] as Json, range = j['opening_range'] as Json;
    return LabDay(
      instrumentId: j['instrument_id'] as String,
      symbol: j['ticker'] as String,
      session: _day(j['session']),
      sa: _number(j['sa_d1']),
      status: CandidateStatus.parse(j['status']),
      pivot: _number(pivot['price']),
      pivotKey: pivot['key'] as String,
      rangeMinutes: range['minutes'] as int,
      rangeHigh: _number(range['high'])!,
      rangeLow: _number(range['low'])!,
      threshold: _number(j['threshold']),
      bars: _list(j['intraday'], Bar.fromJson),
      signals: _list(j['signals'], DaySignal.fromJson),
      replay: j['replay'] == null ? null : TradeReplay.fromJson(j['replay'] as Json),
    );
  }

  final String instrumentId;
  final String symbol;
  final DateTime session;
  final double? sa;
  final CandidateStatus status;
  final double? pivot;

  /// `pivot3`, `pivot5` or `pivot_base`.
  final String pivotKey;
  final int rangeMinutes;
  final double rangeHigh;
  final double rangeLow;

  /// Price that triggers the entry: above the pivot and the opening range.
  final double? threshold;

  /// 5-minute bars of the session.
  final List<Bar> bars;
  final List<DaySignal> signals;

  /// The simulated trade, in the shape of the replay of a run; null without entry.
  final TradeReplay? replay;
}

/// Answer to a chart of the review.
enum SetupAnswer {
  yes('yes', 'Oui'),
  no('no', 'Non'),
  maybe('maybe', 'Bof');

  const SetupAnswer(this.wire, this.label);
  final String wire;
  final String label;

  static SetupAnswer parse(Object? v) => values.firstWhere((x) => x.wire == v);
}

/// `GET /lab/labels`: an answer kept in DATA_ROOT.
class SetupLabel {
  const SetupLabel({
    required this.session,
    required this.instrumentId,
    required this.symbol,
    required this.answer,
    required this.rulesShown,
    required this.blind,
  });

  factory SetupLabel.fromJson(Json j) => SetupLabel(
    session: _day(j['session']),
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    answer: SetupAnswer.parse(j['answer']),
    rulesShown: j['rules_shown'] as bool,
    blind: j['blind'] as bool,
  );

  final DateTime session;
  final String instrumentId;
  final String symbol;
  final SetupAnswer answer;

  /// Said by the application: the measures and verdicts, or the bar of D, had been seen.
  final bool rulesShown;

  /// Said by the backend (ADR 0105): saved before it showed the lines of the engine or the bar
  /// of D, and [rulesShown] false. Only a blind label tunes the detector (D85).
  final bool blind;
}

/// Quick label of a chart; several may apply.
enum SetupTag {
  ascendingFlag('ascending_flag', 'Drapeau ascendant'),
  descendingFlag('descending_flag', 'Drapeau descendant'),
  flatBase('flat_base', 'Base plate'),
  triangle('triangle', 'Triangle'),
  other('other', 'Autre');

  const SetupTag(this.wire, this.label);
  final String wire;
  final String label;

  static SetupTag? parse(Object? v) => values.where((x) => x.wire == v).firstOrNull;
}

/// The consolidation is there, but D is not its day: the right one comes after ([tooEarly]) or
/// came before ([tooLate]).
/// When the consolidation was shown (D85): too early, the right day comes k sessions after D;
/// too late, it was k sessions before D.
enum SeenWhen {
  tooEarly('too_early', 'Vue trop tôt', 'après'),
  tooLate('too_late', 'Vue trop tard', 'avant');

  const SeenWhen(this.wire, this.label, this.side);
  final String wire;
  final String label;

  /// Where the right day is, from D.
  final String side;

  /// The chip: what it means, said in full.
  String get explained => '$label : bon jour $side D';

  /// « bon jour : 2 séances avant D ».
  String rightDay(int sessions) =>
      'bon jour : $sessions ${sessions > 1 ? 'séances' : 'séance'} $side D';

  static SeenWhen parse(Object? v) => values.firstWhere((x) => x.wire == v);
}

/// [sessions]: from D to the right day.
typedef SetupTiming = ({SeenWhen seen, int sessions});

/// A price at a session, at the scale of the chart it is drawn on (that of D).
typedef LinePoint = ({DateTime session, double price});

/// An end of the owner's line: [snapped] when the magnet put it on the top of a body, free (the
/// price under the pointer, on any session of the chart) otherwise; null for a line drawn before
/// the flag was kept.
typedef DrawnEnd = ({LinePoint point, bool? snapped});

/// Both ends of a line, with what the magnet did.
(DrawnEnd, DrawnEnd) drawnEnds(LinePoint a, LinePoint b, {bool? aSnapped, bool? bSnapped}) =>
    ((point: a, snapped: aSnapped), (point: b, snapped: bSnapped));

/// What a line of the owner is (ADR 0106, supports): the resistance, the low of the consolidation,
/// or a wider support. At most one of each on a chart.
enum DrawnSlot {
  resistance('resistance', null, 'résistance'),
  support('support', 'consolidation_low', 'support'),
  widerSupport('support', 'wider', 'support large');

  const DrawnSlot(this.kind, this.role, this.label);

  /// Its type, and which of the two supports it is.
  final String kind;
  final String? role;
  final String label;

  bool get isSupport => this != resistance;
  static const supports = [support, widerSupport];

  /// A line kept without a type is a resistance: there was nothing else.
  static DrawnSlot parse(Json line) {
    final kind = line['kind'] ?? resistance.kind, role = line['role'];
    return values.firstWhere((s) => s.kind == kind && s.role == role);
  }

  Json toJson() => {'kind': kind, 'role': ?role};
}

LinePoint _point(Object? v) {
  final j = v as Json;
  return (session: _day(j['date']), price: _number(j['price'])!);
}

/// `GET /lab/drawn-lines`: a line as the owner draws it (ADR 0033), straight by session and
/// prolonged to D. One per chart and [slot].
class DrawnLine {
  const DrawnLine({
    required this.session,
    required this.instrumentId,
    required this.symbol,
    required this.start,
    required this.end,
    this.startSnapped,
    this.endSnapped,
    this.blind,
    this.slot = DrawnSlot.resistance,
  });

  factory DrawnLine.fromJson(Json j) => DrawnLine(
    session: _day(j['session']),
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    start: _point(j['start']),
    end: _point(j['end']),
    startSnapped: (j['start'] as Json)['snapped'] as bool?,
    endSnapped: (j['end'] as Json)['snapped'] as bool?,
    blind: j['blind'] as bool,
    slot: DrawnSlot.parse(j),
  );

  final DrawnSlot slot;

  final DateTime session;
  final String instrumentId;
  final String symbol;
  final LinePoint start;
  final LinePoint end;

  /// Whether the magnet put each end on the top of a body (« aimanté ») or the owner placed it
  /// freely (« libre »); null when not known.
  final bool? startSnapped;
  final bool? endSnapped;

  /// The same line with the mark of the backend; the flags of the ends as sent when it does not
  /// give them back.
  DrawnLine marked(DrawnLine kept) => DrawnLine(
    session: session,
    instrumentId: instrumentId,
    symbol: symbol,
    start: start,
    end: end,
    startSnapped: kept.startSnapped ?? startSnapped,
    endSnapped: kept.endSnapped ?? endSnapped,
    blind: kept.blind,
    slot: slot,
  );

  /// Said by the backend (ADR 0105): drawn before it showed the lines of the engine or the bar
  /// of D. Null on a line not saved yet.
  final bool? blind;

  /// Body of the `PUT`: each end with its flag « aimanté / libre » when known (`DrawnPoint`).
  /// The type goes with a support only: the backend refuses it until it keeps the supports.
  Json toJson() => {
    'symbol': symbol,
    if (slot.isSupport) ...slot.toJson(),
    'points': [
      for (final (p, s) in [(start, startSnapped), (end, endSnapped)])
        {'date': p.session.toIso8601String().substring(0, 10), 'price': p.price, 'snapped': ?s},
    ],
  };
}

/// `GET /lab/notes`: what the owner writes on a chart beside the answer (ADR 0105).
class SetupNote {
  const SetupNote({
    required this.session,
    required this.instrumentId,
    required this.symbol,
    this.comment = '',
    this.tags = const {},
    this.timing,
    this.blind,
  });

  SetupNote.of(SetupChart chart)
    : this(session: chart.session, instrumentId: chart.instrumentId, symbol: chart.symbol);

  factory SetupNote.fromJson(Json j) => SetupNote(
    session: _day(j['session']),
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    comment: j['comment'] as String,
    tags: {for (final t in j['tags'] as List<Object?>) ?SetupTag.parse(t)},
    timing: switch (j['timing']) {
      null => null,
      final t => (seen: SeenWhen.parse((t as Json)['seen']), sessions: t['sessions'] as int),
    },
    blind: j['blind'] as bool,
  );

  final DateTime session;
  final String instrumentId;
  final String symbol;
  final String comment;
  final Set<SetupTag> tags;
  final SetupTiming? timing;

  /// Said by the backend (ADR 0105), as for [DrawnLine.blind]. Null on a note not saved yet.
  final bool? blind;

  bool get isEmpty => comment.trim().isEmpty && tags.isEmpty && timing == null;

  SetupNote withComment(String v) => _with(comment: v);
  SetupNote withTags(Set<SetupTag> v) => _with(tags: v);
  SetupNote withTiming(SetupTiming? v) => _with(timing: () => v);

  /// The same note with the mark of the backend.
  SetupNote withBlind(bool? v) => _with(blind: v, marked: true);

  /// An edit is a new note: not saved yet, without mark.
  SetupNote _with({
    String? comment,
    Set<SetupTag>? tags,
    SetupTiming? Function()? timing,
    bool? blind,
    bool marked = false,
  }) => SetupNote(
    session: session,
    instrumentId: instrumentId,
    symbol: symbol,
    comment: comment ?? this.comment,
    tags: tags ?? this.tags,
    timing: timing == null ? this.timing : timing(),
    blind: marked ? blind : null,
  );

  /// Body of the `PUT`: the whole note, which replaces the previous one.
  Json toJson() => {
    'symbol': symbol,
    'comment': comment.trim(),
    'tags': [
      for (final t in SetupTag.values)
        if (tags.contains(t)) t.wire,
    ],
    'timing': switch (timing) {
      null => null,
      final t => {'seen': t.seen.wire, 'sessions': t.sessions},
    },
  };
}

/// `GET /lab/lines/{instrument_id}/{session}`: a resistance on the bodies, as the engine draws
/// it (ADR 0033). v0 (`pivot_line5`, `pivot_line10`) starts from the top of the impulse,
/// [scale] being that of the impulse; v1 (`pivot_line_v1`, D86) is the last segment of the
/// envelope of the bodies, [scale] being the window, in sessions.
class PivotLine {
  const PivotLine({
    required this.key,
    required this.scale,
    required this.start,
    required this.end,
    required this.value,
    required this.touches,
  });

  factory PivotLine.fromJson(Json j) => PivotLine(
    key: j['key'] as String,
    scale: j['scale'] as int,
    start: _point(j['start']),
    end: _point(j['end']),
    value: _number(j['value'])!,
    touches: j['touches'] as int,
  );

  static const envelopeKey = 'pivot_line_v1';

  /// Pivot of the dataset: `pivot_line5`, `pivot_line10` or `pivot_line_v1`.
  final String key;
  final int scale;

  /// The last segment of the envelope of the bodies (v1), not a line from the impulse (v0).
  bool get envelope => key == envelopeKey;
  final LinePoint start;

  /// At D−1.
  final LinePoint end;

  /// Price at D: the pivot.
  final double value;

  /// Bodies within 0.1 ADR of the line.
  final int touches;
}

/// Daily bar of a chart to label, with its moving averages.
typedef SetupBar = ({Bar bar, double? ma10, double? ma20, double? ma50});

/// What an earlier definition of the base says of a chart.
class BaseVerdict {
  const BaseVerdict({required this.label, required this.verdict, required this.checks});

  factory BaseVerdict.fromJson(Json j) => BaseVerdict(
    label: j['label'] as String,
    verdict: Verdict.parse(j['verdict']),
    checks: _list(j['checks'], RuleCheck.fromJson),
  );

  final String label;
  final Verdict verdict;
  final List<RuleCheck> checks;
}

/// A chart to label. It never holds the session itself, nor what came next.
class SetupChart {
  const SetupChart({
    required this.instrumentId,
    required this.symbol,
    required this.session,
    required this.bars,
    required this.measures,
    required this.verdicts,
    this.previousSession,
    this.nextSession,
  });

  factory SetupChart.fromJson(Json j) {
    final session = _day(j['session']);
    return SetupChart(
      instrumentId: j['instrument_id'] as String,
      symbol: j['ticker'] as String,
      session: session,
      // The backend stops at D−1; a bar of D or later would give the answer away.
      bars: [
        for (final b in j['daily'] as List<Object?>)
          if (_day((b as Json)['time']).isBefore(session))
            (
              bar: Bar.fromJson(b),
              ma10: _number(b['ma10']),
              ma20: _number(b['ma20']),
              ma50: _number(b['ma50']),
            ),
      ],
      previousSession: j['previous_session'] == null ? null : _day(j['previous_session']),
      nextSession: j['next_session'] == null ? null : _day(j['next_session']),
      measures: {
        for (final e in (j['measures'] as Json).entries)
          e.key: switch (e.value) {
            final bool b => b ? 1 : 0,
            final v => _number(v),
          },
      },
      verdicts: _list(j['verdicts'], BaseVerdict.fromJson),
    );
  }

  final String instrumentId;
  final String symbol;

  /// D: the chart ends the session before.
  final DateTime session;
  final List<SetupBar> bars;

  /// The sessions beside D, null at an end of the training.
  final DateTime? previousSession;
  final DateTime? nextSession;

  /// Hidden until the answer, like the verdicts. By column of the dataset (impulse, channel, tightening, volume); a flag is 0 or 1.
  final Map<String, double?> measures;

  /// The base of V2 and version 0.7.1, for comparison.
  final List<BaseVerdict> verdicts;
}
