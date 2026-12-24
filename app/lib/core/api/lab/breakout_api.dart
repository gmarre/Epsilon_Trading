import 'dart:convert';
import 'dart:math' as math;

import '../generated/noam_api_client.dart';
import '../models.dart';
import '../noam_api.dart';
import 'lab_models.dart';

/// The owner's confirmation of the breakouts of the inventory (`/lab/breakouts`, ADR 0108): a
/// sample of breakouts and counter-examples, mixed and blind. Each one shows the daily candles up
/// to the session D included, never after; the question is whether D breaks out of a
/// consolidation. Nothing here is a trade result.

DateTime _day(Object? v) => DateTime.parse('${v as String}T00:00:00Z');
double? _number(Object? v) => (v as num?)?.toDouble();
String _date(DateTime d) => d.toIso8601String().substring(0, 10);

enum BreakoutVerdict {
  yes('yes', 'Oui', 'cassure'),
  no('no', 'Non', 'pas une cassure'),
  unsure('unsure', 'Douteux', 'douteux');

  const BreakoutVerdict(this.wire, this.label, this.meaning);
  final String wire;
  final String label;
  final String meaning;

  static BreakoutVerdict? parse(Object? v) =>
      v == null ? null : values.firstWhere((s) => s.wire == v);
}

/// `GET /lab/breakouts`: one chart of the sample, without what the engine thought of it.
class BreakoutCheckItem {
  const BreakoutCheckItem({
    required this.id,
    required this.symbol,
    required this.session,
    this.verdict,
  });

  factory BreakoutCheckItem.fromJson(Json j) => BreakoutCheckItem(
    id: j['id'] as String,
    symbol: j['ticker'] as String,
    session: _day(j['session']),
    verdict: BreakoutVerdict.parse(j['verdict']),
  );

  final String id;
  final String symbol;
  final DateTime session;
  final BreakoutVerdict? verdict;
}

/// `GET /lab/breakouts/{id}`: the candles up to D included.
class BreakoutCheck {
  const BreakoutCheck({
    required this.id,
    required this.symbol,
    required this.session,
    required this.consolidationFirst,
    required this.consolidationLast,
    required this.bars,
    this.verdict,
    this.note,
  });

  /// Candles after D, if a server sent any, are dropped: they are never shown.
  factory BreakoutCheck.fromJson(Json j) {
    final session = _day(j['session']);
    return BreakoutCheck(
      id: j['id'] as String,
      symbol: j['ticker'] as String,
      session: session,
      consolidationFirst: _day(j['consolidation_first']),
      consolidationLast: _day(j['consolidation_last']),
      bars: [
        for (final b in j['bars'] as List<Object?>)
          if (!_day((b as Json)['time']).isAfter(session))
            (
              bar: Bar.fromJson(b),
              ma10: _number(b['ma10']),
              ma20: _number(b['ma20']),
              ma50: _number(b['ma50']),
            ),
      ],
      verdict: BreakoutVerdict.parse(j['verdict']),
      note: j['note'] as String?,
    );
  }

  final String id;
  final String symbol;

  /// D: the last candle.
  final DateTime session;

  /// The 5 sessions before D, the consolidation the engine reads.
  final DateTime consolidationFirst;
  final DateTime consolidationLast;
  final List<SetupBar> bars;
  final BreakoutVerdict? verdict;
  final String? note;
}

abstract interface class BreakoutCheckApi {
  /// `GET /lab/breakouts`, in the order of the draw.
  Future<List<BreakoutCheckItem>> listChecks();

  /// `GET /lab/breakouts/{id}`.
  Future<BreakoutCheck> getCheck(String id);

  /// `PUT /lab/breakouts/{id}/verdict`; a changed answer ends the previous one, kept.
  Future<BreakoutCheck> setVerdict(String id, BreakoutVerdict verdict, {String? note});
}

/// [BreakoutCheckApi] against the backend (ADR 0108).
class HttpBreakoutCheckApi implements BreakoutCheckApi {
  HttpBreakoutCheckApi(this._client, this._guard);

