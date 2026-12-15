import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/core/api/noam_api.dart';

/// Every fixture parses with the models of the provisional contract, and the
/// fixtures agree with each other.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final api = FixtureNoamApi();

  test('lists the runs, most recent first', () async {
    final runs = await api.listRuns();
    expect(runs.map((r) => r.id), ['129', '128', '127', '126', '125', '124']);
    expect(runs.first.status, RunStatus.running);
    expect(runs.first.headline, isNull);
    expect(runs.first.progress, closeTo(0.42, 1e-9));
    expect(runs.firstWhere((r) => r.id == '126').error, contains('verrouillée'));
  });

  test('every finished run has consistent details, trades, equity and funnel', () async {
    final finished = (await api.listRuns()).where((r) => r.status == RunStatus.succeeded);
    expect(finished, hasLength(3));
    for (final run in finished) {
      final detail = await api.getRun(run.id);
      final funnel = await api.getRunFunnel(run.id);
      expect(funnel.steps.first.key, 'universe');

      // D77: constant risk is the reference, the defensive levels are for comparison.
      expect(detail.reference!.profile, RunProfile.constantRisk);
      expect(detail.companion!.profile, RunProfile.defensive);
      expect(run.headline!.trades, detail.reference!.metrics.trades);
      for (final results in detail.profiles) {
        final m = results.metrics;
        final defensive = results.profile == RunProfile.defensive;
        final trades = await api.getRunTrades(run.id, profile: results.profile);
        final equity = await api.getRunEquity(run.id, profile: results.profile);
        // Trades « à blanc » (D76) are listed but are not results.
        expect(trades.where((t) => !t.shadow), hasLength(m.trades));
        expect(trades.any((t) => t.shadow), defensive);
        expect(trades.where((t) => t.shadow), everyElement(_noCapital));
        expect(equity.every((p) => (p.level != null) == defensive), isTrue);
        expect(results.byYear.fold(0, (s, y) => s + y.trades), m.trades);
        expect(results.byRegime.fold(0, (s, r) => s + r.trades), m.trades);
        expect(equity.first.date, detail.summary.period.start);
        expect(
          equity.map((p) => p.drawdown).reduce((a, b) => a < b ? a : b),
          closeTo(m.maxDrawdown, 1e-4),
        );
        expect(equity.every((p) => p.drawdown <= 0), isTrue);
        for (final t in trades) {
          expect(t.entryTime.isUtc, isTrue);
          expect(t.initialStop, lessThan(t.entryPrice));
          expect(t.exitTime.isAfter(t.entryTime), isTrue);
          if (!t.shadow) expect(t.fillPrice, lessThan(t.entryPrice)); // slippage
          expect(t.slippageBps, t.shadow ? isNull : isIn([5, 10, 20])); // tiers of D24
        }
      }
    }
  });

  test('a run that is not finished has no metrics', () async {
    final detail = await api.getRun('129');
    expect(detail.reference, isNull);
    expect(detail.profiles, isEmpty);
  });

  test('daily bars exist for the best trade of run 128', () async {
    final trades = (await api.getRunTrades('128')).where((t) => !t.shadow);
    final best = trades.reduce((a, b) => a.resultR >= b.resultR ? a : b);
    final series = await api.getBars(best.instrumentId, tf: Timeframe.d1);
    expect(series.symbol, best.symbol);
    expect(series.bars, isNotEmpty);
    for (final b in series.bars) {
      expect(b.low, lessThanOrEqualTo(b.open < b.close ? b.open : b.close));
      expect(b.high, greaterThanOrEqualTo(b.open > b.close ? b.open : b.close));
    }
  });

  test('unknown or malformed ids are not found', () async {
    await expectLater(api.getRun('999'), throwsA(isA<NotFoundException>()));
    await expectLater(api.getRun('../runs'), throwsA(isA<NotFoundException>()));
    await expectLater(
      api.getBars('tkr:ZZZZ:2018-01-31', tf: Timeframe.m5),
      throwsA(isA<NotFoundException>()),
    );
  });
}

/// A shadow trade engages no capital: no shares, no P&L (D76).
final _noCapital = predicate<Trade>(
  (t) => t.shares == 0 && t.pnl == 0 && t.exitPrice == null,
  'no shares, no P&L, no sale',
);
