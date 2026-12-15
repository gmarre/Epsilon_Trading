// Generates the fixtures of the fake API (assets/fixtures/api/) from fixed seeds.
//
// Run from app/:  dart run tool/generate_fixtures.dart
//
// Everything here is ILLUSTRATIVE: synthetic trades, equity and bars, not market
// data and not a backtest result. Metrics are computed from the generated trades
// and equity so that every screen is internally consistent. The JSON shape follows
// the provisional contract in assets/fixtures/README.md (ARCHITECTURE §6–7).
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:yaml/yaml.dart';

import 'src/market_regime.dart';
import 'src/trade_replay.dart';

const _root = 'assets/fixtures/api';
const _schemaFile = 'strategy_schema.json';
const _strategy = {
  'id': 'noam_breakout_long',
  'name': 'NOAM breakout long',
  'version': '1.0.0',
  'hash': 'sha256:7c41d0a2e9b35f18',
  'family': 'noam_breakout_long',
};

// Default periods of the strategy (D62).
final _periods = {
  'train': (DateTime.utc(2018, 1, 1), DateTime.utc(2022, 12, 31)),
  'test': (DateTime.utc(2023, 1, 1), DateTime.utc(2024, 12, 31)),
  'validation': (DateTime.utc(2025, 1, 1), DateTime.utc(2026, 12, 31)),
};

const _symbols = [
  'CELH', 'PLTR', 'VRT', 'ANF', 'APP', 'NVDA', 'SMCI', 'AXON', 'DUOL', 'ELF', //
  'CRWD', 'ONON', 'TOST', 'HIMS', 'ENPH', 'TSLA', 'MELI', 'DECK', 'FIX', 'POWL',
];

/// Labels of the engine (`EXIT_LABELS` of pass B).
const _exitReasons = [
  ('stop initial', false),
  ('stop au plus bas du réexamen', false),
  ('stop suiveur sous MM', true),
  ("palier d'extension", true),
  ('earnings HR-05', true),
  ('J4 temps', true),
];

/// A result within ±0.1 R is « nul » (exit at breakeven), neither a loss nor a gain (D76).
const _neutralBand = 0.1;

/// Reference capital of the verdict (D76: about 25 000 €).
const _capital = 28000.0;

/// Risk rates of the drawdown levels START, DD1 to DD4, in % of the equity (MM-004).
const _levelRates = [1.0, 0.5, 0.25, 0.125, 0.0625];
const _levelNames = ['START', 'DD1', 'DD2', 'DD3', 'DD4'];

/// Drawdown ladder of MM-004 with D76: a neutral result is neither a loss nor a win, the
/// loss debt takes r as it is, shadow trades count. Illustration of the rules, not the engine.
class _Ladder {
  int level = 0;
  double debt = 0, recovery = 0;
  int losses = 0, wins = 0;

  void close(double r) {
    debt = max(0, debt - r);
    recovery += r;
    if (r < -_neutralBand) {
      losses++;
    } else {
      losses = 0;
      if (r > _neutralBand) wins++;
    }
    if (debt >= 4 || losses >= 2) {
      level = min(level + 1, _levelRates.length - 1);
      _reset();
    } else if (level > 0 && recovery >= 6 && wins >= 3) {
      level--;
      _reset();
    }
  }

  void _reset() {
    debt = 0;
    recovery = 0;
    losses = 0;
    wins = 0;
  }
}

class _RunSpec {
  const _RunSpec({
    required this.id,
    required this.status,
    required this.start,
    required this.end,
    required this.seed,
    required this.createdAt,
    required this.familyTrialCount,
    this.costMultiplier = 1.0,
    this.durationMinutes = 0,
    int? signalSeed,
    this.progress,
    this.error,
  }) : signalSeed = signalSeed ?? seed;

  /// The same run with its costs multiplied (sensitivity of the verdict, D64).
  _RunSpec withCosts(double multiplier) => _RunSpec(
    id: id,
    status: status,
    start: start,
    end: end,
    seed: seed,
    signalSeed: signalSeed,
    createdAt: createdAt,
    familyTrialCount: familyTrialCount,
    costMultiplier: multiplier,
  );

  final String id;
  final String status;
  final DateTime start;
  final DateTime end;
  final int seed;

  /// Seed of the signals and of SPY. Runs of the same strategy on the same data share it:
  /// the engine is deterministic, so they take the same trades where their periods overlap
  /// and differ only by what the run changes (period, costs).
  final int signalSeed;
  final DateTime createdAt;
  final int familyTrialCount;
  final double costMultiplier;
  final int durationMinutes;
  final double? progress;
  final String? error;
}

final _runs = [
  _RunSpec(
    id: '129',
    status: 'running',
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2024, 12, 31),
    seed: 129,
    createdAt: DateTime.utc(2026, 12, 13, 21, 2, 40),
    familyTrialCount: 4,
    progress: 0.42,
  ),
  _RunSpec(
    id: '128',
    status: 'succeeded',
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2024, 12, 31),
    seed: 128,
    createdAt: DateTime.utc(2026, 12, 12, 17, 4, 11),
    durationMinutes: 13,
    familyTrialCount: 3,
  ),
  _RunSpec(
    id: '127',
    status: 'succeeded',
    signalSeed: 128,
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2024, 12, 31),
    seed: 127,
    createdAt: DateTime.utc(2026, 12, 11, 20, 41, 5),
    durationMinutes: 4,
    familyTrialCount: 2,
    costMultiplier: 2.0,
  ),
  _RunSpec(
    id: '126',
    status: 'failed',
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2025, 6, 30),
    seed: 126,
    createdAt: DateTime.utc(2026, 12, 11, 20, 30, 52),
    familyTrialCount: 1,
    error:
        'la période de validation (2025-01-01 → 2026-12-31) est verrouillée : '
        'relancer avec --unlock-validation (déverrouillage journalisé)',
  ),
  _RunSpec(
    id: '125',
    status: 'succeeded',
    signalSeed: 128,
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2022, 12, 30),
    seed: 125,
    createdAt: DateTime.utc(2026, 12, 10, 9, 15, 0),
    durationMinutes: 11,
    familyTrialCount: 1,
  ),
  _RunSpec(
    id: '124',
    status: 'cancelled',
    start: DateTime.utc(2018, 1, 2),
    end: DateTime.utc(2022, 12, 30),
    seed: 124,
    createdAt: DateTime.utc(2026, 12, 10, 8, 50, 31),
    familyTrialCount: 1,
  ),
];

void main() {
  // Start clean, but keep the JSON Schema exported by the backend (not generated here).
  final dir = Directory(_root);
  if (dir.existsSync()) {
    for (final f in dir.listSync(recursive: true).whereType<File>()) {
      if (!f.path.replaceAll('\\', '/').endsWith(_schemaFile)) f.deleteSync();
    }
  }
  final items = <Map<String, Object?>>[];
  var barsWritten = false;
  for (final spec in _runs) {
    final summary = _summary(spec);
    if (spec.status == 'succeeded') {
      // D77: the reference profile at constant risk, the defensive one for comparison.
      final sim = _Simulation(spec)..run();
      final defensive = _Simulation(spec, ladderOn: true)..run();
      summary['headline'] = sim.headline();
      _write('runs/${spec.id}.json', {
        ...summary,
        ...sim.detail(),
        'companion': defensive.detail(),
      });
      for (final (name, s) in [(spec.id, sim), ('${spec.id}.defensive', defensive)]) {
        _write('runs/$name.trades.json', {'items': s.tradesJson()});
        _write('runs/$name.equity.json', {'points': s.equityJson()});
      }
      _write('runs/${spec.id}.funnel.json', sim.funnelJson());
      // The regime and the replays are the same for the runs on the same data: no file for 127.
      if (spec.id != '127') {
        _write('runs/${spec.id}.regime.json', sim.regimeJson());
        final items = sim.tradesJson();
        for (final (i, t) in sim.allTrades.indexed) {
          if (sim.replayOf(t) case final replay?) {
            _write('runs/${spec.id}.trade_${t.id}.replay.json', {
              'run_id': spec.id,
              'profile': 'constant_risk',
              'trade': items[i],
              ...replay.json,
            });
          }
        }
      }
      // P1-18: the diagnostic reads the training only; one run of it in the fixtures.
      if (spec.id == '125') _write('runs/${spec.id}.diagnostic.json', _diagnostic(spec, sim));
      // P1-17: the verdict is computed on a run of the training only (ADR 0029).
      if (spec.id == '125') {
        _write('runs/${spec.id}.verdict.json', _verdict(spec, sim, defensive));
      }
      if (!barsWritten) {
        final best = sim.trades.reduce((a, b) => a.r >= b.r ? a : b);
        final bars = _barsForTrade(best, sim.sessions, Random(spec.seed + 7));
        _write('instruments/${_safeId(best.instrumentId)}.bars_1d.json', bars);
        barsWritten = true;
      }
    } else {
      _write('runs/${spec.id}.json', summary);
    }
    items.add(summary);
  }
  _write('runs.json', {'items': items});
  _writeStrategies();
  _writeMarket();
  _writeData();
  stdout.writeln('Fixtures written to $_root/');
}

