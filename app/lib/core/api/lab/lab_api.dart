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

  /// `GET /lab/labels?session=`; all of them when [session] is null.
  Future<List<SetupLabel>> listLabels({DateTime? session});

  /// `PUT /lab/labels/{session}/{instrument_id}`: kept in DATA_ROOT, never in the repository.
  Future<SetupLabel> saveLabel(SetupChart chart, SetupAnswer answer, {required bool rulesShown});

  /// `DELETE /lab/labels/{session}/{instrument_id}`.
  Future<void> deleteLabel(SetupChart chart);
}
