// Illustrative replays of four trades of the fixtures (`GET /runs/{id}/trades/{id}/replay`).
//
// The 5-minute bars are synthetic: each session follows way points in R (0 = entry, -1 =
// initial stop). The management rules of NOAM 0.7.1 (MM-006, TG-002 to TG-004, D79, D80)
// are then played on them, so that the stops, their quantities and the sales follow from
// the candles. The last sale closes the trade at the result the run already has. Not the
// engine, not market data.
import 'dart:math';

const barsPerSession = 78; // 09:30 to 16:00 by 5 minutes
const _tick = 0.01;
const _averageLength = 10;

/// A session in R: price at the open, way points (bar, close) and bounds of the bars.
class SessionPath {
  const SessionPath(
    this.open,
    this.points, {
    this.floor = double.negativeInfinity,
    this.ceil = double.infinity,
    this.firstLow,
  });

  final double open;
  final List<(int, double)> points;
  final double floor, ceil;

  /// Low of the 09:30 bar, under [floor]: the opening range the stops are set on.
  final double? firstLow;
}

enum ReplayScenario { movingAverage, stairs, breakeven, reviewLow }

/// Trades of the fixtures with a replay, by symbol and entry instant.
ReplayScenario? scenarioOf(String symbol, DateTime entry) =>
    switch ((symbol, entry.toIso8601String().substring(0, 10))) {
      ('HIMS', '2018-08-27') => ReplayScenario.movingAverage,
      ('NVDA', '2018-03-02') => ReplayScenario.stairs,
      ('ELF', '2018-06-01') => ReplayScenario.breakeven,
      ('FIX', '2018-07-12') => ReplayScenario.reviewLow,
      _ => null,
    };

class Replay {
  Replay(this.exitTime, this.json);

  final DateTime exitTime;
  final Map<String, Object?> json;
}

double _cents(double v) => (v * 100).roundToDouble() / 100;
double _down(double v) => ((v * 100 + 1e-7).floorToDouble()) / 100;
String _iso(DateTime d) => '${d.toIso8601String().substring(0, 19)}Z';

