import 'dart:convert';
import 'dart:math' as math;

import '../../time/new_york.dart';
import '../models.dart';
import '../noam_api.dart';
import 'lab_models.dart';
import 'replay_api.dart';
import 'replay_models.dart';

/// [ReplayApi] played by the application on fabricated candles, until the engine serves the
/// replay (ADR 0106). It behaves as the server should: it holds the whole series, gives back only
/// what it has revealed, times every reveal and mark with [now], and answers in the JSON of the
/// contract, read by the same models as the real API. Nothing here is market data.
class FabricatedReplayApi implements ReplayApi {
  FabricatedReplayApi({DateTime Function()? now, this.latency = Duration.zero, int count = 6})
    : _now = now ?? DateTime.now,
      _replays = [for (var i = 0; i < count; i++) _Replay.fabricate(i)];

  final DateTime Function() _now;
  final Duration latency;
  final List<_Replay> _replays;

  /// Sessions shown before the window, and those of the window.
  static const contextSessions = 60, windowSessions = 40;

  Future<T> _answer<T>(T Function() call) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    return call();
  }

  _Replay _find(String id) => _replays.firstWhere(
    (r) => r.id == id,
    orElse: () => throw NotFoundException('Rejeu inconnu : $id.'),
  );

  /// Through JSON, as over the network.
  static Json _wire(Json j) => jsonDecode(jsonEncode(j)) as Json;

  ReplayState _state(_Replay r) => ReplayState.fromJson(_wire(r.toJson()));

  @override
  Future<List<ReplaySummary>> listReplays() =>
      _answer(() => [for (final r in _replays) ReplaySummary.fromJson(_wire(r.summaryJson()))]);

  @override
  Future<ReplayState> getReplay(String id) => _answer(() => _state(_find(id)));

  @override
  Future<ReplayState> next(String id) => _answer(() {
    final r = _find(id)..next(_now().toUtc());
    return _state(r);
  });

  @override
  Future<ReplayState> addMark(String id, NewReplayMark mark) => _answer(() {
    final r = _find(id)..mark(_wire(mark.toJson()), _now().toUtc());
    return _state(r);
  });

  @override
  Future<ReplayState> deleteMark(String id, String markId) => _answer(() {
    final r = _find(id)..unmark(markId);
    return _state(r);
  });

  @override
  Future<ReplayState> decide(String id, IntradayDecision decision) => _answer(() {
    final r = _find(id)..decide(_wire(decision.toJson()), _now().toUtc());
    return _state(r);
  });
}

Never _refuse(String message, {int status = 422}) =>
    throw RefusedException(message, statusCode: status);

String _date(DateTime d) => d.toIso8601String().substring(0, 10);
double _cents(double v) => (v * 100).roundToDouble() / 100;

/// One daily candle of the whole series, with its trailing averages.
typedef _Daily = ({Bar bar, double? ma10, double? ma20, double? ma50});

class _Open {
  _Open(this.index, this.setupId);

  /// Index in the series of the session replayed in 5 minutes.
  final int index;
  final String setupId;
  final bars = <Bar>[];
  final revealedAt = <DateTime>[];
  Json? decision;
}

/// The server side of one replay.
class _Replay {
  _Replay(this.id, this.instrumentId, this.symbol, this.year, this.series, this.seed);

  factory _Replay.fabricate(int i) {
    final seed = 20261221 + 97 * i;
    final year = 2018 + i % 3;
    final symbol = 'ZQ${String.fromCharCode(65 + i)}${String.fromCharCode(75 + (i * 7) % 15)}';
    return _Replay(
      'rj-$year-${(i + 1).toString().padLeft(2, '0')}',
      'fab-$symbol',
      symbol,
      year,
      _fabricateSeries(seed, year),
      seed,
    );
  }

  final String id;
  final String instrumentId;
  final String symbol;
  final int year;
  final int seed;

  /// Warm-up for the averages, then context, window and a few sessions after.
  final List<_Daily> series;

  static const _warmUp = 50, _after = 3;
  static const _context = FabricatedReplayApi.contextSessions;
  static const _sessions = FabricatedReplayApi.windowSessions;

  int revealed = 0;
  final _revealedAt = <DateTime>[];
  final _marks = <Json>[];
  var _markCount = 0;
  _Open? _open;

  /// Setups whose session in 5 minutes has been opened.
  final _replayed = <String>{};
  final _decisions = <Json>[]; // every decision taken, kept as the server would

  int get _firstShown => _warmUp;
  int get _current => _warmUp + _context + revealed - 1;
  DateTime get _currentSession => series[_current].bar.time;
  bool get _done => revealed >= _sessions && _open == null && _pendingSetup == null;

