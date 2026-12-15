// Illustrative market regime of the fixtures (SPEC section 14): VIX, index proxies above
// their SMA20, extension of SPY. Synthetic series derived from the simulated SPY, read at
// D-1 as the engine does. Not market data.
import 'dart:math';

const vixMax = 20.0, participationMin = 2, extensionMax = 5.0, noteMin = 1.5, noteAggressive = 3.0;

class RegimeDay {
  const RegimeDay({
    required this.close,
    required this.ma20,
    required this.ma50,
    required this.vix,
    required this.indicesAbove,
    required this.extension,
    required this.note,
  });

  /// Values of the close of D-1.
  final double close, ma20, ma50, vix, extension;
  final int indicesAbove;

  /// Session note at the entries of D (one per session here).
  final double note;

  int get unfavorable =>
      (vix > vixMax ? 1 : 0) +
      (indicesAbove < participationMin ? 1 : 0) +
      (extension >= extensionMax ? 1 : 0);

  /// Largest size the daily part leaves possible: a low note can only lower it.
  double get sizeMax => switch (unfavorable) {
    0 => indicesAbove == 3 ? 1.5 : 1.0,
    1 => 0.5,
    _ => 0.25,
  };

  /// SA of the entries of the session, note included.
  double get sizeUsed {
    final n = unfavorable + (note < noteMin ? 1 : 0);
    if (n >= 2) return 0.25;
    if (n == 1) return 0.5;
    return indicesAbove == 3 && note >= noteAggressive ? 1.5 : 1.0;
  }
}

/// One day per value of [spy]; the sessions before the first one come from [rnd].
List<RegimeDay> regimeDays(List<double> spy, Random rnd) {
  double gauss() => sqrt(-2 * log(1 - rnd.nextDouble())) * cos(2 * pi * rnd.nextDouble());
  const warmup = 60;
  final closes = <double>[spy.first];
  for (var i = 0; i < warmup; i++) {
    closes.insert(0, closes.first / (1.0006 + gauss() * 0.007));
  }
  closes.addAll(spy.skip(1));
  // QQQ and IWM: the same moves, more or less strong, with their own noise.
  final proxies = [
    closes,
    for (final beta in [1.15, 1.05])
      () {
        final out = [100.0];
        for (var i = 1; i < closes.length; i++) {
          out.add(out.last * (1 + beta * (closes[i] / closes[i - 1] - 1) + gauss() * 0.004));
        }
        return out;
      }(),
  ];
  double mean(List<double> xs, int end, int n) {
    var s = 0.0;
    for (var i = end - n + 1; i <= end; i++) {
      s += xs[i];
    }
    return s / n;
  }

  final out = <RegimeDay>[];
  var own = 0.0; // slow part of the VIX that SPY does not explain
  for (var d = warmup; d < closes.length; d++) {
    final k = d - 1; // D-1
    final moves = [for (var i = k - 19; i <= k; i++) closes[i] / closes[i - 1] - 1];
    final vol = sqrt(moves.fold(0.0, (s, r) => s + r * r) / moves.length * 252) * 100;
    final high = closes.sublist(max(0, k - 60), k + 1).reduce(max);
    own = 0.95 * own + gauss() * 0.5;
    final atr = mean([for (final m in moves) m.abs() * closes[k] * 1.35], 19, 14);
    final ma50 = mean(closes, k, 50);
    out.add(
      RegimeDay(
        close: closes[k],
        ma20: mean(closes, k, 20),
        ma50: ma50,
        vix: max(9.5, 6 + 0.5 * vol + 75 * (1 - closes[k] / high) + own),
        indicesAbove: proxies.where((p) => p[k] > mean(p, k, 20)).length,
        extension: max(-12, (closes[k] - ma50) / atr),
        note: (1.9 + gauss() * 0.75).clamp(-1.0, 4.0),
      ),
    );
  }
  return out;
}
