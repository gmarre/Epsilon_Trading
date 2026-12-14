import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/core/charts/price_chart.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const nvda = 'tkr:NVDA:2018-01-31';
  final api = FixtureNoamApi();

  Future<Bar> bar(PriceScale prices, String day) async {
    final s = await api.getBars(nvda, tf: Timeframe.d1, prices: prices);
    return s.bars.firstWhere((b) => b.time == DateTime.parse('${day}T00:00:00Z'));
  }

  test('two scales only: raw as traded (corrected and marked) and adjusted', () async {
    expect(PriceScale.values.map((p) => p.label), ['Bruts (tels que cotés)', 'Ajustés (continus)']);
    final fixed = await bar(PriceScale.session, '2024-06-10');
    expect(fixed.high, 21.01);
    expect(fixed.corrected, isTrue);
  });

  test('adjusted divides the bars before the 10:1 split and multiplies their volume', () async {
    final session = await bar(PriceScale.session, '2024-06-07');
    final adjusted = await bar(PriceScale.adjusted, '2024-06-07');
    expect(adjusted.close, closeTo(session.close / 10, 0.006));
    expect(adjusted.volume, session.volume * 10);
    // After the split, both scales agree.
    final after = await bar(PriceScale.adjusted, '2024-06-11');
    expect(after.close, (await bar(PriceScale.session, '2024-06-11')).close);
  });

  test('split factor and divisor', () {
    final splits = [
      SplitEvent(date: DateTime.utc(2021, 7, 20), ratio: '4:1'),
      SplitEvent(date: DateTime.utc(2024, 6, 10), ratio: '10:1'),
    ];
    expect(splitDivisor(DateTime.utc(2020), splits), 40);
    expect(splitDivisor(DateTime.utc(2023), splits), 10);
    expect(splitDivisor(DateTime.utc(2024, 6, 10), splits), 1);
  });

  test('moving average is undefined before n bars', () {
    final bars = [
      for (var i = 1; i <= 4; i++)
        Bar(time: DateTime.utc(2024, 1, i), open: 0, high: 0, low: 0, close: i * 1.0, volume: 0),
    ];
    expect(sma(bars, 3), [null, null, 2.0, 3.0]);
  });

  test('instrument search on symbol and name', () async {
    expect((await api.searchInstruments('nvd')).single.symbol, 'NVDA');
    expect((await api.searchInstruments('vertiv')).single.symbol, 'VRT');
  });
}