Map<String, Object?> _summary(_RunSpec s) {
  final touched = [
    for (final e in _periods.entries)
      if (!s.start.isAfter(e.value.$2) && !e.value.$1.isAfter(s.end)) e.key,
  ];
  return {
    'id': s.id,
    'status': s.status,
    'strategy': _strategy,
    'git_commit': 'a3f9c1e',
    'data_version': '2026-12-01',
    'created_at': _iso(s.createdAt),
    'finished_at': s.status == 'running'
        ? null
        : _iso(s.createdAt.add(Duration(minutes: s.durationMinutes, seconds: 41))),
    'period': {'start': _date(s.start), 'end': _date(s.end), 'touched': touched},
    'counts_as_trial': touched.contains('test'),
    'validation_unlocked': false,
    'family_trial_count': s.familyTrialCount,
    'capital': _capital,
    'cost_multiplier': s.costMultiplier,
    'seed': 20260000 + s.seed,
    'progress': s.progress,
    'error': s.error,
    'headline': null,
  };
}

class _Trade {
  _Trade({
    required this.symbol,
    required this.setup,
    required this.entryIndex,
    required this.exitIndex,
    required this.entryTime,
    required this.exitTime,
    required this.entry,
    required this.stop,
    required this.r,
    required this.exitReason,
    required this.regime,
    required this.shares,
    required this.pnl,
    required this.id,
    required this.fill,
    required this.slippageBps,
    this.shadow = false,
  });

  final String symbol;
  final String setup;
  final int entryIndex;
  final int exitIndex;
  final DateTime entryTime;

  /// The Open of the exit session, or the instant the replay of the trade gives.
  DateTime exitTime;
  final double entry;
  final double stop;
  final double r;
  final String exitReason;
  final double regime;
  final int shares;
  final double pnl;
  final String id;

  /// Raw Open of the fill minute, below [entry] by the slippage (ADR 0027).
  final double fill;

  /// Slippage rate of the liquidity tier (D24), in basis points.
  final int slippageBps;

  /// D76: refused only for the budget of the level or the cost check, followed without capital.
  final bool shadow;

  String get instrumentId => 'tkr:$symbol:2018-01-31';
  double get exitPrice => entry + r * (entry - stop);

  /// Sessions held, entry and exit included (as the engine counts them).
  int get holding => exitIndex - entryIndex + 1;
}

class _Simulation {
  _Simulation(this.spec, {this.ladderOn = false})
    : rnd = Random(spec.signalSeed),
      noiseRnd = Random(spec.seed + 2000),
      spyRnd = Random(spec.signalSeed + 1000),
      breakevenRnd = Random(spec.signalSeed + 3000),
      fillRnd = Random(spec.signalSeed + 4000);

  final _RunSpec spec;

  /// Defensive profile (D77): the levels size the trades, a signal refused for its budget is
  /// followed « à blanc ». Off at constant risk, where it is simply refused.
  final bool ladderOn;
  final Random rnd;

  /// Mark-to-market noise of the run, and SPY, shared by runs on the same data.
  final Random noiseRnd;
  final Random spyRnd;

  /// Exits at breakeven, apart from [rnd] so that the signals stay those of the same seed.
  final Random breakevenRnd;

  /// Slippage of the entries, apart from [rnd] for the same reason.
  final Random fillRnd;
  final sessions = <DateTime>[];

  /// Trades with capital and shadow trades (D76), in the order of their entry.
  final allTrades = <_Trade>[];
  List<_Trade> get trades => [
    for (final t in allTrades)
      if (!t.shadow) t,
  ];
  List<_Trade> get shadowTrades => [
    for (final t in allTrades)
      if (t.shadow) t,
  ];

  /// Drawdown level at each session close (index in [_levelNames]).
  final levels = <int>[];
  final equity = <double>[];
  final drawdown = <double>[];
  final benchmark = <double>[];
  final openCount = <int>[];

  /// Regime of each session (SPEC section 14), shared by the runs on the same data.
  final market = <RegimeDay>[];

  void run() {
    for (var d = spec.start; !d.isAfter(spec.end); d = d.add(const Duration(days: 1))) {
      if (d.weekday <= 5) sessions.add(d);
    }
    final n = sessions.length;
    var spy = _capital;
    for (var i = 0; i < n; i++) {
      final d = sessions[i];
      final crash = d.year == 2020 && d.month == 3 && d.day < 24;
      final drift = crash
          ? -0.012
          : const {
                  2018: 0.0000,
                  2019: 0.0010,
                  2020: 0.0009,
                  2021: 0.0010,
                  2022: -0.0008,
                  2023: 0.0009,
                  2024: 0.0009,
                }[d.year] ??
                0.0005;
      if (i > 0) spy *= 1 + drift + _gauss(spyRnd) * (crash ? 0.035 : 0.010);
      benchmark.add(_round2(spy));
    }
    market.addAll(regimeDays(benchmark, Random(spec.signalSeed + 5000)));
    final realizedDelta = List<double>.filled(n, 0);
    final open = List<int>.filled(n, 0);
    // Results closing at each session (exits at the open), for the drawdown ladder.
    final closing = List<List<double>>.generate(n, (_) => []);
    final ladder = _Ladder();
    var realized = _capital;
    for (var i = 0; i < n; i++) {
      // Exits at the open of i come before the entries of i (EXE-005).
      for (final r in closing[i]) {
        ladder.close(r);
      }
      final level = ladderOn ? ladder.level : 0;
      levels.add(level);
      if (i == n - 1) break;
      // Realized equity known at i (exits before i), used to size the new trade.
      if (i > 0) realized += realizedDelta[i - 1];
      if (rnd.nextDouble() > 0.24) continue;
      final year = sessions[i].year;
      // Quality of the signal, apart from the regime: the size follows the market of the day.
      final quality = _pick([1.5, 1.0, 1.0, 0.5, 0.25]);
      final regime = market[i].sizeUsed;
      var pWin = 0.41 + {1.5: 0.05, 1.0: 0.0, 0.5: -0.04, 0.25: -0.10}[quality]!;
      if (year == 2022) pWin -= 0.11;
      final win = rnd.nextDouble() < pWin;
      final cost = 0.03 * spec.costMultiplier;
      final double r;
      final int hold;
      final String reason;
      if (win) {
        r = min(0.3 + _expo(2.3), 12.0) - cost;
        hold = 3 + _expo(9).round();
        reason = _pick([
          for (final e in _exitReasons)
            if (e.$2) e.$1,
        ]);
      } else {
        r = -(0.85 + rnd.nextDouble() * 0.2) - cost;
        hold = 1 + rnd.nextInt(4);
        reason = _pick([
          for (final e in _exitReasons)
            if (!e.$2) e.$1,
        ]);
      }
      // Some losers are caught by the stops raised to breakeven: a « nul » result (D76).
      final breakeven = !win && breakevenRnd.nextDouble() < 0.14;
      final result = breakeven ? breakevenRnd.nextDouble() * 0.12 - 0.04 - cost : r;
      final exitIndex = min(i + hold, n - 1);
      final entry = _round2(15 + rnd.nextDouble() * 285);
      final stop = _round2(entry * (1 - (0.02 + rnd.nextDouble() * 0.03)));
      final budget = realized * _levelRates[level] / 100 * regime;
      final shares = (budget / (entry - stop)).floor();
      // Budget of the level too small, or commissions (1 $ min. per order, entry and stop)
      // above 20 % of the risk: followed « à blanc » (D76).
      final refused = shares < 1 || 2.0 > 0.2 * shares * (entry - stop);
      final shadow = refused && ladderOn;
      final pnl = shadow ? 0.0 : _round2(shares * (entry - stop) * result);
      final entryMinute = 5 + rnd.nextInt(115);
      final symbol = _pick(_symbols);
      final setup = rnd.nextDouble() < 0.7 ? 'opening_range_breakout' : 'level_breakout';
      // Liquidity tiers of D24; the entry is the Open plus the slippage.
      final tier = fillRnd.nextDouble();
      final bps = tier < 0.5 ? 5 : (tier < 0.85 ? 10 : 20);
      final slip = max(0.01, entry * bps / (10000 + bps));
      if (refused && !ladderOn) continue;
      allTrades.add(
        _Trade(
          symbol: symbol,
          setup: setup,
          entryIndex: i,
          exitIndex: exitIndex,
          entryTime: _etToUtc(sessions[i], 9, 30 + entryMinute),
          exitTime: _etToUtc(sessions[exitIndex], 9, 30),
          entry: entry,
          stop: stop,
          r: _round2(result),
          exitReason: breakeven ? 'stop au BE' : reason,
          regime: regime,
          shares: shadow ? 0 : shares,
          pnl: pnl,
          id: (allTrades.length + 1).toString().padLeft(4, '0'),
          fill: _round(entry - slip, 4),
          slippageBps: bps,
          shadow: shadow,
        ),
      );
      if (exitIndex + 1 < n) closing[exitIndex + 1].add(_round2(result));
      if (shadow) continue;
      realizedDelta[exitIndex] += pnl;
      for (var k = i; k < exitIndex; k++) {
        open[k]++;
      }
    }

    for (final t in trades) {
      if (replayOf(t) case final replay?) t.exitTime = replay.exitTime;
    }

    // Displayed equity: realized P&L plus a small mean-reverting mark-to-market term.
    var eq = _capital, noise = 0.0, peak = _capital;
    for (var i = 0; i < n; i++) {
      if (i > 0) eq += realizedDelta[i - 1];
      noise = 0.85 * noise + _gauss(noiseRnd) * 0.0025 * min(open[i], 4);
      final shown = eq * (1 + noise);
      peak = max(peak, shown);
      equity.add(_round2(shown));
      drawdown.add(shown / peak - 1);
      openCount.add(open[i]);
    }
  }

