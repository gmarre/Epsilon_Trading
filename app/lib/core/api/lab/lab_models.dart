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
  });

  factory SetupLabel.fromJson(Json j) => SetupLabel(
    session: _day(j['session']),
    instrumentId: j['instrument_id'] as String,
    symbol: j['symbol'] as String,
    answer: SetupAnswer.parse(j['answer']),
    rulesShown: j['rules_shown'] as bool,
  );

  final DateTime session;
  final String instrumentId;
  final String symbol;
  final SetupAnswer answer;

  /// The measures and verdicts had been seen before an answer: not a blind label.
  final bool rulesShown;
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
    required this.pivot,
    required this.measures,
    required this.verdicts,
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
      pivot: _number(j['pivot']),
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

  /// Hidden until the answer, like all that follows.
  final double? pivot;

  /// By column of the dataset (impulse, channel, tightening, volume); a flag is 0 or 1.
  final Map<String, double?> measures;

  /// The base of V2 and version 0.7.1, for comparison.
  final List<BaseVerdict> verdicts;
}
