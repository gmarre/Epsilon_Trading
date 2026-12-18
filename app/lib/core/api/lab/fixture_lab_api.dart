import '../models.dart';
import '../noam_api.dart';
import 'candidate_table.dart';
import 'lab_api.dart';
import 'lab_models.dart';
import 'measure_labels.dart';

/// [LabApi] on the illustrative files of `assets/fixtures/api/lab/`. The views of the
/// dataset are computed here, as the backend will; labels last as long as the application.
class FixtureLabApi implements LabApi {
  FixtureLabApi(this._get);

  /// Reads a JSON file of the fixtures; throws [NotFoundException].
  final Future<Json> Function(String path) _get;

  final _labels = <(DateTime, String), SetupLabel>{};
  final _notes = <(DateTime, String), SetupNote>{};
  final _lines = <(DateTime, String), DrawnLine>{};

  late final Future<CandidateTable> _table = _get('lab/candidates_v1.json')
      .then(CandidateTable.new);

  static String _date(DateTime d) => d.toIso8601String().substring(0, 10);

  static const _drawn = 'Données d\'illustration : seules les séances à étiqueter ont';

  @override
  Future<LabDataset> getDataset() async => LabDataset.fromJson((await _table).dataset());

  @override
  Future<MeasureProfile> getMeasure(
    String key,
    TradeReading reading, {
    int? year,
    double? sa,
  }) async {
    final table = await _table;
    if (!table.hasMeasure(key)) throw NotFoundException('Mesure inconnue : $key.');
    return MeasureProfile.fromJson(table.measure(key, reading, year: year, sa: sa));
  }

  @override
  Future<MeasureCorrelations> getCorrelations() async =>
      MeasureCorrelations.fromJson((await _table).correlations());

  @override
  Future<List<LabMonth>> getMonths(TradeReading reading) async => [
    for (final m in (await _table).months(reading)['months'] as List<Object?>)
      LabMonth.fromJson(m as Json),
  ];

  @override
  Future<List<LabCandidate>> listCandidates(
    TradeReading reading, {
    DateTime? session,
    DateTime? month,
    CandidateStatus? status,
  }) async {
    final json = (await _table).candidates(
      reading,
      session: session == null ? null : _date(session),
      month: month == null ? null : _date(month).substring(0, 7),
      status: status?.wire,
    );
    return [for (final c in json['items'] as List<Object?>) LabCandidate.fromJson(c as Json)];
  }

  @override
  Future<LabDay> getDay(String instrumentId, DateTime session, TradeReading reading) async {
    if (reading.pivot != 'pivot5' || reading.signal != EntrySignal.entered) {
      throw NotFoundException(
        'Données d\'illustration : les journées sont dessinées pour le pivot '
        '« ${pivotLabel('pivot5')} » et le premier signal accepté seulement.',
      );
    }
    final symbol = instrumentId.split(':').elementAtOrNull(1) ?? instrumentId;
    try {
      return LabDay.fromJson(await _get('lab/days/${_date(session)}_$symbol.json'));
    } on NotFoundException {
      throw const NotFoundException('$_drawn des bougies de 5 minutes.');
    }
  }

  @override
  Future<List<SetupChart>> getReview(DateTime session) async {
    try {
      final json = await _get('lab/review/${_date(session)}.json');
      return [for (final c in json['items'] as List<Object?>) SetupChart.fromJson(c as Json)];
    } on NotFoundException {
      throw const NotFoundException('$_drawn des graphiques à juger.');
    }
  }

  static const _beside = NotFoundException(
    'Données d\'illustration : un titre est dessiné trois séances avant et après la séance à '
    'étiqueter.',
  );

  /// The bars of a stock around a reviewed session, written once, with what depends on the day.
  Future<Json> _around(String instrumentId, DateTime session) async {
    for (final reviewed in (await getDataset()).reviewedSessions) {
      final json = await _get('lab/charts/${_date(reviewed)}.json');
      for (final stock in (json['items'] as List<Object?>).cast<Json>()) {
        final known = stock['instrument_id'] == instrumentId;
        if (known && (stock['lines'] as Json).containsKey(_date(session))) return stock;
      }
    }
    throw _beside;
  }

  @override
  Future<SetupChart> getSetupChart(String instrumentId, DateTime session) async {
    final stock = await _around(instrumentId, session);
    for (final day in (stock['days'] as List<Object?>).cast<Json>()) {
      if (day['session'] != _date(session)) continue;
      return SetupChart.fromJson({
        ...day,
        'instrument_id': instrumentId,
        'ticker': stock['ticker'],
        // Bars of the day and after are left out by the model.
        'daily': stock['daily'],
      });
    }
    throw _beside; // the reviewed session itself is in the review
  }

  @override
  Future<List<PivotLine>> getPivotLines(String instrumentId, DateTime session) async {
    final lines = (await _around(instrumentId, session))['lines'] as Json;
    return [for (final l in lines[_date(session)] as List<Object?>) PivotLine.fromJson(l as Json)];
  }

  @override
  Future<List<SetupLabel>> listLabels({DateTime? session}) async => [
    for (final l in _labels.values)
      if (session == null || l.session == session) l,
  ];

  @override
  Future<SetupLabel> saveLabel(
    SetupChart chart,
    SetupAnswer answer, {
    required bool rulesShown,
  }) async {
    final key = (chart.session, chart.instrumentId);
    return _labels[key] = SetupLabel(
      session: chart.session,
      instrumentId: chart.instrumentId,
      symbol: chart.symbol,
      answer: answer,
      rulesShown: rulesShown || (_labels[key]?.rulesShown ?? false),
    );
  }

  @override
  Future<void> deleteLabel(SetupChart chart) async =>
      _labels.remove((chart.session, chart.instrumentId));

  @override
  Future<List<SetupNote>> listNotes() async => [..._notes.values];

  @override
  Future<void> saveNote(SetupNote note) async => _notes[(note.session, note.instrumentId)] = note;

  @override
  Future<void> deleteNote(DateTime session, String instrumentId) async =>
      _notes.remove((session, instrumentId));

  @override
  Future<List<DrawnLine>> listDrawnLines() async => [..._lines.values];

  @override
  Future<void> saveDrawnLine(DrawnLine line) async =>
      _lines[(line.session, line.instrumentId)] = line;

  @override
  Future<void> deleteDrawnLine(DateTime session, String instrumentId) async =>
      _lines.remove((session, instrumentId));
}