  Map<String, Object?> headline() {
    final m = _metrics();
    return {
      'trades': m['trades'],
      'expectancy_r': m['expectancy_r'],
      'profit_factor': m['profit_factor'],
      'cagr': m['cagr'],
      'max_drawdown': m['max_drawdown'],
    };
  }

  Map<String, Object?> detail() => {
    'profile': ladderOn ? 'defensive' : 'constant_risk',
    'metrics': _metrics(),
    'by_year': _byYear(),
    'by_regime': [
      for (final g in [1.5, 1.0, 0.5, 0.25])
        _group(trades.where((t) => t.regime == g).toList(), {'size_multiplier': g}),
    ],
  };

  Map<String, Object?> _metrics() {
    final wins = trades.where((t) => t.r > 0).toList();
    final losses = trades.where((t) => t.r < 0).toList();
    final grossWin = wins.fold(0.0, (s, t) => s + t.pnl);
    final grossLoss = losses.fold(0.0, (s, t) => s - t.pnl);
    final n = sessions.length;
    final years = n / 252;
    var mddIndex = 0;
    for (var i = 0; i < n; i++) {
      if (drawdown[i] < drawdown[mddIndex]) mddIndex = i;
    }
    var under = 0, maxUnder = 0;
    for (var i = 0; i < n; i++) {
      under = drawdown[i] < 0 ? under + 1 : 0;
      maxUnder = max(maxUnder, under);
    }
    final rets = [for (var i = 1; i < n; i++) equity[i] / equity[i - 1] - 1];
    final mean = rets.reduce((a, b) => a + b) / rets.length;
    final sd = sqrt(rets.fold(0.0, (s, r) => s + (r - mean) * (r - mean)) / rets.length);
    final downside = sqrt(rets.fold(0.0, (s, r) => s + (r < 0 ? r * r : 0)) / rets.length);
    final avgShares = trades.fold(0, (s, t) => s + t.shares) / trades.length;
    return {
      'trades': trades.length,
      'trades_per_month': _round(trades.length / (years * 12), 2),
      'expectancy_r': _round(_mean(trades.map((t) => t.r)), 4),
      'win_rate': _round(wins.length / trades.length, 4),
      'avg_win_r': _round(_mean(wins.map((t) => t.r)), 4),
      'avg_loss_r': _round(_mean(losses.map((t) => t.r)), 4),
      'profit_factor': _round(grossWin / grossLoss, 4),
      'cagr': _round(pow(equity.last / equity.first, 1 / years) - 1, 4),
      'max_drawdown': _round(drawdown[mddIndex], 4),
      'max_drawdown_date': _date(sessions[mddIndex]),
      'max_underwater_sessions': maxUnder,
      'sharpe': _round(mean / sd * sqrt(252), 4),
      'sortino': _round(mean / downside * sqrt(252), 4),
      'exposure': _round(_mean(openCount.map((c) => min(1.0, c * 0.16))), 4),
      'avg_holding_sessions': _round(_mean(trades.map((t) => t.holding.toDouble())), 2),
      'cost_per_trade': _round((1.0 + avgShares * 0.01) * spec.costMultiplier, 2),
      'non_executions': 3 + Random(spec.seed).nextInt(9),
      'benchmark': {
        'symbol': 'SPY',
        'cagr': _round(pow(benchmark.last / benchmark.first, 1 / years) - 1, 4),
      },
    };
  }

  List<Map<String, Object?>> _byYear() {
    final out = <Map<String, Object?>>[];
    for (final year in {for (final d in sessions) d.year}) {
      final idx = [
        for (var i = 0; i < sessions.length; i++)
          if (sessions[i].year == year) i,
      ];
      final first = idx.first == 0 ? _capital : equity[idx.first - 1];
      var peak = first, mdd = 0.0;
      for (final i in idx) {
        peak = max(peak, equity[i]);
        mdd = min(mdd, equity[i] / peak - 1);
      }
      final yearTrades = trades.where((t) => sessions[t.entryIndex].year == year).toList();
      out.add(
        _group(yearTrades, {'year': year})
          ..['return'] = _round(equity[idx.last] / first - 1, 4)
          ..['max_drawdown'] = _round(mdd, 4),
      );
    }
    return out;
  }

  Map<String, Object?> _group(List<_Trade> ts, Map<String, Object?> key) => {
    ...key,
    'trades': ts.length,
    'win_rate': ts.isEmpty ? null : _round(ts.where((t) => t.r > 0).length / ts.length, 4),
    'expectancy_r': ts.isEmpty ? null : _round(_mean(ts.map((t) => t.r)), 4),
  };

  List<Map<String, Object?>> tradesJson() => [
    for (final t in allTrades)
      {
        'trade_id': t.id,
        'instrument_id': t.instrumentId,
        'symbol': t.symbol,
        'setup': t.setup,
        'entry_time': _iso(t.entryTime),
        'entry_price': t.entry,
        'initial_stop': t.stop,
        'exit_time': _iso(t.exitTime),
        'exit_price': t.shadow ? null : _round2(t.exitPrice),
        'exit_reason': t.exitReason,
        'holding_sessions': t.holding,
        'shares': t.shares,
        'size_multiplier': t.regime,
        'result_r': t.r,
        'pnl': t.pnl,
        'shadow': t.shadow,
        'fill_price': t.shadow ? null : t.fill,
        'slippage_bps': t.shadow ? null : t.slippageBps,
      },
  ];

  List<Map<String, Object?>> equityJson() => [
    for (var i = 0; i < sessions.length; i++)
      {
        'date': _date(sessions[i]),
        'equity': equity[i],
        'drawdown': _round(drawdown[i], 5),
        'benchmark': benchmark[i],
        'level': ladderOn ? _levelNames[levels[i]] : null,
      },
  ];

  /// Replay of a trade that has one in the fixtures, null for the others.
  Replay? replayOf(_Trade t) {
    final scenario = t.shadow ? null : scenarioOf(t.symbol, t.entryTime);
    return scenario == null
        ? null
        : buildReplay(
            scenario: scenario,
            entry: t.entry,
            stop: t.stop,
            shares: t.shares,
            r: t.r,
            entryTime: t.entryTime,
            sessions: sessions,
            entryIndex: t.entryIndex,
            exitIndex: t.exitIndex,
            open: (session) => _etToUtc(session, 9, 30),
          );
  }

  /// `GET /runs/{id}/regime`: the daily part read at D-1 and the sizes of the entries.
  Map<String, Object?> regimeJson() {
    final used = <int, List<double>>{};
    for (final t in trades) {
      used.putIfAbsent(t.entryIndex, () => []).add(t.regime);
    }
    return {
      'run_id': spec.id,
      'kind': 'noam_situational_awareness',
      'period': {'start': _date(spec.start), 'end': _date(spec.end)},
      'reference': 'SPY',
      'indices': ['SPY', 'QQQ', 'IWM'],
      'vix_max': vixMax,
      'participation_min': participationMin,
      'extension_max': extensionMax,
      'points': [
        for (final (i, m) in market.indexed)
          {
            'session': _date(sessions[i]),
            // The benchmark is an amount invested: brought back to the order of a SPY price.
            'close': _round2(m.close / 100),
            'ma20': _round2(m.ma20 / 100),
            'ma50': _round2(m.ma50 / 100),
            'vix': _round2(m.vix),
            'indices_above': m.indicesAbove,
            'extension_atr': _round2(m.extension),
            'unfavorable': m.unfavorable,
            'unknown': false,
            'size_max': m.sizeMax,
            'entries': used[i]?.length ?? 0,
            'size_used_min': used[i]?.reduce(min),
            'size_used_max': used[i]?.reduce(max),
          },
      ],
    };
  }

  Map<String, Object?> funnelJson() {
    final k = 1 + (spec.seed % 3) * 0.04;
    final steps = [
      ('universe', 'Univers', 5120.0),
      ('scan', '≥ 1 scan', 128.0 * k),
      ('trend', 'Tendance', 104.0 * k),
      ('momentum', 'Momentum', 52.0 * k),
      ('base', 'Base', 11.0 * k),
      ('actionable', 'ACTIONNABLE', 5.0 * k),
      ('signals', 'Signaux en minute', 0.9 * k),
      ('trades', 'Trades', trades.length / sessions.length),
    ];
    return {
      'sessions': sessions.length,
      'steps': [
        for (final s in steps) {'key': s.$1, 'label': s.$2, 'avg_per_session': _round(s.$3, 2)},
      ],
      'most_eliminating': ['CON-001', 'EXT50 < 5'],
    };
  }

