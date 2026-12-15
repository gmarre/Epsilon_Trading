import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/features/regime/domain/regime_stats.dart';
import 'package:noam_app/features/regime/presentation/regime_charts.dart';

RegimePoint point(
  int day, {
  double? sizeMax = 1,
  double? vix = 15,
  int? above = 3,
  double? extension = 1,
  int entries = 0,
  double? used,
}) => RegimePoint(
  session: DateTime.utc(2024, 1, day),
  close: 100,
  ma20: 99,
  ma50: 98,
  vix: vix,
  indicesAbove: above,
  extensionAtr: extension,
  unfavorable: 0,
  unknown: sizeMax == null,
  sizeMax: sizeMax,
  entries: entries,
  sizeUsedMin: used,
  sizeUsedMax: used,
);

RunRegime regimeOf(List<RegimePoint> points) => RunRegime(
  runId: '1',
  reference: 'SPY',
  indices: const ['SPY', 'QQQ', 'IWM'],
  vixMax: 20,
  participationMin: 2,
  extensionMax: 5,
  points: points,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('a span ends where the next one starts', () {
    final spans = spansOf([
      point(2, sizeMax: 1.5),
      point(3, sizeMax: 1.5),
      point(4, sizeMax: 0.5),
      point(5, sizeMax: null),
    ], (p) => p.sizeMax);
    expect(spans.map((s) => s.value), [1.5, 0.5, null]);
    expect(spans[0].to, spans[1].from);
    expect(spans[1].to, spans[2].from);
  });

  test('thresholds: VIX strictly above, participation below, extension at or above', () {
    final points = [
      point(2, vix: 20, above: 2, extension: 4.99),
      point(3, vix: 20.01, above: 1, extension: 5),
      point(4, vix: null, above: null, extension: null, sizeMax: null),
    ];
    final s = RegimeSummary(regimeOf(points), points);
    expect((s.highVix, s.lowParticipation, s.extended), (1, 1, 1));
    expect(s.bySize[null], 1);
    expect(s.sessionsWhere((x) => x > 0), 2, reason: 'a blocked session has no size');
  });

  test('sessions where the note lowered the size', () {
    final points = [
      point(2, sizeMax: 1.5, entries: 2, used: 1),
      point(3, sizeMax: 0.5, entries: 1, used: 0.5),
      point(4, sizeMax: 1),
    ];
    final s = RegimeSummary(regimeOf(points), points);
    expect((s.entries, s.entrySessions, s.loweredSessions), (3, 2, 1));
  });

  test('labels of the sizes', () {
    expect([1.5, 1.0, 0.5, 0.25, null].map(sizeLabel), ['×1,5', '×1', '×0,5', '×0,25', 'bloqué']);
  });

  test('the fixtures: no size above the allowed one, entries of the run', () async {
    final api = FixtureNoamApi();
    for (final run in ['125', '128']) {
      final regime = await api.getRunRegime(run);
      for (final p in regime.points) {
        if (p.sizeUsedMax case final used?) expect(used, lessThanOrEqualTo(p.sizeMax!));
      }
      final trades = (await api.getRunTrades(run)).where((t) => !t.shadow).length;
      expect(regime.points.fold(0, (s, p) => s + p.entries), trades);
      final years = regimeByYear(regime);
      expect(years.values.fold(0, (s, y) => s + y.sessions), regime.points.length);
    }
  });
}