  Json? get _pendingSetup {
    if (_open != null) return null;
    final today = _date(_currentSession);
    return _marks.where((m) => m['kind'] == 'setup_ready' && m['session'] == today).lastOrNull;
  }

  Json summaryJson() => {
    'id': id,
    'instrument_id': instrumentId,
    'ticker': symbol,
    'year': year,
    'sessions': _sessions,
    'revealed': math.min(revealed, _sessions),
    'status': _done ? 'done' : (revealed == 0 && _marks.isEmpty ? 'new' : 'started'),
  };

  Json toJson() {
    final shown = _warmUp + _context + revealed;
    final nextIndex = shown < series.length ? shown : null;
    return {
      ...summaryJson()
        ..remove('status')
        ..remove('revealed')
        ..remove('year'),
      'revealed': revealed,
      'done': _done,
      'next_session': nextIndex == null ? null : _date(series[nextIndex].bar.time),
      'daily': [
        for (var i = _firstShown; i < shown; i++)
          {
            'time': _date(series[i].bar.time),
            'open': series[i].bar.open,
            'high': series[i].bar.high,
            'low': series[i].bar.low,
            'close': series[i].bar.close,
            'volume': series[i].bar.volume,
            'ma10': series[i].ma10,
            'ma20': series[i].ma20,
            'ma50': series[i].ma50,
            'revealed_at': i < _warmUp + _context
                ? null
                : _revealedAt[i - _warmUp - _context].toIso8601String(),
          },
      ],
      'marks': _marks,
      'intraday': switch (_open) {
        null => null,
        final o => {
          'session': _date(series[o.index].bar.time),
          'setup_mark_id': o.setupId,
          'slots': _slots,
          'bars': [
            for (final (k, b) in o.bars.indexed)
              {
                'time': b.time.toIso8601String(),
                'open': b.open,
                'high': b.high,
                'low': b.low,
                'close': b.close,
                'volume': b.volume,
                'revealed_at': o.revealedAt[k].toIso8601String(),
              },
          ],
          'decision': o.decision,
        },
      },
    };
  }

  static const _slots = 78;

  void next(DateTime now) {
    final open = _open;
    if (open != null) {
      if (open.decision != null) {
        // The session is decided: its daily candle comes, never its next 5-minute candles.
        _open = null;
        _reveal(now);
      } else if (open.bars.length < _slots) {
        final all = _intraday(open.index);
        open.bars.add(all[open.bars.length]);
        open.revealedAt.add(now);
      } else {
        _refuse('Séance finie : décidez « j\'entre ici » ou « pas d\'entrée ».', status: 409);
      }
      return;
    }
    if (_pendingSetup case final setup?) {
      if (_current + 1 >= series.length) _refuse('Plus de séance après celle-ci.', status: 409);
      _open = _Open(_current + 1, setup['id'] as String);
      _replayed.add(setup['id'] as String);
      return;
    }
    if (revealed >= _sessions) _refuse('Fin du rejeu : toute la fenêtre est révélée.', status: 409);
    _reveal(now);
  }

  void _reveal(DateTime now) {
    revealed++;
    _revealedAt.add(now);
  }

  int? _indexOf(String date) {
    for (var i = _firstShown; i <= _current; i++) {
      if (_date(series[i].bar.time) == date) return i;
    }
    return null;
  }