  T _pick<T>(List<T> xs) => xs[rnd.nextInt(xs.length)];
  double _expo(double mean) => -mean * log(1 - rnd.nextDouble());
  double _gauss(Random r) => sqrt(-2 * log(1 - r.nextDouble())) * cos(2 * pi * r.nextDouble());
}

/// Daily bars around a trade: a base before the entry, the trade path, then a drift.
Map<String, Object?> _barsForTrade(_Trade t, List<DateTime> sessions, Random rnd) {
  final from = max(0, t.entryIndex - 60);
  final to = min(sessions.length - 1, t.exitIndex + 15);
  final bars = <Map<String, Object?>>[];
  var close = t.entry * 0.86;
  for (var i = from; i <= to; i++) {
    final double target;
    if (i < t.entryIndex) {
      target = t.entry * (0.86 + 0.12 * (i - from) / max(1, t.entryIndex - from));
    } else if (i <= t.exitIndex) {
      final f = (i - t.entryIndex) / max(1, t.exitIndex - t.entryIndex);
      target = t.entry + (t.exitPrice - t.entry) * f;
    } else {
      target = close * (1 + (rnd.nextDouble() - 0.5) * 0.02);
    }
    final open = close;
    close = target * (1 + (rnd.nextDouble() - 0.5) * 0.012);
    var high = max(open, close) * (1 + rnd.nextDouble() * 0.012);
    var low = min(open, close) * (1 - rnd.nextDouble() * 0.012);
    if (i == t.entryIndex) high = max(high, t.entry * 1.004);
    if (i == t.entryIndex) low = max(min(low, t.entry * 0.995), t.stop * 1.002);
    bars.add({
      'time': _date(sessions[i]),
      'open': _round2(open),
      'high': _round2(high),
      'low': _round2(low),
      'close': _round2(close),
      'volume': 800000 + rnd.nextInt(2400000),
    });
  }
  return {'instrument_id': t.instrumentId, 'symbol': t.symbol, 'tf': '1d', 'bars': bars};
}

/// US Eastern time (rules in force since 2007) to UTC.
// --- Données (`/data`) -------------------------------------------------------------

/// Instruments of the data screen: (symbol, name, exchange, SIC, price at 2023-01-03).
const _dataInstruments = [
  ('NVDA', 'NVIDIA Corp', 'XNAS', '3674 · semi-conducteurs', 146.0),
  ('VRT', 'Vertiv Holdings', 'XNYS', '3679 · composants électroniques', 13.5),
  ('ANF', 'Abercrombie & Fitch', 'XNYS', '5651 · habillement', 23.0),
  ('APP', 'AppLovin Corp', 'XNAS', '7372 · logiciels', 10.8),
  ('CRWD', 'CrowdStrike Holdings', 'XNAS', '7372 · logiciels', 108.0),
  ('MELI', 'MercadoLibre', 'XNAS', '5961 · vente à distance', 870.0),
  ('POWL', 'Powell Industries', 'XNAS', '3613 · équipements électriques', 36.0),
];

/// NVDA split of the fixtures (10:1, effective at the open of 2024-06-10).
final _nvdaSplit = DateTime.utc(2024, 6, 10);

/// [d], or the Monday after when it falls on a weekend.
DateTime _weekday(DateTime d) => d.weekday <= 5 ? d : d.add(Duration(days: 8 - d.weekday));

List<DateTime> _weekdays(DateTime from, DateTime to) => [
  for (var d = from; !d.isAfter(to); d = d.add(const Duration(days: 1)))
    if (d.weekday <= 5 && !(d.month == 12 && d.day == 25) && !(d.month == 1 && d.day == 1)) d,
];

void _writeData() {
  final rnd = Random(4242);
  final sessions = _weekdays(DateTime.utc(2023, 1, 3), DateTime.utc(2024, 9, 30));
  final items = <Map<String, Object?>>[];
  for (final (symbol, name, exchange, sic, start) in _dataInstruments) {
    final id = 'tkr:$symbol:2018-01-31';
    final nvda = symbol == 'NVDA';
    // Raw daily bars: as traded, before the split adjustment and the corrections.
    final bars = <Map<String, Object?>>[];
    var close = start;
    final drift = 0.0012 + rnd.nextDouble() * 0.0015;
    for (final d in sessions) {
      if (nvda && d == _nvdaSplit) close /= 10;
      final open = close * (1 + (rnd.nextDouble() - 0.5) * 0.02);
      close = open * (1 + drift + (rnd.nextDouble() - 0.5) * 0.05);
      final high = max(open, close) * (1 + rnd.nextDouble() * 0.02);
      final low = min(open, close) * (1 - rnd.nextDouble() * 0.02);
      var volume = (2e6 + rnd.nextDouble() * 6e6).round();
      if (nvda && d.isBefore(_nvdaSplit)) volume ~/= 10;
      bars.add({
        'time': _date(d),
        'open': _round2(open),
        'high': _round2(high),
        'low': _round2(low),
        'close': _round2(close),
        'volume': volume,
      });
    }
    final corrections = <Map<String, Object?>>[];
    if (nvda) {
      // A bad tick of the split day: the vendor high still at the old scale.
      final bar = bars.firstWhere((b) => b['time'] == _date(_nvdaSplit));
      corrections.add({
        'date': _date(_nvdaSplit),
        'field': 'high',
        'raw': 195.95,
        'corrected': bar['high'],
        'reason': 'bad tick minute (D63)',
      });
      bar['high'] = 195.95;
    }
    _write('instruments/${_safeId(id)}.bars_1d.json', {
      'instrument_id': id,
      'symbol': symbol,
      'tf': '1d',
      'prices': 'raw',
      'bars': bars,
    });
    // Earnings each quarter, the next one after the data.
    final earnings = [
      for (final m in [2, 5, 8, 11])
        for (final y in [2023, 2024])
          {'date': _date(_weekday(DateTime.utc(y, m, 20 + rnd.nextInt(6)))), 'form': '8-K'},
    ]..sort((a, b) => a['date']!.compareTo(b['date']!));
    // Funnel presence of the NOAM strategy, by spans of sessions.
    final presence = <Map<String, Object?>>[];
    var i = 0;
    while (i < sessions.length) {
      final len = 5 + rnd.nextInt(30);
      final level = const [
        'universe',
        'universe',
        'universe',
        'watchlist',
        'actionable',
      ][rnd.nextInt(5)];
      final end = min(sessions.length - 1, i + len - 1);
      presence.add({'from': _date(sessions[i]), 'to': _date(sessions[end]), 'level': level});
      i = end + 1;
    }
    final last = bars.last;
    final detail = {
      'id': id,
      'symbol': symbol,
      'name': name,
      'exchange': exchange,
      'type': 'CS',
      'listed_since': '2017-01-03',
      'listed_before_data': true,
      'delisted_at': null,
      'sic': sic,
      'dvol20': _round((last['close']! as double) * 4.5e6, 0),
      'splits': [
        if (nvda) {'date': '2021-07-20', 'ratio': '4:1'},
        if (nvda) {'date': _date(_nvdaSplit), 'ratio': '10:1'},
      ],
      'earnings': earnings,
      'corrections': corrections,
      'coverage': {
        '1d': {'from': _date(sessions.first), 'to': _date(sessions.last)},
        if (nvda) '5m': {'from': '2024-09-23', 'to': '2024-09-27'},
        if (nvda) '1m': {'from': '2024-09-27', 'to': '2024-09-27'},
      },
      'funnel': presence,
    };
    _write('instruments/${_safeId(id)}.json', detail);
    items.add({'id': id, 'symbol': symbol, 'name': name, 'exchange': exchange});
    if (nvda) {
      for (final (tf, step, days) in [
        ('5m', 5, _weekdays(DateTime.utc(2024, 9, 23), DateTime.utc(2024, 9, 27))),
        ('1m', 1, [DateTime.utc(2024, 9, 27)]),
      ]) {
        final intraday = <Map<String, Object?>>[];
        var px = (bars.last['close']! as double) * 0.97;
        for (final d in days) {
          for (var m = 0; m < 390; m += step) {
            final open = px;
            px = open * (1 + (rnd.nextDouble() - 0.49) * 0.004 * sqrt(step));
            intraday.add({
              'time': _iso(_etToUtc(d, 9, 30 + m)),
              'open': _round2(open),
              'high': _round2(max(open, px) * (1 + rnd.nextDouble() * 0.001)),
              'low': _round2(min(open, px) * (1 - rnd.nextDouble() * 0.001)),
              'close': _round2(px),
              'volume': ((m < 30 || m > 360 ? 3 : 1) * (20000 + rnd.nextInt(60000)) * step),
            });
          }
        }
        _write('instruments/${_safeId(id)}.bars_$tf.json', {
          'instrument_id': id,
          'symbol': symbol,
          'tf': tf,
          'prices': 'raw',
          'bars': intraday,
        });
      }
    }
  }
  _write('instruments.json', {'items': items});
  // Own seed: adding an instrument must not change the quality table.
  final quality = Random(4243);
  _write('data/status.json', {
    'data_root': 'Disque N:',
    'updated_at': '2026-12-12T06:40:00Z',
    'coverage': {'sessions': 2500, 'from': '2017-01-03', 'to': '2026-12-11'},
    'minute': {'size_gb': 52, 'bars': 3530000000},
    'instruments': {'count': 25086, 'delisted_included': true},
    'earnings': {
      'count': 174580,
      'forms': ['8-K', '10-Q', '6-K'],
    },
    'macro': {
      'count': 359,
      'types': ['FOMC', 'CPI', 'PCE', 'Jackson Hole'],
    },
    'integrity': {'ok': true, 'checked_at': '2026-12-12T06:52:00Z', 'problems': <Object?>[]},
    'quality': [
      for (var y = 2017; y <= 2026; y++)
        {
          'year': y,
          'sessions': y == 2026 ? 238 : 250 + quality.nextInt(3),
          'universe_per_session': 4500 + (y - 2017) * 90 + quality.nextInt(200),
          'minute_bars': 300000000 + (y - 2017) * 9000000 + quality.nextInt(20000000),
          'bad_ticks_fixed': 40 + quality.nextInt(160),
          'earnings_known': _round(0.93 + quality.nextDouble() * 0.04, 3),
          'jumps_excluded': quality.nextInt(5),
        },
    ],
  });
}