  final NoamApiClient _client;
  final Future<T> Function<T>(Future<T> Function() call) _guard;

  @override
  Future<List<BreakoutCheckItem>> listChecks() => _guard(() async {
    final json = await _client.listBreakoutChecks() as Json;
    return [for (final r in json['items'] as List<Object?>) BreakoutCheckItem.fromJson(r as Json)];
  });

  @override
  Future<BreakoutCheck> getCheck(String id) => _guard(
    () async => BreakoutCheck.fromJson(await _client.getBreakoutCheck(checkId: id) as Json),
  );

  @override
  Future<BreakoutCheck> setVerdict(String id, BreakoutVerdict verdict, {String? note}) => _guard(
    () async => BreakoutCheck.fromJson(
      await _client.setBreakoutVerdict(checkId: id, body: {'verdict': verdict.wire, 'note': ?note})
          as Json,
    ),
  );
}

/// [BreakoutCheckApi] on fabricated candles, for the fixtures and the tests. Nothing here is
/// market data.
class FabricatedBreakoutCheckApi implements BreakoutCheckApi {
  FabricatedBreakoutCheckApi({this.count = 8, this.latency = Duration.zero});

  final int count;
  final Duration latency;
  final _answers = <String, (BreakoutVerdict, String?)>{};

  static const shown = 60;

  Future<T> _answer<T>(T Function() call) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    return call();
  }

  String _id(int i) => 'c${(i * 7919).toRadixString(16).padLeft(10, '0')}';

  DateTime _session(int i) => DateTime.utc(2019, 3, 4).add(Duration(days: 7 * i));

  int _index(String id) {
    for (var i = 0; i < count; i++) {
      if (_id(i) == id) return i;
    }
    throw NotFoundException('Cassure inconnue : $id.');
  }

  Json _json(int i) {
    final d = _session(i);
    final days = <DateTime>[];
    for (var day = d; days.length < shown; day = day.subtract(const Duration(days: 1))) {
      if (day.weekday <= 5) days.insert(0, day);
    }
    final rnd = math.Random(i);
    var close = 20.0 + i;
    final bars = <Json>[];
    for (final (k, day) in days.indexed) {
      final last = k == days.length - 1;
      final open = close;
      final drift = k < 40 ? 0.012 : 0.0;
      close = last
          ? open * (i.isEven ? 1.05 : 0.99)
          : open * (1 + drift + 0.01 * (rnd.nextDouble() - 0.5));
      bars.add({
        'time': _date(day),
        'open': open,
        'high': math.max(open, close) * 1.008,
        'low': math.min(open, close) * 0.992,
        'close': close,
        'volume': last ? 3000000 : 1000000,
        'ma10': null,
        'ma20': null,
        'ma50': null,
      });
    }
    final answer = _answers[_id(i)];
    return jsonDecode(
      jsonEncode({
        'id': _id(i),
        'ticker': 'FAB${String.fromCharCode(65 + i % 26)}',
        'session': _date(d),
        'consolidation_first': _date(days[days.length - 6].toUtc()),
        'consolidation_last': _date(days[days.length - 2].toUtc()),
        'bars': bars,
        'verdict': answer?.$1.wire,
        'note': answer?.$2,
      }),
    ) as Json;
  }

  @override
  Future<List<BreakoutCheckItem>> listChecks() => _answer(
    () => [
      for (var i = 0; i < count; i++)
        BreakoutCheckItem(
          id: _id(i),
          symbol: 'FAB${String.fromCharCode(65 + i % 26)}',
          session: _session(i),
          verdict: _answers[_id(i)]?.$1,
        ),
    ],
  );

  @override
  Future<BreakoutCheck> getCheck(String id) =>
      _answer(() => BreakoutCheck.fromJson(_json(_index(id))));

  @override
  Future<BreakoutCheck> setVerdict(String id, BreakoutVerdict verdict, {String? note}) =>
      _answer(() {
        final i = _index(id);
        final text = note?.trim();
        _answers[id] = (verdict, text == null || text.isEmpty ? null : text);
        return BreakoutCheck.fromJson(_json(i));
      });
}