  void mark(Json body, DateTime now) {
    final kind = body['kind'] as String;
    final session = body['session'] as String;
    final comment = (body['comment'] as String? ?? '').trim();
    const kinds = {
      'consolidation_start',
      'setup_ready',
      'missed',
      'anticipation',
      'support',
      'note',
    };
    if (!kinds.contains(kind)) {
      _refuse('Marque inconnue : $kind.');
    }
    if (_indexOf(session) == null) _refuse('Séance non révélée : $session.');
    final today = _date(_currentSession);
    if (kind != 'consolidation_start' && session != today) {
      _refuse('Cette marque se pose sur la dernière séance révélée ($today).');
    }
    if (_open != null && kind != 'note') {
      _refuse('Une séance en 5 minutes est ouverte : décidez d\'abord.', status: 409);
    }
    if (kind == 'note' && comment.isEmpty) _refuse('Commentaire vide.');
    Json? line;
    if (kind == 'setup_ready' || kind == 'support') {
      line = body['line'] as Json?;
      if (line == null) {
        _refuse(
          kind == 'support'
              ? 'Un support demande son trait.'
              : 'Un setup prêt demande le trait de la résistance.',
        );
      }
      final type = line['kind'] ?? 'resistance', role = line['role'];
      final slot = DrawnSlot.values.where((s) => s.kind == type && s.role == role).firstOrNull;
      if (slot == null || slot.isSupport != (kind == 'support')) {
        _refuse('Type de trait refusé pour cette marque : $type${role == null ? '' : ', $role'}.');
      }
      line = {...line, ...slot.toJson()};
      final a = _indexOf((line['start'] as Json)['date'] as String);
      final b = _indexOf((line['end'] as Json)['date'] as String);
      if (a == null || b == null) _refuse('Un point du trait est sur une séance non révélée.');
      if (a >= b) _refuse('Le trait va d\'une séance à une séance plus tardive.');
      for (final end in [line['start'], line['end']]) {
        if ((end as Json)['snapped'] case final v? when v is! bool) {
          _refuse('« snapped » vaut vrai (aimanté) ou faux (libre) : $v.');
        }
      }
      // A second ready setup on the session replaces the first; a second support of one role too.
      // Those of the earlier sessions stay, as they were seen then.
      _marks.removeWhere(
        (m) => m['kind'] == kind && m['session'] == today && (m['line'] as Json?)?['role'] == role,
      );
    }
    final anticipation = <String, Object?>{};
    if (kind == 'anticipation') {
      final stop = (body['stop'] as num?)?.toDouble();
      final close = series[_current].bar.close;
      if (stop == null || stop <= 0) _refuse('Une anticipation demande son stop.');
      if (stop >= close) {
        _refuse('Le stop d\'une anticipation est sous la clôture de la séance ($close).');
      }
      final entry = body['entry'] as String? ?? 'next_open';
      if (entry != 'next_open') _refuse('Entrée inconnue : $entry.');
      anticipation.addAll({'stop': stop, 'entry': entry});
      // A second anticipation on the session replaces the first.
      _marks.removeWhere((m) => m['kind'] == 'anticipation' && m['session'] == today);
    }
    _marks.add({
      ...anticipation,
      'id': '$id-m${++_markCount}',
      'kind': kind,
      'session': session,
      'position': revealed,
      'created_at': now.toIso8601String(),
      'line': line,
      'comment': comment,
    });
  }

  void unmark(String markId) {
    if (_replayed.contains(markId)) {
      _refuse('Une séance en 5 minutes dépend de ce setup : il reste.', status: 409);
    }
    final before = _marks.length;
    _marks.removeWhere((m) => m['id'] == markId);
    if (_marks.length == before) throw NotFoundException('Marque inconnue : $markId.');
  }

  void decide(Json body, DateTime now) {
    final open = _open;
    if (open == null) _refuse('Aucune séance en 5 minutes ouverte.', status: 409);
    final kind = body['kind'] as String;
    final decision = <String, Object?>{
      'kind': kind,
      'revealed': open.bars.length,
      'created_at': now.toIso8601String(),
    };
    if (kind == 'entry') {
      final time = DateTime.parse(body['time'] as String).toUtc();
      final bar = open.bars.where((b) => b.time == time).firstOrNull;
      if (bar == null) _refuse('Bougie non révélée : ${time.toIso8601String()}.');
      final price = (body['price'] as num).toDouble(), stop = (body['stop'] as num).toDouble();
      if (price < bar.low || price > bar.high) {
        _refuse('Le prix d\'entrée est hors de la bougie (${bar.low} à ${bar.high}).');
      }
      if (stop >= price) _refuse('Le stop doit être sous le prix d\'entrée.');
      decision.addAll({'time': time.toIso8601String(), 'price': price, 'stop': stop});
    } else if (kind == 'no_entry') {
      const reasons = {'false_breakout', 'low_rvol', 'gap_too_large', 'weak_market', 'other'};
      if (body['reason'] case final r?) {
        if (!reasons.contains(r)) _refuse('Raison inconnue : $r.');
        decision['reason'] = r;
      }
    } else {
      _refuse('Décision inconnue : $kind.');
    }
    open.decision = decision;
    _decisions.add({...decision, 'session': _date(series[open.index].bar.time)});
  }

