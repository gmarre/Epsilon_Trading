import 'lab_models.dart';

/// The laboratory part of the backend (`/lab`, ADR 0104), on the training period only.
abstract interface class LabApi {
  /// `GET /lab/dataset`: manifest and dictionary of the dataset.
  Future<LabDataset> getDataset();

  /// `GET /lab/measures/{key}?pivot=&signal=&exclude_flagged=&year=&sa=`: results by decile of a measure.
  Future<MeasureProfile> getMeasure(String key, TradeReading reading, {int? year, double? sa});

  /// `GET /lab/correlations`: rank correlations between the measures.
  Future<MeasureCorrelations> getCorrelations();

  /// `GET /lab/regime?pivot=&signal=&exclude_flagged=`: one point per month.
  Future<List<LabMonth>> getMonths(TradeReading reading);

  /// `GET /lab/candidates?pivot=&signal=&exclude_flagged=&session=&month=&status=`, by session
  /// then ticker. Trades left out of the results are listed too, marked.
  Future<List<LabCandidate>> listCandidates(
    TradeReading reading, {
    DateTime? session,
    DateTime? month,
    CandidateStatus? status,
  });

  /// `GET /lab/days/{instrument_id}/{session}?pivot=&signal=`.
  Future<LabDay> getDay(String instrumentId, DateTime session, TradeReading reading);

  /// `GET /lab/review/{session}`: the charts of a session, ending at D−1.
  Future<List<SetupChart>> getReview(DateTime session);

  /// `GET /lab/charts/{instrument_id}/{session}`: the same stock on any session of the training,
  /// in the shape of a chart of the review; it ends the session before too (ADR 0105).
  Future<SetupChart> getSetupChart(String instrumentId, DateTime session);

  /// `GET /lab/labels?session=`; all of them when [session] is null.
  Future<List<SetupLabel>> listLabels({DateTime? session});

  /// `PUT /lab/labels/{session}/{instrument_id}`: kept in DATA_ROOT, never in the repository.
  Future<SetupLabel> saveLabel(SetupChart chart, SetupAnswer answer, {required bool rulesShown});

  /// `DELETE /lab/labels/{session}/{instrument_id}`.
  Future<void> deleteLabel(SetupChart chart);

  /// `GET /lab/lines/{instrument_id}/{session}`: the resistances the engine draws, none for an
  /// impulse it does not know.
  Future<List<PivotLine>> getPivotLines(String instrumentId, DateTime session);

  /// Whether the backend keeps the supports beside the resistance (ADR 0106, supports). Until it
  /// does, none is offered to draw.
  bool get keepsSupports;

  /// `GET /lab/drawn-lines`: every line drawn by the owner.
  Future<List<DrawnLine>> listDrawnLines();

  /// `PUT /lab/drawn-lines/{session}/{instrument_id}`: the line as kept, with its mark.
  Future<DrawnLine> saveDrawnLine(DrawnLine line);

  /// `DELETE /lab/drawn-lines/{session}/{instrument_id}`, with `?kind=&role=` for a support.
  Future<void> deleteDrawnLine(
    DateTime session,
    String instrumentId, {
    DrawnSlot slot = DrawnSlot.resistance,
  });

  /// `GET /lab/notes`: every comment and quick label (ADR 0105).
  Future<List<SetupNote>> listNotes();

  /// `PUT /lab/notes/{session}/{instrument_id}`: the note as kept, with its mark.
  Future<SetupNote> saveNote(SetupNote note);

  /// `DELETE /lab/notes/{session}/{instrument_id}`.
  Future<void> deleteNote(DateTime session, String instrumentId);
}
