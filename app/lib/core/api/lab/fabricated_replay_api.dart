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
  Future<ReplayState> advance(String id) => _answer(() {
    final r = _find(id)..advance(_now().toUtc());
    return _state(r);
  });

  @override
  Future<ReplayState> disarm(String id, String alertId) => _answer(() {
    final r = _find(id)..disarm(alertId, _now().toUtc());
    return _state(r);
  });

  @override
  Future<ReplayState> addMark(String id, NewReplayMark mark) => _answer(() {
    final r = _find(id)..mark(_wire(mark.toJson()), _now().toUtc());
    return _state(r);
  });

  @override
  Future<ReplayState> deleteMark(String id, String markId) => _answer(() {
    final r = _find(id)..unmark(markId, _now().toUtc());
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
  _Open(this.index, this.setupId, this.alertId);

  /// Index in the series of the session replayed in 5 minutes.
  final int index;
  final String setupId;
  final String alertId;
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

  final _decisions = <Json>[]; // every decision taken, kept as the server would

  /// Every alert, armed or ended (`triggered`, `disarmed`, `replaced`, `deleted`).
  final _alerts = <Json>[];
  var _alertCount = 0;

  int get _firstShown => _warmUp;
  int get _current => _warmUp + _context + revealed - 1;
  DateTime get _currentSession => series[_current].bar.time;
  bool get _done => revealed >= _sessions && _open == null;

  Iterable<Json> get _armed => _alerts.where((a) => a['ended'] == null);

  Iterable<Json> _crossed(int index) => _alerts.where(
    (a) => a['ended'] == 'triggered' && a['session'] == _date(series[index].bar.time),
  );

  bool get _awaiting {
    final open = _open;
    if (open == null || open.decision != null) return false;
    return _crossed(open.index).any((a) => a['direction'] == 'up');
  }

  /// The line of [markId] at the session [index], by session.
  double? _level(String markId, int index) {
    final line = _marks.where((m) => m['id'] == markId).firstOrNull?['line'] as Json?;
    if (line == null) return null;
    final a = _indexOf((line['start'] as Json)['date'] as String, all: true)!;
    final b = _indexOf((line['end'] as Json)['date'] as String, all: true)!;
    final pa = ((line['start'] as Json)['price'] as num).toDouble();
    final pb = ((line['end'] as Json)['price'] as num).toDouble();
    return pa + (pb - pa) * (index - a) / (b - a);
  }

  static double _threshold(double level, String direction) {
    final tick = level >= 1 ? 0.01 : 0.0001;
    final ticks = (level + (direction == 'up' ? tick : -tick)) / tick;
    final n = direction == 'up' ? (ticks - 1e-9).ceil() : (ticks + 1e-9).floor();
    return double.parse((n * tick).toStringAsFixed(4));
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
      'alerts': [
        for (final a in _armed)
          () {
            final watched =
                _open?.index ?? (nextIndex != null && revealed < _sessions ? nextIndex : null);
            final level = watched == null ? null : _level(a['mark_id'] as String, watched);
            return {
              for (final k in ['id', 'mark_id', 'direction', 'armed_at', 'position']) k: a[k],
              'level': level,
              'threshold': level == null ? null : _threshold(level, a['direction'] as String),
            };
          }(),
      ],
      'crossings': [
        if (_open == null && revealed > 0)
          for (final a in _crossed(_current))
            {
              'alert_id': a['id'],
              'direction': a['direction'],
              'time': a['time'],
              'level': a['level'],
              'threshold': a['threshold'],
            },
      ],
      'intraday': switch (_open) {
        null => null,
        final o => {
          'session': _date(series[o.index].bar.time),
          'setup_mark_id': o.setupId,
          'alert_id': o.alertId,
          'line_level': _level(o.setupId, o.index),
          'awaiting_decision': _awaiting,
          'crossings': [
            for (final a in _crossed(o.index))
              {
                'alert_id': a['id'],
                'direction': a['direction'],
                'time': a['time'],
                'level': a['level'],
                'threshold': a['threshold'],
              },
          ],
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

  void next(DateTime now) => _move(now, toAlert: false);

  void advance(DateTime now) => _move(now, toAlert: true);

  void _move(DateTime now, {required bool toAlert}) {
    if (_awaiting) {
      _refuse('La résistance est franchie : décidez d\'abord (E ou N).', status: 409);
    }
    final open = _open;
    if (open == null) {
      if (toAlert) _refuse('Aucune séance en 5 minutes ouverte.', status: 409);
      if (revealed >= _sessions) {
        _refuse('Fin du rejeu : toute la fenêtre est révélée.', status: 409);
      }
      final up = _armed.where((a) => a['direction'] == 'up').firstOrNull;
      if (up != null) {
        _open = _Open(_current + 1, up['mark_id'] as String, up['id'] as String);
        return;
      }
      // The low of the consolidation alone: the daily candle, its break seen on its low.
      _reveal(now);
      final day = series[_current].bar;
      for (final a in _armed.toList()) {
        final level = _level(a['mark_id'] as String, _current);
        if (level == null) continue;
        final threshold = _threshold(level, 'down');
        if (day.low > threshold + 1e-9) continue;
        a.addAll({
          'ended': 'triggered',
          'ended_at': now.toIso8601String(),
          'session': _date(day.time),
          'time': null,
          'level': level,
          'threshold': threshold,
        });
      }
      return;
    }
    if (open.decision != null) return _close(now); // nothing more in 5 minutes (D90, a)
    final all = _intraday(open.index);
    final watched = [for (final a in _armed) (a, _level(a['mark_id'] as String, open.index))];
    while (open.bars.length < _slots) {
      final k = open.bars.length, bar = all[k];
      open.bars.add(bar);
      open.revealedAt.add(now);
      var hit = false;
      for (final (a, level) in watched) {
        if (level == null || a['ended'] != null) continue;
        final up = a['direction'] == 'up';
        final threshold = _threshold(level, a['direction'] as String);
        // A resistance is never crossed before 09:35 (D68); a support is watched from 09:30.
        final crossed = up ? k >= 1 && bar.high >= threshold - 1e-9 : bar.low <= threshold + 1e-9;
        if (!crossed) continue;
        a.addAll({
          'ended': 'triggered',
          'ended_at': now.toIso8601String(),
          'session': _date(series[open.index].bar.time),
          'time': bar.time.toIso8601String(),
          'level': level,
          'threshold': threshold,
        });
        hit = true;
      }
      if (hit || !toAlert) return;
    }
    _close(now); // over without crossing: the alerts stay armed
  }

  void _close(DateTime now) {
    _open = null;
    _reveal(now);
  }

  void disarm(String alertId, DateTime now) {
    final a = _armed.where((a) => a['id'] == alertId).firstOrNull;
    if (a == null) throw NotFoundException('Pas d\'alerte armée $alertId.');
    a.addAll({'ended': 'disarmed', 'ended_at': now.toIso8601String()});
  }

  void _end(bool Function(Json a) which, String why, DateTime now) {
    for (final a in _armed.where(which).toList()) {
      a.addAll({'ended': why, 'ended_at': now.toIso8601String()});
    }
  }

  void _reveal(DateTime now) {
    revealed++;
    _revealedAt.add(now);
  }

  /// Index of the session [date] among those shown; with [all], of the whole series.
  int? _indexOf(String date, {bool all = false}) {
    for (var i = _firstShown; i <= (all ? series.length - 1 : _current); i++) {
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
      'resistance',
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
    if (kind == 'setup_ready' && body['line'] != null) {
      _refuse('Un setup prêt est un jugement, sans trait : tracez la résistance à part.');
    }
    if (kind == 'resistance' || kind == 'support') {
      line = body['line'] as Json?;
      if (line == null) {
        _refuse(
          kind == 'support' ? 'Un support demande son trait.' : 'Une résistance demande son trait.',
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
      // One resistance in sight: a new one replaces it. A second support of one role on the
      // session replaces the first; those of the earlier sessions stay, as they were seen then.
      final replaced = [
        for (final m in _marks)
          if (m['kind'] == kind &&
              (kind == 'resistance' ||
                  (m['session'] == today && (m['line'] as Json?)?['role'] == role)))
            m['id'],
      ];
      _marks.removeWhere((m) => replaced.contains(m['id']));
      _end((a) => replaced.contains(a['mark_id']), 'replaced', now);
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
    if (kind == 'setup_ready') {
      _marks.removeWhere((m) => m['kind'] == 'setup_ready' && m['session'] == today);
    }
    final markId = '$id-m${++_markCount}';
    // The alert the line arms: a resistance (up), the low of the consolidation (down).
    final direction = kind == 'resistance'
        ? 'up'
        : (kind == 'support' && line?['role'] == 'consolidation_low' ? 'down' : null);
    if (direction != null) {
      _end((a) => a['direction'] == direction, 'replaced', now);
      _alerts.add({
        'id': '$id-a${++_alertCount}',
        'mark_id': markId,
        'direction': direction,
        'armed_at': now.toIso8601String(),
        'position': revealed,
        'ended': null,
      });
    }
    _marks.add({
      ...anticipation,
      'id': markId,
      'kind': kind,
      'session': session,
      'position': revealed,
      'created_at': now.toIso8601String(),
      'line': line,
      'comment': comment,
    });
  }

  void unmark(String markId, DateTime now) {
    if (_open?.setupId == markId) {
      _refuse('La séance en 5 minutes ouverte dépend de ce trait : il reste.', status: 409);
    }
    final before = _marks.length;
    _marks.removeWhere((m) => m['id'] == markId);
    if (_marks.length == before) throw NotFoundException('Marque inconnue : $markId.');
    _end((a) => a['mark_id'] == markId, 'deleted', now);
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
      final crossing = _crossed(open.index).where((a) => a['direction'] == 'up').firstOrNull;
      var at = body['time'] as String?;
      var price = (body['price'] as num?)?.toDouble();
      if (at == null && price == null && crossing != null) {
        // « J'entre ici »: the candle of the crossing, a buy stop at the threshold.
        at = crossing['time'] as String;
        final bar = open.bars.firstWhere((b) => b.time == DateTime.parse(at!));
        price = math.max(bar.open, crossing['threshold'] as double);
      }
      if (at == null || price == null) _refuse('Entrée : l\'heure et le prix sont obligatoires.');
      final time = DateTime.parse(at).toUtc();
      final index = open.bars.indexWhere((b) => b.time == time);
      if (index < 0) _refuse('Bougie non révélée : ${time.toIso8601String()}.');
      final bar = open.bars[index];
      final stop =
          (body['stop'] as num?)?.toDouble() ??
          open.bars.take(index + 1).map((b) => b.low).reduce(math.min);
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