/// [sessions]: the sessions of the run; the trade enters at [entryIndex] and leaves at
/// [exitIndex]. [open] gives the UTC instant of 09:30 in New York. [history]: the daily bars
/// before the entry, when the caller has drawn them; a run up and a base otherwise.
Replay buildReplay({
  required ReplayScenario scenario,
  required double entry,
  required double stop,
  required int shares,
  required double r,
  required DateTime entryTime,
  required List<DateTime> sessions,
  required int entryIndex,
  required int exitIndex,
  required DateTime Function(DateTime session) open,
  List<(DateTime, DayBar)>? history,
}) {
  final rnd = Random(700 + scenario.index);
  final d = entry - stop;
  final held = sessions.sublist(entryIndex, exitIndex + 1);
  final entryBar = entryTime.difference(open(held.first)).inMinutes ~/ 5;

  // Shares of the three stops (largest remainder), then their prices (MM-006).
  final qty = [for (var k = 0; k < 3; k++) shares ~/ 3 + (k < shares % 3 ? 1 : 0)];
  final stops = [_down(entry - d / 3), _down(entry - 2 * d / 3), stop];
  double inR(double price) => (price - entry) / d;

  // Price of the last sale that gives the result of the trade.
  final double last;
  switch (scenario) {
    case ReplayScenario.movingAverage:
      final part = (shares * 0.3).round();
      last = (r * shares - 3 * part) / (shares - part);
    case ReplayScenario.stairs:
      last = (r * shares - qty[0] * inR(stops[0]) - qty[1] * inR(stops[1])) / qty[2];
    case ReplayScenario.breakeven:
      last = r;
    case ReplayScenario.reviewLow:
      last = (r * shares - qty[0] * inR(stops[0])) / (qty[1] + qty[2]);
  }

  final e = entryBar;
  final path = switch (scenario) {
    ReplayScenario.movingAverage => [
      SessionPath(-0.9, [(10, -0.5), (e - 1, -0.15), (e, 0.15), (40, 0.7), (60, 1.2), (77, 1.05)]),
      const SessionPath(1.15, [(20, 1.5), (50, 2.2), (77, 2.0)], floor: 0.8),
      const SessionPath(2.15, [(30, 2.7), (55, 3.25), (77, 3.2)], floor: 1.8),
      const SessionPath(3.35, [(40, 3.8), (77, 4.0)], floor: 3.15),
      const SessionPath(4.1, [(50, 4.7), (77, 4.6)], floor: 3.8),
      const SessionPath(4.7, [(30, 5.2), (77, 5.0)], floor: 4.4),
      const SessionPath(5.05, [(30, 5.3), (77, 4.8)], floor: 4.6),
      const SessionPath(4.6, [(40, 3.2), (77, 2.1)], floor: 1.95),
      const SessionPath(2.25, [(6, 2.4), (77, 3.9)], floor: 2.15, firstLow: 2.02),
      const SessionPath(3.95, [(50, 3.5), (77, 3.25)], floor: 3.1),
      SessionPath(last + 0.28, [
        (0, last + 0.2),
        (5, last + 0.3),
        (14, last + 0.12),
        (16, last - 0.25),
        (77, last - 0.6),
      ], firstLow: last + _tick / d),
    ],
    ReplayScenario.stairs => [
      SessionPath(-0.5, [(e - 1, -0.1), (e, 0.1), (15, 0.35), (40, -0.1), (60, -0.45), (77, -0.4)]),
      const SessionPath(-0.35, [(20, -0.2), (50, -0.78), (77, -0.7)], floor: -0.9, ceil: 0.5),
      SessionPath(last, [(30, last - 0.3), (77, last + 0.1)]),
    ],
    ReplayScenario.breakeven => [
      SessionPath(-0.4, [(e - 1, -0.05), (e, 0.1), (40, 1.2), (77, 1.5)]),
      const SessionPath(1.6, [(10, 2.2), (40, 0.6), (50, -0.15), (77, -0.5)], ceil: 2.6),
    ],
    ReplayScenario.reviewLow => [
      SessionPath(-0.5, [(e - 1, -0.05), (e, 0.1), (45, 0.5), (77, 0.15)]),
      const SessionPath(0.1, [(40, -0.42), (77, -0.25)], floor: -0.55, ceil: 0.8),
      const SessionPath(-0.2, [(40, -0.1), (77, -0.3)], floor: -0.5, ceil: 0.4),
      const SessionPath(-0.32, [(0, -0.4), (40, -0.1), (77, -0.2)], floor: -0.45, firstLow: -0.48),
      SessionPath(last, [(30, last - 0.25), (77, last + 0.15)]),
    ],
  };
  if (path.length != held.length) throw StateError('$scenario: ${held.length} sessions held');

  // --- 5-minute bars ------------------------------------------------------------------------
  final bars = <List<DayBar>>[];
  for (final (i, s) in path.indexed) {
    bars.add(
      sessionBars(
        s,
        price: entry,
        unit: d,
        rnd: rnd,
        bounds: (b) => i > 0
            ? null
            : b < e
            ? (s.floor, -0.03)
            : (scenario == ReplayScenario.stairs ? -0.55 : -0.25, s.ceil),
        busy: (b) => i == 0 && b >= e && b < e + 6,
      ),
    );
  }

  // --- daily bars: a run up, a base, the trade, then what came next -------------------------
  final from = max(0, entryIndex - 60);
  final to = min(sessions.length - 1, exitIndex + 10);
  final daily = <(DateTime, DayBar)>[];
  var close = entry - 9 * d;
  final lead = entryIndex - from;
  if (history != null) {
    daily.addAll(history);
    close = history.last.$2.close;
  }
  for (var i = history == null ? from - _averageLength : entryIndex; i <= to; i++) {
    if (i >= entryIndex && i <= exitIndex) {
      final day = bars[i - entryIndex];
      daily.add((
        sessions[i],
        DayBar(
          day.first.open,
          day.map((b) => b.high).reduce(max),
          day.map((b) => b.low).reduce(min),
          close = day.last.close,
          day.fold(0, (s, b) => s + b.volume),
        ),
      ));
      continue;
    }
    final k = i - from;
    final double target;
    if (i < entryIndex) {
      // 45 sessions of rise, then a base under the entry
      final x = k < lead - 15 ? -9 + 8.2 * max(0, k) / (lead - 15) : -0.9 - 0.4 * sin(k * 1.1);
      target = entry + x * d;
    } else {
      target = close - (scenario == ReplayScenario.movingAverage ? 0.15 : 0.05) * d;
    }
    final start = i == exitIndex + 1 ? close : close + (rnd.nextDouble() - 0.5) * 0.2 * d;
    final end = target + (rnd.nextDouble() - 0.5) * 0.5 * d;
    final limit = i < entryIndex ? entry - 0.15 * d : double.infinity;
    final bar = DayBar(
      _cents(min(start, limit)),
      _cents(min(max(start, end) + rnd.nextDouble() * 0.35 * d, limit)),
      _cents(min(start, end) - rnd.nextDouble() * 0.35 * d),
      _cents(min(end, limit)),
      900000 + rnd.nextInt(1500000),
    );
    close = bar.close;
    daily.add((i < 0 ? sessions.first.add(Duration(days: i)) : sessions[i], bar));
  }
  double averageAt(int k) {
    var s = 0.0;
    for (var j = k - _averageLength + 1; j <= k; j++) {
      s += daily[j].$2.close;
    }
    return s / _averageLength;
  }

  // --- the rules ------------------------------------------------------------------------------
  final events = <Map<String, Object?>>[];
  final orders = <Map<String, Object?>>[];
  var placed = <Map<String, Object?>>[]; // stop orders in force
  final follow = <Map<String, Object?>>[];
  final kinds = List.filled(3, 'stop_initial');
  final pnl = <double>[];
  int remaining() => qty.fold(0, (s, q) => s + q);
  double? soft;
  DateTime? exit;

  void event(
    DateTime at,
    String kind, {
    int? shares,
    double? price,
    double? stop,
    List<int> tranches = const [],
  }) => events.add({
    'time': _iso(at),
    'kind': kind,
    'qty': shares,
    'price': price,
    'stop': stop,
    'tranches': tranches,
    'remaining': remaining(),
  });

  // One order per stop price (D80), the software stop over them; an order that changes of
  // price or quantity ends, the new one starts at the same instant.
  void place(DateTime at) {
    final wanted = <Map<String, Object?>>[];
    for (var k = 0; k < 3; k++) {
      if (qty[k] == 0) continue;
      final same = wanted.where((o) => o['price'] == stops[k]).firstOrNull;
      if (same != null) {
        same['qty'] = (same['qty']! as int) + qty[k];
        (same['tranches']! as List<int>).add(k + 1);
      } else {
        wanted.add({
          'price': stops[k],
          'qty': qty[k],
          'tranches': <int>[k + 1],
          'kind': kinds[k],
          'managed_by': 'broker',
        });
      }
    }
    if (soft != null && remaining() > 0) {
      wanted.add({
        'price': soft,
        'qty': remaining(),
        'tranches': [
          for (var k = 0; k < 3; k++)
            if (qty[k] > 0) k + 1,
        ],
        'kind': 'stop_opening_range',
        'managed_by': 'software',
      });
    }
    String key(Map<String, Object?> o) =>
        '${o['price']} ${o['qty']} ${o['tranches']} ${o['managed_by']}';
    final kept = [
      for (final o in placed)
        if (wanted.any((w) => key(w) == key(o))) o,
    ];
    for (final o in placed) {
      if (!kept.contains(o)) o['to'] = _iso(at);
    }
    for (final w in wanted) {
      if (kept.any((o) => key(o) == key(w))) continue;
      final o = {'from': _iso(at), 'to': null, ...w};
      orders.add(o);
      kept.add(o);
    }
    placed = kept;
  }

  void sell(DateTime at, String kind, List<int> tranches, int n, double price, {double? stop}) {
    pnl.add(n * (price - entry));
    event(at, kind, shares: n, price: price, stop: stop, tranches: tranches);
    if (remaining() == 0) exit = at;
  }

  void raise(DateTime at, List<int> tranches, double level, String kind) {
    final moved = [
      for (final k in tranches)
        if (qty[k] > 0 && stops[k] < level - 1e-9) k,
    ];
    if (moved.isEmpty) return;
    for (final k in moved) {
      stops[k] = level;
      kinds[k] = kind;
    }
    event(
      at,
      'stop_move',
      shares: moved.fold<int>(0, (s, k) => s + qty[k]),
      stop: level,
      tranches: [for (final k in moved) k + 1],
    );
    place(at);
  }

  void partial(DateTime at, double price) {
    final part = (remaining() * 0.3).round(), left = remaining() - part;
    final active = [
      for (var k = 0; k < 3; k++)
        if (qty[k] > 0) k,
    ];
    for (final (i, k) in active.indexed) {
      qty[k] = left ~/ active.length + (i < left % active.length ? 1 : 0);
    }
    sell(at, 'target_r', [for (final k in active) k + 1], part, price);
    place(at);
  }

  var stopped = false, free = false, took = false;
  Map<String, Object?>? armed;
  event(entryTime, 'entry', shares: shares, price: entry, tranches: [1, 2, 3]);
  place(entryTime);
  for (final (i, session) in held.indexed) {
    final start = open(session), end = start.add(const Duration(minutes: 5 * barsPerSession));
    final day = i + 1;
    if (armed != null) follow.add(armed);
    for (var b = i == 0 ? e + 1 : 0; b < barsPerSession && exit == null; b++) {
      final bar = bars[i][b];
      final at = start.add(Duration(minutes: 5 * b));
      if (b == 1) {
        if (day == 4) {
          // TG-004 and D79: decision on the close of 09:34, stops moved at the Open of 09:35.
          final gain = inR(bars[i][0].close);
          if (!stopped && gain < 3) throw StateError('$scenario: J4 partial not expected');
          if (stopped && gain < 0) {
            raise(at, [0, 1, 2], _cents(bars[i][0].low - _tick), 'stop_day_low');
          }
        }
        if (armed != null) {
          final level = _cents(bars[i][0].low - _tick);
          final inPlace = [
            for (var k = 0; k < 3; k++)
              if (qty[k] > 0) stops[k],
          ].reduce(min);
          armed['opening_low'] = bars[i][0].low;
          if (level > inPlace) {
            soft = level;
            armed['stop'] = level;
            armed['outcome'] = 'held';
            event(at, 'soft_stop', shares: remaining(), stop: level);
            place(at);
          }
        }
      }
      if (soft != null && bar.low <= soft + 1e-9) {
        final level = soft, n = remaining();
        soft = null;
        armed!['outcome'] = 'hit';
        final active = [
          for (var k = 0; k < 3; k++)
            if (qty[k] > 0) k + 1,
        ];
        qty.fillRange(0, 3, 0);
        final hit = at.add(const Duration(minutes: 2));
        sell(hit, 'stop_opening_range', active, n, min(bar.open, level), stop: level);
        place(hit);
        break;
      }
      // Stops, highest first; those at the same price are one sale.
      final levels = {
        for (var k = 0; k < 3; k++)
          if (qty[k] > 0 && bar.low <= stops[k] + 1e-9) stops[k],
      }.toList()..sort((a, b) => b.compareTo(a));
      for (final level in levels) {
        final hit = [
          for (var k = 0; k < 3; k++)
            if (qty[k] > 0 && stops[k] == level) k,
        ];
        final n = hit.fold<int>(0, (s, k) => s + qty[k]);
        final kind = kinds[hit.first];
        for (final k in hit) {
          qty[k] = 0;
        }
        stopped = true;
        final gap = bar.open <= level;
        final when = gap ? at : at.add(const Duration(minutes: 2));
        sell(when, kind, [for (final k in hit) k + 1], n, min(bar.open, level), stop: level);
        place(when);
      }
      if (exit != null) break;
      final touch = at.add(const Duration(minutes: 3));
      if (!took && bar.high >= entry + 3 * d + _tick) {
        took = true;
        partial(touch, _cents(entry + 3 * d));
      }
      if (day <= 3 && bar.high >= entry + d) raise(touch, [0, 1], entry, 'stop_be');
      if (bar.high >= entry + 2 * d) raise(touch, [0, 1, 2], entry, 'stop_be');
      if (!free && [for (var k = 0; k < 3; k++) qty[k] == 0 || stops[k] >= entry].every((x) => x)) {
        free = true;
        event(touch, 'free');
      }
    }
    if (exit != null) break;
    if (soft != null) {
      soft = null;
      place(end); // back to the stops in place at the close (D80)
    }
    final k = daily.indexWhere((x) => x.$1 == session);
    final average = averageAt(k);
    armed = free && bars[i].last.close < average && i + 1 < held.length
        ? {
            'session': held[i + 1].toIso8601String().substring(0, 10),
            'signal_session': session.toIso8601String().substring(0, 10),
            'signal_close': bars[i].last.close,
            'signal_average': _cents(average),
            'opening_low': null,
            'stop': null,
            'outcome': 'not_set',
          }
        : null;
  }
  if (exit == null) throw StateError('$scenario: the trade does not end');

  // The last sale at the price that gives the result of the run (slippage included).
  final total = r * shares * d;
  final finalSale = events.last, n = finalSale['qty']! as int;
  final exact = entry + (total - (pnl.fold(0.0, (s, p) => s + p) - pnl.last)) / n;
  if ((exact - (finalSale['price']! as double)).abs() > 0.25 * d) {
    throw StateError('$scenario: last sale at ${finalSale['price']}, expected $exact');
  }
  finalSale['price'] = double.parse(exact.toStringAsFixed(4));

  Map<String, Object?> bar(Object time, DayBar b) => {
    'time': time,
    'open': b.open,
    'high': b.high,
    'low': b.low,
    'close': b.close,
    'volume': b.volume,
  };
  return Replay(exit!, {
    'direction': 'long',
    'r_price': _cents(d),
    'average': {'key': 'AVGC$_averageLength', 'label': 'MM$_averageLength'},
    'daily': [
      for (var k = _averageLength; k < daily.length; k++)
        {
          ...bar(daily[k].$1.toIso8601String().substring(0, 10), daily[k].$2),
          'average': _cents(averageAt(k)),
        },
    ],
    'intraday_tf': '5m',
    'intraday': [
      for (final (i, session) in held.indexed)
        for (final (b, x) in bars[i].indexed)
          bar(_iso(open(session).add(Duration(minutes: 5 * b))), x),
    ],
    'events': events,
    'stops': orders,
    'follow': follow,
  });
}