DateTime _etToUtc(DateTime day, int hour, int minute) {
  DateTime nthSunday(int month, int nth) {
    final first = DateTime.utc(day.year, month, 1);
    return first.add(Duration(days: (7 - first.weekday % 7) % 7 + 7 * (nth - 1)));
  }

  final dst = !day.isBefore(nthSunday(3, 2)) && day.isBefore(nthSunday(11, 1));
  return DateTime.utc(day.year, day.month, day.day, hour + (dst ? 4 : 5), minute);
}

String _safeId(String id) => id.replaceAll(RegExp('[^A-Za-z0-9_.-]'), '_');
String _date(DateTime d) => d.toIso8601String().substring(0, 10);
String _iso(DateTime d) => '${d.toIso8601String().substring(0, 19)}Z';
double _round(num v, int digits) => double.parse(v.toStringAsFixed(digits));
double _round2(num v) => _round(v, 2);
double _mean(Iterable<double> xs) => xs.isEmpty ? 0 : xs.reduce((a, b) => a + b) / xs.length;

// --- strategies -------------------------------------------------------------------------

/// `GET /strategies` and `GET /strategies/{id}` from the real files of `strategies/`
/// (not data: the YAML of the repository). Folders starting with `_` (template,
/// drafts) are not loaded by the application (D32). The JSON Schema
/// (`strategy_schema.json`) is not generated here: see assets/fixtures/README.md.
void _writeStrategies() {
  final items = <Map<String, Object?>>[];
  final dirs = Directory('../strategies').listSync().whereType<Directory>().toList()
    ..sort((a, b) => a.path.compareTo(b.path));
  for (final dir in dirs) {
    final name = dir.uri.pathSegments.where((s) => s.isNotEmpty).last;
    final file = File('${dir.path}/strategy.yaml');
    if (name.startsWith('_') || !file.existsSync()) continue;
    final text = file.readAsStringSync().replaceAll('\r\n', '\n');
    final document = _normalizeStrategy(_plain(loadYaml(text)) as Map<String, Object?>);
    final meta = document['meta']! as Map<String, Object?>;
    final summary = {
      'id': meta['id'],
      'name': meta['name'],
      'version': meta['version'],
      'status': meta['status'],
      'direction': meta['direction'],
      'scope': meta['scope'],
      'path': 'strategies/$name/strategy.yaml',
      'family': meta['family'],
    };
    items.add(summary);
    _write('strategies/$name.json', {...summary, 'yaml': text, 'document': document});
  }
  _write('strategies.json', {'items': items});
}

/// YAML nodes as plain JSON values (dates stay strings: the files write them unquoted
/// and package:yaml reads them as strings).
Object? _plain(Object? node) => switch (node) {
  YamlMap m => {for (final e in m.entries) e.key.toString(): _plain(e.value)},
  YamlList l => [for (final v in l) _plain(v)],
  _ => node,
};

/// The shorthand of the loader (a plain string for a criterion, a filter or a bonus)
/// written as the object of the JSON Schema, as the API returns the document.
Map<String, Object?> _normalizeStrategy(Map<String, Object?> doc) {
  List<Object?> objects(Object? list) => [
    for (final v in (list as List<Object?>?) ?? const []) v is String ? {'when': v} : v,
  ];
  final funnel = doc['funnel'] as Map<String, Object?>?;
  for (final stage in (funnel?['stages'] as List<Object?>?) ?? const []) {
    final s = stage! as Map<String, Object?>;
    if (s['kind'] != 'filter') continue;
    s['all'] = objects(s['all']);
    if (s.containsKey('bonus')) s['bonus'] = objects(s['bonus']);
  }
  final entry = doc['entry'] as Map<String, Object?>?;
  if (entry != null && entry.containsKey('filters')) entry['filters'] = objects(entry['filters']);
  return doc;
}

// --- market and funnel of a session -----------------------------------------------------

/// `GET /market/sessions` and `GET /market/sessions/{date}`: regime, funnel cascade
/// and ACTIONNABLE list of five sessions; `GET /strategies/{id}/sensitivity`. All
/// illustrative: counts and values drawn from seeded random numbers.
void _writeMarket() {
  final strategy = {
    'id': _strategy['id'],
    'name': _strategy['name'],
    'version': _strategy['version'],
  };
  final dates = [for (var d = 7; d <= 11; d++) DateTime.utc(2026, 12, d)];
  _write('market/sessions.json', {
    'strategy': strategy,
    'items': [for (final d in dates) _date(d)],
  });
  for (var i = 0; i < dates.length; i++) {
    _write(
      'market/sessions/${_date(dates[i])}.json',
      _session(dates[i], strategy, Random(9000 + i)),
    );
  }
  _write('strategies/${_strategy['id']}.sensitivity.json', {
    'strategy_id': _strategy['id'],
    'from': '2018-01-01',
    'to': '2024-12-31',
    'actionable_median': 5,
    'items': [
      {
        'id': 'CON-001',
        'label': 'Base',
        'threshold': '≤ 15 %, 5 à 20 séances',
        'sole_failure': 0.31,
        'actionable_median_relaxed': 20,
        'note': null,
      },
      {
        'id': 'TEC-007',
        'label': 'Participation',
        'threshold': '≥ 1,2',
        'sole_failure': 0.18,
        'actionable_median_relaxed': 9,
        'note': null,
      },
      {
        'id': 'MOM-004',
        'label': 'Extension EXT50',
        'threshold': '< 5',
        'sole_failure': 0.22,
        'actionable_median_relaxed': 11,
        'note': 'Règle de Noam : conservée',
      },
      {
        'id': 'TEC-005',
        'label': 'Divergence RSI',
        'threshold': '3 pts, 10 séances',
        'sole_failure': 0.07,
        'actionable_median_relaxed': 6,
        'note': 'Effet faible',
      },
      {
        'id': 'MAR-002',
        'label': 'Liquidité',
        'threshold': '≥ 20 M\$',
        'sole_failure': 0.12,
        'actionable_median_relaxed': 8,
        'note': 'Protège du slippage : conservée',
      },
    ],
  });
}

// Illustrative tickers for the eliminated samples, none in [_symbols].
const _eliminatedSymbols = [
  'AAPL', 'MSFT', 'AMZN', 'META', 'GOOGL', 'NFLX', 'AMD', 'AVGO', 'ADBE', 'CRM', //
  'SHOP', 'SNOW', 'NET', 'DDOG', 'ZS', 'MDB', 'TTD', 'UBER', 'ABNB', 'COIN',
  'RBLX', 'SOFI', 'AFRM', 'U', 'PINS', 'ROKU', 'ETSY', 'LULU', 'CMG', 'DKNG',
  'MRNA', 'ISRG', 'DXCM', 'PANW', 'FTNT', 'ANET', 'MPWR', 'ENTG', 'ON', 'WING',
];

const _scanLabels = ['MOM 1-3-6', '1M', '3M', '6M', 'RS New High', '52W High', 'Power', 'Gap'];
const _criteria = [
  ('tendance', 'TEC-002', 'Prix > MM', 'C > AVGC20 AND C > AVGC50 AND C > AVGC200'),
  ('tendance', 'TEC-003', 'Alignement', 'AVGC20 > AVGC50 AND AVGC50 > AVGC200'),
  ('momentum', 'MOM-002', 'Rating de momentum', 'MOM_RATING > 85'),
  ('momentum', 'MOM-003', 'ADR', 'ADR20 > 4'),
  ('momentum', 'MOM-004', 'Extension', 'EXT50 < 5'),
  ('momentum', 'TEC-004', 'RSI', 'RSI14 >= 50'),
  ('base', 'CON-001', 'Base', 'base_len(5, 20, 15, 20, 15) >= 5'),
  ('base', 'TEC-007', 'Participation', 'base_updown(5, 20, 15, 20, 15) >= 1.2'),
];