  /// The 5-minute candles of the session [index], drawn from its daily candle: open, high, low
  /// and close are those of the day.
  List<Bar> _intraday(int index) {
    final day = series[index].bar;
    final random = math.Random(seed * 1000 + index);
    final o = day.open, h = day.high, l = day.low, c = day.close;
    final n = _slots;
    // Where the high and the low are made.
    final iHigh = random.nextInt(n);
    var iLow = random.nextInt(n);
    if (iLow == iHigh) iLow = (iLow + 1 + random.nextInt(n - 1)) % n;
    final anchors = <(double, double)>[(0, o), (iHigh + 0.5, h), (iLow + 0.5, l), (n.toDouble(), c)]
      ..sort((a, b) => a.$1.compareTo(b.$1));
    double base(double t) {
      for (var k = 1; k < anchors.length; k++) {
        final (t0, p0) = anchors[k - 1];
        final (t1, p1) = anchors[k];
        if (t <= t1) return t1 == t0 ? p1 : p0 + (p1 - p0) * (t - t0) / (t1 - t0);
      }
      return c;
    }

    final range = h - l;
    final points = [
      for (var k = 0; k <= n; k++)
        k == 0 || k == n
            ? base(k.toDouble())
            : (base(k.toDouble()) + (random.nextDouble() - 0.5) * range * 0.12).clamp(l, h),
    ];
    final start = _marketOpen(day.time);
    final total = day.volume;
    final weights = [for (var k = 0; k < n; k++) 1 + 2.5 * math.pow((k - n / 2) / (n / 2), 2)];
    final sum = weights.reduce((a, b) => a + b);
    return [
      for (var k = 0; k < n; k++)
        () {
          final open = _cents(points[k]), close = _cents(points[k + 1]);
          var high = math.min(h, math.max(open, close) + random.nextDouble() * range * 0.04);
          var low = math.max(l, math.min(open, close) - random.nextDouble() * range * 0.04);
          if (k == iHigh) high = h;
          if (k == iLow) low = l;
          return Bar(
            time: start.add(Duration(minutes: 5 * k)),
            open: open,
            high: _cents(high),
            low: _cents(low),
            close: close,
            volume: (total * weights[k] / sum).round(),
          );
        }(),
    ];
  }
}

/// 09:30 in New York on [session], as a UTC instant.
DateTime _marketOpen(DateTime session) {
  final winter = DateTime.utc(session.year, session.month, session.day, 14, 30);
  return newYorkWallClock(winter).hour == 9 ? winter : winter.subtract(const Duration(hours: 1));
}

/// A stock with a prior trend, an impulse a few sessions into the window, a consolidation that
/// tightens on drying volume, then a breakout that holds or fails. Fixed seed.
List<_Daily> _fabricateSeries(int seed, int year) {
  final random = math.Random(seed);
  const warmUp = _Replay._warmUp, context = _Replay._context, window = _Replay._sessions;
  const total = warmUp + context + window + _Replay._after;
  final impulseStart = warmUp + context + 2 + random.nextInt(5);
  final impulseLength = 6 + random.nextInt(5);
  final baseLength = 8 + random.nextInt(9);
  final breakout = impulseStart + impulseLength + baseLength;
  final holds = random.nextBool();
  final flag = random.nextDouble() - 0.6; // most flags drift down a little

  double normal() {
    // Box-Muller.
    final u = 1 - random.nextDouble(), v = random.nextDouble();
    return math.sqrt(-2 * math.log(u)) * math.cos(2 * math.pi * v);
  }

  var day = DateTime.utc(year, 1, 2).add(Duration(days: random.nextInt(150)));
  var price = 15 + random.nextDouble() * 90;
  final volumeBase = 600000 + random.nextInt(2400000);
  final bars = <Bar>[];
  for (var i = 0; i < total; i++) {
    while (day.weekday > DateTime.friday) {
      day = day.add(const Duration(days: 1));
    }
    final (drift, vol, volume) = switch (i) {
      _ when i < impulseStart => (0.0015, 0.018, 1.0),
      _ when i < impulseStart + impulseLength => (0.03, 0.025, 2.2),
      _ when i < breakout => (
        0.003 * flag,
        0.02 - 0.011 * (i - impulseStart - impulseLength) / baseLength,
        0.9 - 0.4 * (i - impulseStart - impulseLength) / baseLength,
      ),
      _ when i == breakout => (0.055, 0.02, 2.8),
      _ => (holds ? 0.009 : -0.012, 0.022, 1.4),
    };
    final open = price * (1 + normal() * vol * 0.25);
    final close = open * (1 + drift + normal() * vol * 0.6);
    final high = math.max(open, close) * (1 + (normal().abs()) * vol * 0.45);
    final low = math.min(open, close) * (1 - (normal().abs()) * vol * 0.45);
    bars.add(
      Bar(
        time: day,
        open: _cents(open),
        high: _cents(high),
        low: _cents(low),
        close: _cents(close),
        volume: (volumeBase * volume * (0.75 + random.nextDouble() * 0.5)).round(),
      ),
    );
    price = close;
    day = day.add(const Duration(days: 1));
  }
  double? average(int i, int n) => i + 1 < n
      ? null
      : _cents(bars.skip(i + 1 - n).take(n).map((b) => b.close).reduce((a, b) => a + b) / n);
  return [
    for (final (i, b) in bars.indexed)
      (bar: b, ma10: average(i, 10), ma20: average(i, 20), ma50: average(i, 50)),
  ];
}