class DayBar {
  const DayBar(this.open, this.high, this.low, this.close, this.volume);

  final double open, high, low, close;
  final int volume;
}

/// The 5-minute bars of a session that follows [s], a path in multiples of [unit] around
/// [price]. [bounds]: floor and ceiling of a bar, those of the path when null.
List<DayBar> sessionBars(
  SessionPath s, {
  required double price,
  required double unit,
  required Random rnd,
  required (double, double)? Function(int bar) bounds,
  required bool Function(int bar) busy,
}) {
  final day = <DayBar>[];
  var previous = (-1, s.open);
  var open = s.open;
  for (var b = 0; b < barsPerSession; b++) {
    final next = s.points.firstWhere((p) => p.$1 >= b);
    while (previous.$1 < b - 1 && s.points.any((p) => p.$1 < b && p.$1 > previous.$1)) {
      previous = s.points.lastWhere((p) => p.$1 < b);
    }
    final target =
        previous.$2 + (next.$2 - previous.$2) * (b - previous.$1) / (next.$1 - previous.$1);
    var close = target + (b == next.$1 ? 0 : (rnd.nextDouble() - 0.5) * 0.12);
    var high = max(open, close) + rnd.nextDouble() * 0.06;
    var low = min(open, close) - rnd.nextDouble() * 0.06;
    var (floor, ceil) = bounds(b) ?? (s.floor, s.ceil);
    if (b == 0 && s.firstLow != null) floor = s.firstLow!;
    close = close.clamp(floor, ceil);
    high = min(high, ceil);
    low = max(low, floor);
    if (b == 0 && s.firstLow != null) low = s.firstLow!;
    final edge = b < 6 || b > 71 ? 3.0 : 1.0;
    day.add(
      DayBar(
        _cents(price + open * unit),
        _cents(price + high * unit),
        _cents(price + low * unit),
        _cents(price + close * unit),
        (edge * (6000 + rnd.nextInt(14000)) * (busy(b) ? 3 : 1)).round(),
      ),
    );
    open = close;
  }
  return day;
}