Map<String, Object?> _session(DateTime day, Map<String, Object?> strategy, Random rnd) {
  final vix = _round(13 + rnd.nextDouble() * 10, 1);
  final above = 1 + rnd.nextInt(3);
  final extension = _round(1.5 + rnd.nextDouble() * 4, 1);
  final unfavorable = (vix > 20 ? 1 : 0) + (above < 2 ? 1 : 0) + (extension >= 5 ? 1 : 0);
  final universe = 5080 + rnd.nextInt(60);
  final scans = 180 + rnd.nextInt(60);
  final trend = (scans * (0.78 + rnd.nextDouble() * 0.1)).round();
  final momentum = (trend * (0.48 + rnd.nextDouble() * 0.1)).round();
  final base = 9 + rnd.nextInt(8);
  final actionable = 4 + rnd.nextInt(base - 4);
  // Retained stocks come from [_symbols]; eliminated ones from a disjoint pool, so a
  // stock never shows both as eliminated and as ACTIONNABLE at the same session.
  final symbols = [..._symbols]..shuffle(rnd);
  var next = 0;
  String symbol() => symbols[next++];
  final others = [..._eliminatedSymbols]..shuffle(rnd);
  var nextOther = 0;
  String other() => others[nextOther++];

  List<Map<String, Object?>> eliminated(String stage, int n) => [
    for (var k = 0; k < n; k++)
      () {
        final options = _criteria.where((c) => c.$1 == stage).toList();
        final failed = options[rnd.nextInt(options.length)];
        return {
          'symbol': other(),
          'failed': [
            {
              'id': failed.$2,
              'label': failed.$3,
              'when': failed.$4,
              'verdict': rnd.nextInt(9) == 0 ? 'UNKNOWN' : 'FALSE',
            },
          ],
        };
      }(),
  ];

  final rows = <Map<String, Object?>>[];
  for (var r = 0; r < actionable; r++) {
    final s = symbol();
    final ext = _round(1.2 + rnd.nextDouble() * 3.6, 1);
    final adr = _round(4.1 + rnd.nextDouble() * 4, 1);
    final rs = _round(2 + rnd.nextDouble() * 20, 1); // RS25 of the language: in points of %
    final rsi = _round(52 + rnd.nextDouble() * 20, 1);
    final rating = 86 + rnd.nextInt(13);
    final baseSessions = 5 + rnd.nextInt(14);
    final earnings = rnd.nextInt(5) == 0 ? null : day.add(Duration(days: 20 + rnd.nextInt(60)));
    rows.add({
      'rank': r + 1,
      'symbol': s,
      'instrument_id': 'tkr:$s:2018-01-31',
      'scans': <String>{
        for (var k = 0; k < 1 + rnd.nextInt(3); k++) _scanLabels[rnd.nextInt(_scanLabels.length)],
      }.toList(),
      'ext50': ext,
      'adr20': adr,
      'rs25': rs,
      'pivot': _round2(20 + rnd.nextDouble() * 600),
      'base_sessions': baseSessions,
      'base_depth_adr': _round(1.5 + rnd.nextDouble() * 2, 1),
      'earnings': earnings == null
          ? null
          : {'date': _date(earnings), 'form': rnd.nextInt(6) == 0 ? '6-K' : '8-K'},
      'checks': [
        {'id': 'TEC-002', 'label': 'Prix > MM20, MM50, MM200', 'value': 'vrai', 'verdict': 'TRUE'},
        {'id': 'TEC-004', 'label': 'RSI14 ≥ 50', 'value': rsi, 'verdict': 'TRUE'},
        {'id': 'MOM-002', 'label': 'Rating de momentum > 85', 'value': rating, 'verdict': 'TRUE'},
        {'id': 'MOM-001', 'label': 'RS25 > 0', 'value': rs, 'unit': '%', 'verdict': 'TRUE'},
        {'id': 'MOM-003', 'label': 'ADR20 > 4 %', 'value': adr, 'unit': '%', 'verdict': 'TRUE'},
        {'id': 'MOM-004', 'label': 'EXT50 < 5', 'value': ext, 'verdict': 'TRUE'},
        {
          'id': 'CON-001',
          'label': 'Base de 5 séances au moins',
          'value': baseSessions,
          'unit': 'séances',
          'verdict': 'TRUE',
        },
        {'id': 'TEC-005', 'label': 'Pas de divergence RSI', 'value': 'aucune', 'verdict': 'TRUE'},
        {
          'id': 'HR-05',
          'label': 'Pas de résultats dans 3 séances',
          'value': earnings == null ? 'date inconnue' : 'non',
          'verdict': earnings == null ? 'UNKNOWN' : 'TRUE',
        },
      ],
    });
  }
  // The macro event of the next week (illustrative date).
  final cpi = DateTime.utc(2026, 12, 16);
  return {
    'date': _date(day),
    'strategy': strategy,
    'regime': {
      'size_multiplier': const [1.0, 0.5, 0.25, 0.0][unfavorable],
      'unfavorable': unfavorable,
      'conditions': 3,
      'vix': vix,
      'vix_max': 20,
      'indices_above': above,
      'indices': ['SPY', 'QQQ', 'IWM'],
      'extension_atr': extension,
      'extension_max': 5,
      'next_macro': {
        'event': 'CPI',
        'date': _date(cpi),
        'blocked_session': _date(cpi.subtract(const Duration(days: 1))),
        'rule': 'HR-03',
      },
    },
    'steps': [
      {
        'key': 'universe',
        'label': 'Univers',
        'count': universe,
        'note': 'NYSE et Nasdaq, actions et ADR',
        'eliminated': <Object?>[],
      },
      {
        'key': 'scans',
        'label': 'Au moins un scan',
        'count': scans,
        'note': 'dont ${20 + rnd.nextInt(25)} maintenus par hystérésis',
        'eliminated': <Object?>[],
      },
      {
        'key': 'tendance',
        'label': 'Tendance',
        'count': trend,
        'note': 'élimine surtout : TEC-002',
        'eliminated': eliminated('tendance', min(12, scans - trend)),
      },
      {
        'key': 'momentum',
        'label': 'Momentum',
        'count': momentum,
        'note': 'élimine surtout : MOM-004',
        'eliminated': eliminated('momentum', min(12, trend - momentum)),
      },
      {
        'key': 'base',
        'label': 'Base',
        'count': base,
        'note': 'élimine surtout : CON-001',
        'eliminated': eliminated('base', min(12, momentum - base)),
      },
      {
        'key': 'actionable',
        'label': 'ACTIONNABLE',
        'count': actionable,
        'note': 'classés par MOM_RATING, 300 au plus',
        'eliminated': <Object?>[],
      },
    ],
    'scan_contributions': [
      for (final label in _scanLabels) {'label': label, 'count': 15 + rnd.nextInt(110)},
    ],
    'actionable': rows,
  };
}

/// Indented JSON, except long lists of objects: one compact object per line.
void _write(String relative, Object json) {
  final file = File('$_root/$relative')..createSync(recursive: true);
  if (json is Map<String, Object?> &&
      (json.length == 1 && json.values.single is List || _isLong(json))) {
    final parts = [
      for (final e in json.entries)
        if (e.value case final List<Object?> items when items.every((x) => x is Map))
          '  "${e.key}": [\n${[for (final x in items) '    ${jsonEncode(x)}'].join(',\n')}\n  ]'
        else
          '  "${e.key}": ${jsonEncode(e.value)}',
    ];
    file.writeAsStringSync('{\n${parts.join(',\n')}\n}\n');
  } else {
    file.writeAsStringSync('${const JsonEncoder.withIndent('  ').convert(json)}\n');
  }
}

/// Series of the replays and of the regime.
bool _isLong(Map<String, Object?> json) =>
    json.containsKey('intraday') || json.containsKey('points');

// --- Diagnostic of a run (P1-18, D65) --------------------------------------------------

/// Illustrative `verdict.json` in the shape of `noam verdict` (backend `research/verdict.py`,
/// ADR 0029): same criteria, labels and thresholds, on the simulated trades. One criterion is
/// missed on purpose: the overall verdict is « non rempli » with the others met.
Map<String, Object?> _verdict(_RunSpec spec, _Simulation sim, _Simulation defensive) {
  const seed = 20261215;
  const draws = 200;
  const samples = 10000;
  double? expectancy(List<double> rs) => rs.isEmpty ? null : _mean(rs);
  double factor(Iterable<double> pnl) =>
      pnl.where((p) => p > 0).fold(0.0, (s, p) => s + p) /
      pnl.where((p) => p < 0).fold(0.0, (s, p) => s - p);
  List<double> results(_Simulation s) => [for (final t in s.trades) t.r];
  double? rounded(double? v) => v == null ? null : _round(v, 4);

  // Longest span from a peak of the equity to its recovery, in calendar days.
  ({DateTime start, DateTime end, bool recovered, int days})? underwater(_Simulation s) {
    ({DateTime start, DateTime end, bool recovered, int days})? best;
    void keep(DateTime start, DateTime end, {required bool recovered}) {
      final days = end.difference(start).inDays;
      if (days > (best?.days ?? 0)) {
        best = (start: start, end: end, recovered: recovered, days: days);
      }
    }

    var peak = 0;
    for (var i = 1; i < s.sessions.length; i++) {
      if (s.equity[i] < s.equity[peak]) {
        if (i == s.sessions.length - 1) keep(s.sessions[peak], s.sessions[i], recovered: false);
        continue;
      }
      if (i > peak + 1) keep(s.sessions[peak], s.sessions[i], recovered: true);
      peak = i;
    }
    return best;
  }

  Map<String, Object?>? span(({DateTime start, DateTime end, bool recovered, int days})? w) =>
      w == null
      ? null
      : {'start': _date(w.start), 'end': _date(w.end), 'recovered': w.recovered, 'days': w.days};
  double months(int days) => days / (365.25 / 12);

  // Percentile bootstrap of the mean over groups: the trades, or whole entry months.
  Map<String, Object?> interval(List<List<double>> groups, Random rnd) {
    final sums = [for (final g in groups) g.fold(0.0, (s, r) => s + r)];
    final means = <double>[];
    for (var k = 0; k < samples; k++) {
      var total = 0.0, count = 0;
      for (var i = 0; i < groups.length; i++) {
        final j = rnd.nextInt(groups.length);
        total += sums[j];
        count += groups[j].length;
      }
      means.add(total / count);
    }
    means.sort();
    return {
      'low': _round(means[(0.025 * samples).floor()], 4),
      'high': _round(means[(0.975 * samples).floor()], 4),
    };
  }

  final rs = results(sim);
  final e = _mean(rs);
  final byTrade = interval([
    for (final r in rs) [r],
  ], Random(seed + 2));
  final byMonth = <String, List<double>>{};
  for (final t in sim.trades) {
    byMonth.putIfAbsent(_date(sim.sessions[t.entryIndex]).substring(0, 7), () => []).add(t.r);
  }
  final best = [...rs]..sort((a, b) => b.compareTo(a));

  // Costs multiplied: the run replayed, then the same trades with their costs alone.
  Map<String, Object?> stats(List<double> r, Iterable<double> pnl) => {
    'trades': r.length,
    'expectancy_r': rounded(expectancy(r)),
    'profit_factor': _round(factor(pnl), 4),
  };
  Map<String, Object?> row(_Simulation s) => stats(results(s), s.trades.map((t) => t.pnl));
  final stressed = [
    for (final m in [1.0, 2.0, 3.0])
      (
        m,
        _Simulation(spec.withCosts(m))..run(),
        _Simulation(spec.withCosts(m), ladderOn: true)..run(),
      ),
  ];

  // Expectancies of the draws around a mean below the strategy's.
  final rnd = Random(seed + 1);
  final sd = sqrt(_mean(rs.map((r) => (r - e) * (r - e))));
  double beaten(List<double> xs) => _round(xs.where((x) => x < e).length / xs.length, 4);
  List<double> draw(double mean) => [
    for (var k = 0; k < draws; k++) _round(mean + sim._gauss(rnd) * sd / sqrt(rs.length), 4),
  ];
  Map<String, Object?> drawStats(List<double> xs, {required int trades, required int entries}) {
    final sorted = [...xs]..sort();
    double q(double p) => sorted[(p * (draws - 1)).round()];
    return {
      'draws': draws,
      'beaten': beaten(xs),
      'mean_expectancy_r': _round(_mean(xs), 4),
      'quantiles_r': {
        'p5': q(0.05),
        'p25': q(0.25),
        'p50': q(0.5),
        'p75': q(0.75),
        'p90': q(0.9),
        'p95': q(0.95),
      },
      'median_trades': trades,
      'median_entries': entries,
      'expectancies_r': xs,
    };
  }

  final randomOpen = draw(0.31);
  final firstTrigger = draw(0.36);

  // The ten values of D64 for a profile, in order; null when not computed for it.
  List<double?> values(_Simulation s, _Simulation doubled, double? low, double? random) {
    final r = results(s);
    final rest = ([...r]..sort((a, b) => b.compareTo(a))).skip(5).toList();
    return [
      r.length.toDouble(),
      expectancy(r),
      low,
      factor(s.trades.map((t) => t.pnl)),
      expectancy(results(doubled)),
      expectancy(rest),
      -s.drawdown.reduce(min),
      months(underwater(s)?.days ?? 0),
      random,
      null,
    ];
  }

  final other = interval([
    for (final r in results(defensive)) [r],
  ], Random(seed + 2));
  final main = values(sim, stressed[1].$2, byTrade['low'] as double?, beaten(randomOpen));
  final side = values(defensive, stressed[1].$3, other['low'] as double?, null);
  const definitions = [
    ('trades', 'Trades sur l\'entraînement', 'trades', '>=', 100.0),
    ('expectancy', 'Espérance par trade', 'r', '>', 0.15),
    ('interval_low', 'Borne basse de l\'intervalle à 95 % de l\'espérance', 'r', '>', 0.0),
    ('profit_factor', 'Profit factor', 'ratio', '>=', 1.3),
    ('costs_x2', 'Espérance avec les coûts doublés', 'r', '>', 0.0),
    ('without_best', 'Espérance sans les 5 meilleurs trades', 'r', '>', 0.0),
    ('max_drawdown', 'Drawdown maximal', 'fraction', '<=', 0.27),
    ('underwater', 'Durée maximale sous l\'eau', 'months', '<=', 12.0),
    ('random_entry', 'Part des tirages au hasard battus', 'fraction', '>=', 0.9),
    ('test_expectancy', 'Espérance sur la période de test', 'r', '>', 0.0),
  ];
  String status(String operator, double threshold, double? value) => value == null
      ? 'not_evaluated'
      : switch (operator) {
          '>=' => value >= threshold,
          '>' => value > threshold,
          _ => value <= threshold,
        }
      ? 'met'
      : 'not_met';
  final criteria = [
    for (final (i, (key, label, unit, operator, threshold)) in definitions.indexed)
      {
        'id': i + 1,
        'key': key,
        'label': label,
        'unit': unit,
        'operator': operator,
        'threshold': threshold,
        'value': rounded(main[i]),
        'status': status(operator, threshold, main[i]),
        'companion_value': rounded(side[i]),
      },
  ];
  final states = {for (final c in criteria) c['status']};
  final levels = <String, int>{};
  for (final p in defensive.equityJson()) {
    levels.update(p['level']! as String, (n) => n + 1, ifAbsent: () => 1);
  }
  final detail = sim.detail();
  return {
    'schema_version': 1,
    'run_id': spec.id,
    'outcome': states.contains('not_met')
        ? 'not_met'
        : (states.contains('not_evaluated') ? 'not_evaluated' : 'met'),
    'strategy': {
      for (final k in ['id', 'name', 'version', 'hash']) k: _strategy[k],
    },
    'period': {'start': _date(spec.start), 'end': _date(spec.end)},
    'capital': _capital,
    'profile': 'constant_risk',
    'seed': seed,
    'git_commit': 'a3f9c1e',
    'data_version': '2026-12-01',
    'criteria': criteria,
    'metrics': detail['metrics'],
    'by_year': detail['by_year'],
    'by_regime': detail['by_regime'],
    'interval': {
      'level': 0.95,
      'samples': samples,
      'by_trade': byTrade,
      'by_month': interval(byMonth.values.toList(), Random(seed + 3)),
    },
    'without_best': {
      'removed': 5,
      'removed_r': [for (final r in best.take(5)) _round(r, 4)],
      'expectancy_r': rounded(main[5]),
    },
    'underwater': span(underwater(sim)),
    'stress': [
      for (final (m, reference, ladder) in stressed)
        {
          'multiplier': m,
          ...row(reference),
          'same_trades': stats([
            for (final t in sim.trades) t.r - 0.03 * (m - 1),
          ], sim.trades.map((t) => t.pnl - 0.03 * (m - 1) * t.shares * (t.entry - t.stop))),
          'companion': row(ladder),
        },
    ],
    'random_entry': {
      'k_atr': 1.1,
      'valid_sessions': 5,
      'windows': 4180,
      'possible_entries': 6920,
      'random_open': drawStats(randomOpen, trades: 312, entries: 1384),
      'first_trigger': drawStats(firstTrigger, trades: 148, entries: 402),
    },
    'companion': {
      'profile': 'defensive',
      'metrics': defensive.detail()['metrics'],
      'interval': other,
      'underwater': span(underwater(defensive)),
      'shadow_trades': defensive.shadowTrades.length,
      'sessions_by_level': levels,
    },
  };
}

/// Diagnostic of a training run, ILLUSTRATIVE. The losses and the excursions come from
/// the run's own trades; the conditions, the phantom trades and the neighbourhood are
/// invented figures kept consistent with the run's trade count and expectancy.
Map<String, Object?> _diagnostic(_RunSpec spec, _Simulation sim) {
  final rnd = Random(spec.seed + 65);
  final trades = sim.trades;
  final n = trades.length;
  final expectancy = _mean(trades.map((t) => t.r));

  // 1. Losses by way out, from the trades.
  const kinds = [
    ('failed_breakout', 'Cassure ratée, stop initial touché'),
    ('partial_stops', 'Stops 1 à 3 touchés après un départ'),
    ('slow_bleed', 'Érosion lente, stop touché après J3'),
    ('gap_below_stop', 'Ouverture sous le stop (gap)'),
  ];
  String kindOf(_Trade t) {
    if (t.r < -1.03) return 'gap_below_stop';
    if (t.exitReason == 'stop au plus bas du réexamen') return 'partial_stops';
    if (t.exitIndex - t.entryIndex >= 3) return 'slow_bleed';
    return 'failed_breakout';
  }

  // A « nul » result (within ±0.1 R) is not a loss (D76).
  final losers = trades.where((t) => t.r < -_neutralBand).toList();
  final byKind = [
    for (final (key, label) in kinds)
      if (losers.where((t) => kindOf(t) == key).toList() case final group when group.isNotEmpty)
        {
          'key': key,
          'label': label,
          'trades': group.length,
          'share': _round(group.length / losers.length, 4),
          'avg_r': _round(_mean(group.map((t) => t.r)), 4),
        },
  ]..sort((a, b) => (b['trades']! as int).compareTo(a['trades']! as int));

  // MAE (worst point) and MFE (best point) of every trade, in R.
  final points = [
    for (final t in trades)
      () {
        final u = rnd.nextDouble(), v = rnd.nextDouble(), w = rnd.nextDouble();
        final win = t.r > 0;
        final mae = win ? -0.9 * u : t.r - 0.08 * u;
        final mfe = win ? t.r * (1 + 0.4 * v) : (w < 0.8 ? 0.9 * v : 1 + 1.4 * v);
        return {
          'trade_id': t.id,
          'mae_r': _round(mae, 2),
          'mfe_r': _round(mfe, 2),
          'result_r': t.r,
        };
      }(),
  ];

  // 2. Simple conditions at the entry (D65 guards: 30 trades, 4 years of 5, explanation).
  Map<String, Object?> condition({
    required String id,
    required String label,
    required String? explanation,
    required int count,
    required double withR,
    required int sameSign,
    required int years,
    required double p,
    String? proposal,
  }) {
    final refused = [
      if (count < 30) 'min_trades',
      if (sameSign < 4) 'same_sign_years',
      if (explanation == null) 'explanation',
    ];
    return {
      'id': id,
      'label': label,
      'explanation': explanation,
      'trades': count,
      'expectancy_with_r': withR,
      'expectancy_without_r': _round((n * expectancy - count * withR) / (n - count), 2),
      'years_same_sign': sameSign,
      'years': years,
      'p_value': p,
      'refused': refused,
      'proposal_id': refused.isEmpty ? proposal : null,
    };
  }

  // 3. Phantom trades: same entry and management on the signals set aside by one rule.
  final kept = _round(expectancy, 2);
  Map<String, Object?> phantom({
    required String id,
    required String label,
    required String kind,
    required int count,
    required double r,
    required int sameSign,
    required String reading,
    String? proposal,
  }) {
    final refused = [
      if (kind == 'hard_rule') 'hard_rule',
      if (count < 30) 'min_trades',
      if (sameSign < 4) 'same_sign_years',
    ];
    return {
      'id': id,
      'label': label,
      'kind': kind,
      'phantoms': count,
      'expectancy_r': r,
      'delta_r': _round(r - kept, 2),
      'years_same_sign': sameSign,
      'years': 5,
      'reading': reading,
      'refused': refused,
      'proposal_id': refused.isEmpty ? proposal : null,
    };
  }

  // 4. Neighbourhood of the declared tunable parameters, around the current setting.
  const grid = [
    [(0.02, 0.80), (0.0, 1.0), (-0.09, 1.17)],
    [(0.01, 1.10), (-0.01, 1.39), (-0.10, 1.61)],
    [(-0.01, 1.41), (-0.02, 1.76), (-0.13, 2.01)],
  ];

  return {
    'run_id': spec.id,
    'strategy': _strategy,
    'period': {'from': _date(spec.start), 'to': _date(spec.end)},
    'trades': n,
    'expectancy_r': _round(expectancy, 4),
    'losses': {
      'trades': losers.length,
      'expectancy_r': _round(_mean(losers.map((t) => t.r)), 4),
      'kinds': byKind,
    },
    'excursions': {'threshold_r': 1.0, 'points': points},
    'conditions': {
      'catalog_version': 1,
      'tested': 24,
      'permutations': 1000,
      'alpha': 0.05,
      'expected_by_chance': 1.2,
      'items': [
        condition(
          id: 'entry_after_11h',
          label: 'Entrée après 11 h 00 NY',
          explanation:
              'Une cassure tardive se fait sur un volume plus faible : moins d\'acheteurs pour '
              'la porter.',
          count: 64,
          withR: -0.08,
          sameSign: 5,
          years: 5,
          p: 0.004,
          proposal: 'late_entry',
        ),
        condition(
          id: 'stop_distance_045',
          label: 'Distance au stop > 0,45 ATR',
          explanation: 'Un stop lointain signale une entrée déjà étirée au-dessus du pivot.',
          count: 52,
          withR: 0.05,
          sameSign: 4,
          years: 5,
          p: 0.02,
          proposal: 'stop_distance',
        ),
        condition(
          id: 'rvol_below_60',
          label: 'RVOL < 60 % à l\'entrée',
          explanation: 'Une cassure sans volume relatif attire peu de suiveurs.',
          count: 41,
          withR: 0.12,
          sameSign: 3,
          years: 5,
          p: 0.08,
        ),
        condition(
          id: 'sa_025',
          label: 'SA = 0,25 (taille réduite)',
          explanation: null,
          count: 33,
          withR: -0.15,
          sameSign: 4,
          years: 5,
          p: 0.03,
        ),
        condition(
          id: 'sector_biotech',
          label: 'Secteur biotech',
          explanation: 'Des titres soumis aux annonces cliniques, qui cassent les supports.',
          count: 9,
          withR: -0.52,
          sameSign: 2,
          years: 3,
          p: 0.11,
        ),
      ],
    },
    'phantoms': {
      'kept': {'trades': n, 'expectancy_r': kept},
      'items': [
        phantom(
          id: 'CON-001',
          label: 'Base CON-001 (≤ 15 %, 5 à 20 séances)',
          kind: 'criterion',
          count: 138,
          r: _round(kept - 0.04, 2),
          sameSign: 4,
          reading: 'too_strict',
          proposal: 'base_4adr',
        ),
        phantom(
          id: 'ENT-002',
          label: 'RVOL ENT-002',
          kind: 'criterion',
          count: 46,
          r: _round(kept - 0.09, 2),
          sameSign: 3,
          reading: 'unclear',
        ),
        phantom(
          id: 'MOM-004',
          label: 'Extension EXT50 < 5',
          kind: 'criterion',
          count: 57,
          r: -0.12,
          sameSign: 5,
          reading: 'useful',
        ),
        phantom(
          id: 'ENT-004',
          label: 'Cours > VWAP ENT-004',
          kind: 'criterion',
          count: 31,
          r: 0.05,
          sameSign: 4,
          reading: 'useful',
        ),
        phantom(
          id: 'HR-01',
          label: 'HR-01 : pas de slot risqué libre',
          kind: 'hard_rule',
          count: 23,
          r: kept,
          sameSign: 3,
          reading: 'hard_rule_cost',
        ),
        phantom(
          id: 'HR-04',
          label: 'HR-04 : earnings dans les 3 jours',
          kind: 'hard_rule',
          count: 19,
          r: -0.33,
          sameSign: 4,
          reading: 'hard_rule_protects',
        ),
      ],
    },
    'neighbourhood': [
      {
        'axes': [
          {
            'path': 'funnel.stages[3].all[0].when',
            'label': 'Amplitude de base',
            'values': ['15 % fixes', '4 × ADR20', '5 × ADR20'],
            'current': 0,
          },
          {
            'path': 'funnel.stages[2].all[3].when',
            'label': 'EXT50',
            'values': ['< 4', '< 5', '< 6'],
            'current': 1,
          },
        ],
        'cells': [
          for (var i = 0; i < 3; i++)
            for (var j = 0; j < 3; j++)
              {
                'index': [i, j],
                'expectancy_r': _round(kept + grid[i][j].$1, 2),
                'trades': (n * grid[i][j].$2).round(),
                'proposal_id': i == 1 && j == 1 ? 'base_4adr' : null,
              },
        ],
      },
    ],
    'proposals': [
      {
        'id': 'base_4adr',
        'label': 'Base jusqu\'à 4 × ADR20',
        'sources': ['phantoms', 'neighbourhood'],
        'change': {
          'path': 'funnel.stages[3].all[0].when',
          'from': 'base_len(5, 20, 15, 20, 15) >= 5',
          'to': 'base_len(5, 20, 4 * ADR20, 20, 15) >= 5',
        },
      },
      {
        'id': 'late_entry',
        'label': 'Aucune entrée après 11 h 00 NY',
        'sources': ['conditions'],
        'change': {
          'path': 'entry.filters',
          'from': null,
          'to': '{ id: DIAG-01, when: "MINUTES_SINCE_OPEN <= 90" }',
        },
      },
      {
        'id': 'stop_distance',
        'label': 'Distance au stop ≤ 0,45 ATR',
        'sources': ['conditions'],
        'change': {
          'path': 'entry.filters[2].when',
          'from': 'PRICE - STOP > 0 AND (PRICE - STOP) / ATR_D1 <= 0.60',
          'to': 'PRICE - STOP > 0 AND (PRICE - STOP) / ATR_D1 <= 0.45',
        },
      },
    ],
    'trials': {'family': _strategy['family'], 'used': _runs.first.familyTrialCount, 'max': 20},
  };
}
