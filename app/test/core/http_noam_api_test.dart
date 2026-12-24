import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:noam_app/core/api/generated/noam_api_client.dart';
import 'package:noam_app/core/api/http_noam_api.dart';
import 'package:noam_app/core/api/lab/breakout_api.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/lab/replay_models.dart';
import 'package:noam_app/core/api/models.dart';
import 'package:noam_app/core/api/noam_api.dart';

import '../../tool/generate_api_client.dart' show generateClient;

final _base = Uri.parse('http://127.0.0.1:8000');

/// Answers of a fake backend: path → (status, JSON body).
HttpNoamApi _api(Map<String, (int, Object?)> routes, {List<http.Request>? seen}) => HttpNoamApi(
  _base,
  client: MockClient((request) async {
    seen?.add(request);
    final key = '${request.method} ${request.url.path}';
    final (status, body) = routes[key] ?? (404, {'detail': 'introuvable : $key'});
    return http.Response.bytes(
      utf8.encode(body is String ? body : jsonEncode(body)),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
  }),
);

Map<String, Object?> _fixture(String path) =>
    jsonDecode(File('assets/fixtures/api/$path').readAsStringSync()) as Map<String, Object?>;

void main() {
  test('runs are read through the generated client', () async {
    final api = _api({'GET /runs': (200, _fixture('runs.json'))});
    final runs = await api.listRuns();
    expect(runs.map((r) => r.id), ['129', '128', '127', '126', '125', '124']);
    expect(api.isIllustrative, isFalse);
  });

  test('a partial run of the backend has no headline', () async {
    final run = {
      ...(_fixture('runs.json')['items'] as List<Object?>).first as Map<String, Object?>,
      'id': '1',
      'status': 'partial',
      'headline': null,
      'git_commit': null,
      'job_id': '1',
    };
    final api = _api({
      'GET /runs/1': (
        200,
        {
          ...run,
          'metrics': null,
          'by_year': <Object?>[],
          'by_regime': <Object?>[],
          'notes': ['Passes A et B seulement'],
        },
      ),
    });
    final detail = await api.getRun('1');
    expect(detail.summary.status, RunStatus.partial);
    expect(detail.summary.status.finished, isTrue);
    expect(detail.summary.headline, isNull);
    expect(detail.summary.gitCommit, isNull);
    expect(detail.reference, isNull);
    expect(detail.notes, ['Passes A et B seulement']);
  });

  test('trades and equity of a profile are asked by its name (D77)', () async {
    final seen = <http.Request>[];
    final api = _api({
      'GET /runs/128': (200, _fixture('runs/128.json')),
      'GET /runs/128/trades': (200, _fixture('runs/128.defensive.trades.json')),
      'GET /runs/128/equity': (200, _fixture('runs/128.equity.json')),
    }, seen: seen);
    expect((await api.getRun('128')).profiles, hasLength(2));
    await api.getRunTrades('128', profile: RunProfile.defensive);
    expect(seen.last.url.queryParameters, {'profile': 'defensive'});
    await api.getRunEquity('128');
    expect(seen.last.url.queryParameters, isEmpty); // the reference one, by default
  });

  test('a run without benchmark nor drawdown is read', () async {
    final run = _fixture('runs/128.json');
    final metrics = {
      ...run['metrics']! as Map<String, Object?>,
      'benchmark': null,
      'max_drawdown_date': null,
    };
    final api = _api({
      'GET /runs/128': (200, {...run, 'metrics': metrics, 'companion': null}),
    });
    final detail = await api.getRun('128');
    expect(detail.reference!.metrics.benchmark, isNull);
    expect(detail.reference!.metrics.maxDrawdownDate, isNull);
    expect(detail.profiles, hasLength(1));
  });

  test('the D62 lock of the backend comes back as a refusal', () async {
    final seen = <http.Request>[];
    final api = _api({
      'POST /runs': (403, {'detail': 'la période de validation est verrouillée'}),
    }, seen: seen);
    final request = RunRequest(
      strategyId: 'noam_breakout_long',
      strategyVersion: '0.1.0',
      capital: 10000,
      costMultiplier: 1,
      engine: EngineMode.fast,
      warmupSessions: 252,
      train: DateRange(DateTime.utc(2018), DateTime.utc(2022, 12, 31)),
      test: DateRange(DateTime.utc(2023), DateTime.utc(2024, 12, 31)),
      validation: DateRange(DateTime.utc(2025), DateTime.utc(2026, 12, 31)),
      includeTest: true,
      unlockValidation: false,
    );
    await expectLater(
      api.createRun(request),
      throwsA(
        isA<RefusedException>()
            .having((e) => e.statusCode, 'status', 403)
            .having((e) => e.message, 'message', contains('verrouillée')),
      ),
    );
    final body = jsonDecode(seen.single.body) as Map<String, Object?>;
    expect(body['touched'], ['train', 'test']);
    expect(body['periods'], containsPair('train', {'from': '2018-01-01', 'to': '2022-12-31'}));
  });

  test('a save refused by the validator carries its issues', () async {
    final api = _api({
      'PUT /strategies/s': (
        422,
        {
          'ok': false,
          'changed': true,
          'version': '0.2.0',
          'yaml': 'meta: {}\n',
          'issues': [
            {'level': 'error', 'where': 'account_rules', 'message': 'assouplit HR-02'},
          ],
        },
      ),
    });
    await expectLater(
      api.saveStrategy('s', baseHash: 'h', document: const {}),
      throwsA(
        isA<StrategyRejectedException>()
            .having((e) => e.message, 'message', contains('HR-02'))
            .having((e) => e.check.issues.single.isError, 'error', isTrue),
      ),
    );
  });

  test('a stale strategy is refused, an unknown one is not found', () async {
    final api = _api({
      'PUT /strategies/s': (409, {'detail': 'le fichier a changé'}),
    });
    await expectLater(
      api.saveStrategy('s', baseHash: 'h', document: const {}),
      throwsA(isA<RefusedException>()),
    );
    await expectLater(api.getStrategy('nope'), throwsA(isA<NotFoundException>()));
  });

  test('market, instruments and data are read from the backend', () async {
    final seen = <http.Request>[];
    final api = _api({
      'GET /market/sessions': (200, _fixture('market/sessions.json')),
      'GET /market/sessions/2026-12-11': (200, _fixture('market/sessions/2026-12-11.json')),
      'GET /strategies/noam_breakout_long/sensitivity': (
        200,
        _fixture('strategies/noam_breakout_long.sensitivity.json'),
      ),
      'GET /instruments': (200, _fixture('instruments.json')),
      'GET /instruments/tkr%3ANVDA%3A2018-01-31': (
        200,
        _fixture('instruments/tkr_NVDA_2018-01-31.json'),
      ),
      'GET /instruments/tkr%3ANVDA%3A2018-01-31/bars': (
        200,
        _fixture('instruments/tkr_NVDA_2018-01-31.bars_5m.json'),
      ),
      'GET /data/status': (200, _fixture('data/status.json')),
      'POST /data/verify': (
        200,
        {
          'ok': false,
          'checked_at': null,
          'problems': <Object?>['[minute] manquants : 1'],
        },
      ),
    }, seen: seen);
    final sessions = await api.listMarketSessions();
    expect(sessions.dates.last, DateTime.utc(2026, 12, 11));
    final session = await api.getMarketSession(DateTime.utc(2026, 12, 11));
    expect(session.stages.first.key, 'universe');
    expect((await api.getFunnelSensitivity('noam_breakout_long')).items, isNotEmpty);
    expect((await api.searchInstruments(' nv ')).first.symbol, 'NVDA');
    expect(seen.last.url.queryParameters, {'q': 'nv'});
    expect((await api.getInstrument('tkr:NVDA:2018-01-31')).splits, hasLength(2));
    final bars = await api.getBars(
      'tkr:NVDA:2018-01-31',
      tf: Timeframe.m5,
      prices: PriceScale.adjusted,
      from: DateTime.utc(2024, 9, 23),
    );
    expect(bars.bars, isNotEmpty);
    expect(seen.last.url.queryParameters, {'tf': '5m', 'prices': 'adjusted', 'from': '2024-09-23'});
    await api.getBars('tkr:NVDA:2018-01-31', tf: Timeframe.d1, from: DateTime.utc(2024, 9, 23));
    expect(seen.last.url.queryParameters, {'tf': '1d', 'prices': 'session'}); // whole history
    expect((await api.getDataStatus()).sessions, 2500);
    final check = await api.verifyData();
    expect((check.ok, check.checkedAt), (false, null));
    expect(check.problems, ['[minute] manquants : 1']);
  });

  test('compare returns the runs with figures and the others apart', () async {
    final run = _fixture('runs/129.json');
    final api = _api({
      'GET /runs/compare': (
        200,
        {
          'items': [run],
          'skipped': [
            {'id': '7', 'reason': 'pas de résultats chiffrés (partial)'},
          ],
          'differences': <Object?>[],
          'families': <Object?>[],
        },
      ),
    });
    final comparison = await api.compareRuns(['129', '7']);
    expect(comparison.runs.single.summary.id, '129');
    expect(comparison.skipped.single, (id: '7', reason: 'pas de résultats chiffrés (partial)'));
  });

  test('an unreachable backend gives a readable message', () async {
    final api = HttpNoamApi(
      _base,
      client: MockClient((_) async => throw http.ClientException('connexion refusée')),
    );
    await expectLater(
      api.listRuns(),
      throwsA(isA<NoamApiException>().having((e) => e.message, 'message', contains('noam serve'))),
    );
  });

  group('generated client', () {
    final spec = jsonDecode(File('openapi.json').readAsStringSync()) as Map<String, Object?>;

    test('is up to date with openapi.json', () {
      // dart format reflows the generated code: compare without layout
      String plain(String code) =>
          code.replaceAll(RegExp(r'\s+'), '').replaceAll(RegExp(r',(?=[\])}])'), '');
      final current = File('lib/core/api/generated/noam_api_client.dart').readAsStringSync();
      expect(
        plain(current),
        plain(generateClient(spec)),
        reason: 'relancer : dart run tool/generate_api_client.dart',
      );
    });

    test('the verdict is read through the generated client', () async {
      final seen = <http.Request>[];
      final api = _api({
        'GET /runs/125/verdict': (200, _fixture('runs/125.verdict.json')),
      }, seen: seen);
      final v = await api.getRunVerdict('125');
      expect(v.criteria, hasLength(10));
      expect(seen.single.url.path, '/runs/125/verdict');
    });

    test('the diagnostic is not served before P1-18: nothing is sent', () async {
      final seen = <http.Request>[];
      final api = _api(const {}, seen: seen);
      await expectLater(api.getRunDiagnostic('125'), throwsA(isA<NotServedException>()));
      await expectLater(
        api.launchDiagnosticVariants('125', ['late_entry']),
        throwsA(isA<NotServedException>()),
      );
      expect(seen, isEmpty);
    });

    test('the enums of the app are those of the API', () {
      expect(RunStatus.values.map((s) => s.name), ApiEnums.runSummaryStatus);
      expect(ResearchPeriod.values.map((p) => p.name), ApiEnums.runPeriodTouched);
      expect(EngineMode.values.map((e) => e.wire), ApiEnums.runCreateEngine);
      expect(PhaseState.values.map((p) => p.name), ApiEnums.phaseProgressState);
      expect(DrawdownLevel.values.map((l) => l.wire), ApiEnums.equityPointLevel);
      expect(RunProfile.values.map((p) => p.wire), ApiEnums.runDetailProfile);
      expect(VerdictStatus.values.map((s) => s.wire), ApiEnums.verdictCriterionStatus);
      expect(CriterionUnit.values.map((u) => u.name), ApiEnums.verdictCriterionUnit);
    });
  });

  test('labels of the setup review go to the backend', () async {
    final seen = <http.Request>[];
    const at = '/lab/labels/2022-11-14/tkr%3ACRWD%3A2018-01-31';
    final label = {
      'session': '2022-11-14',
      'instrument_id': 'tkr:CRWD:2018-01-31',
      'symbol': 'CRWD',
      'answer': 'maybe',
      'rules_shown': false,
      'labelled_at': '2026-12-15T20:00:00Z',
      'shown_at': '2026-12-15T20:05:00Z',
      'blind': true,
    };
    final lab = _api({
      'GET /lab/labels': (
        200,
        {
          'items': [label],
        },
      ),
      'PUT $at': (200, label),
      'DELETE $at': (204, ''),
    }, seen: seen).lab;
    final chart = SetupChart(
      instrumentId: 'tkr:CRWD:2018-01-31',
      symbol: 'CRWD',
      session: DateTime.utc(2022, 11, 14),
      bars: const [],
      measures: const {},
      verdicts: const [],
    );
    final listed = (await lab.listLabels()).single;
    expect((listed.answer, listed.blind), (SetupAnswer.maybe, true));
    final saved = await lab.saveLabel(chart, SetupAnswer.maybe, rulesShown: false);
    expect(saved.blind, isTrue);
    expect(jsonDecode(seen.last.body), {'symbol': 'CRWD', 'answer': 'maybe', 'rules_shown': false});
    await lab.deleteLabel(chart);
    expect(seen.last.method, 'DELETE');
  });

  test('the notes and the drawn lines go to the backend, by chart', () async {
    final seen = <http.Request>[];
    const at = '2019-01-08/tkr%3ACROX%3A2018-01-31', id = 'tkr:CROX:2018-01-31';
    final d = DateTime.utc(2019, 1, 8);
    final line = {
      'session': '2019-01-08',
      'instrument_id': id,
      'symbol': 'CROX',
      'start': {'date': '2019-01-03', 'price': 25.4},
      'end': {'date': '2019-01-07', 'price': 24.9},
      'drawn_at': '2026-12-16T10:00:00Z',
      'shown_at': null,
      'blind': true,
    };
    final note = {
      'session': '2019-01-08',
      'instrument_id': id,
      'symbol': 'CROX',
      'comment': 'net',
      'tags': ['descending_flag'],
      'timing': {'seen': 'too_late', 'sessions': 2},
      'noted_at': '2026-12-16T10:00:00Z',
      'shown_at': '2026-12-16T09:00:00Z',
      'blind': false,
    };
    final lab = _api({
      'GET /lab/drawn-lines': (
        200,
        {
          'items': [line],
        },
      ),
      'PUT /lab/drawn-lines/$at': (200, line),
      'DELETE /lab/drawn-lines/$at': (204, ''),
      'GET /lab/notes': (
        200,
        {
          'items': [note],
        },
      ),
      'PUT /lab/notes/$at': (200, note),
      'DELETE /lab/notes/$at': (204, ''),
    }, seen: seen).lab;

    final drawn = (await lab.listDrawnLines()).single;
    expect(drawn.start, (session: DateTime.utc(2019, 1, 3), price: 25.4));
    expect((await lab.saveDrawnLine(drawn)).blind, isTrue);
    expect(jsonDecode(seen.last.body), {
      'symbol': 'CROX',
      'points': [line['start'], line['end']],
    });
    expect((drawn.startSnapped, drawn.endSnapped), (null, null));
    // The flag « aimanté / libre » goes with each point (`DrawnPoint`); an unknown one is not
    // sent.
    final flagged = DrawnLine(
      session: drawn.session,
      instrumentId: drawn.instrumentId,
      symbol: drawn.symbol,
      start: drawn.start,
      end: drawn.end,
      startSnapped: true,
      endSnapped: false,
    );
    final kept = await lab.saveDrawnLine(flagged);
    expect(jsonDecode(seen.last.body), {
      'symbol': 'CROX',
      'points': [
        {...line['start']! as Map<String, Object?>, 'snapped': true},
        {...line['end']! as Map<String, Object?>, 'snapped': false},
      ],
    });
    expect(flagged.marked(kept).endSnapped, isFalse);
    expect(
      DrawnLine.fromJson({
        ...line,
        'start': {...line['start']! as Map<String, Object?>, 'snapped': true},
      }).startSnapped,
      isTrue,
    );
    // A support goes with its type and its role (ADR 0107, § 6); the resistance without them.
    expect(lab.keepsSupports, isTrue);
    final support = DrawnLine(
      session: drawn.session,
      instrumentId: drawn.instrumentId,
      symbol: drawn.symbol,
      start: drawn.start,
      end: drawn.end,
      slot: DrawnSlot.widerSupport,
    );
    await lab.saveDrawnLine(support);
    expect(jsonDecode(seen.last.body), {
      'symbol': 'CROX',
      'kind': 'support',
      'role': 'wider',
      'points': [line['start'], line['end']],
    });
    await lab.deleteDrawnLine(d, id, slot: DrawnSlot.support);
    expect(seen.last.url.queryParameters, {'kind': 'support', 'role': 'consolidation_low'});
    await lab.deleteDrawnLine(d, id);
    expect(seen.last.url.queryParameters, {'kind': 'resistance'});

    final read = (await lab.listNotes()).single;
    expect(read.tags, {SetupTag.descendingFlag});
    expect(read.blind, isFalse);
    expect((await lab.saveNote(read)).blind, isFalse);
    expect(jsonDecode(seen.last.body), {
      for (final k in ['symbol', 'comment', 'tags', 'timing']) k: note[k],
    });
    await lab.deleteNote(d, id);
    expect(seen.map((r) => r.method), [
      'GET',
      'PUT',
      'PUT',
      'PUT',
      'DELETE',
      'DELETE',
      'GET',
      'PUT',
      'DELETE',
    ]);
  });

  test('the lines of the engine and the other days are read by stock and session', () async {
    final stock = (_fixture('lab/charts/2018-10-29.json')['items']! as List<Object?>)
        .cast<Map<String, Object?>>()
        .first;
    final day = (stock['days']! as List<Object?>).last as Map<String, Object?>;
    const id = 'tkr:CRWD:2018-01-31', at = 'tkr%3ACRWD%3A2018-01-31/2018-11-01';
    final lab = _api({
      'GET /lab/charts/$at': (
        200,
        {...day, 'instrument_id': id, 'ticker': 'CRWD', 'daily': stock['daily']},
      ),
      'GET /lab/lines/$at': (
        200,
        {
          'instrument_id': id,
          'session': '2018-11-01',
          'lines': (stock['lines']! as Map<String, Object?>)['2018-11-01'],
        },
      ),
    }).lab;
    final d = DateTime.utc(2018, 11, 1);
    expect((await lab.getSetupChart(id, d)).nextSession, DateTime.utc(2018, 11, 2));
    expect((await lab.getPivotLines(id, d)).map((l) => (l.key, l.scale, l.envelope)), [
      ('pivot_line5', 5, false),
      ('pivot_line10', 10, false),
      ('pivot_line_v1', 20, true),
    ]);
  });

  test('the seven reads of the laboratory carry the pivot, the signal and the filters', () async {
    final seen = <http.Request>[];
    final empty = {'items': <Object?>[]};
    const day = '2018-10-29_DECK.json', review = '2018-10-29.json';
    final lab = _api({
      'GET /lab/dataset': (
        200,
        {
          'version': '1',
          'period': {'from': '2018-01-01', 'to': '2022-12-31'},
          'rows': 3,
          'pivots': ['pivot3', 'pivot5'],
          'reviewed_sessions': ['2018-10-29'],
          'dictionary': <Object?>[],
        },
      ),
      'GET /lab/measures/chan5_slope_adr': (
        200,
        {
          'key': 'chan5_slope_adr',
          'missing': 0,
          'set_aside': {'hard_rules': 0, 'at_stop': 0, 'flagged': 0},
          'flagged': 0,
          'bins': <Object?>[],
        },
      ),
      'GET /lab/correlations': (200, {'keys': <Object?>[], 'matrix': <Object?>[]}),
      'GET /lab/regime': (200, {'months': <Object?>[]}),
      'GET /lab/candidates': (200, empty),
      'GET /lab/days/tkr%3ADECK%3A2018-01-31/2018-10-29': (200, _fixture('lab/days/$day')),
      'GET /lab/review/2018-10-29': (200, _fixture('lab/review/$review')),
    }, seen: seen).lab;
    const reading = (pivot: 'pivot3', signal: EntrySignal.first, excludeFlagged: true);
    final session = DateTime.utc(2018, 10, 29);
    Map<String, String> query() => seen.last.url.queryParameters;
    const trades = {'pivot': 'pivot3', 'signal': 'sig', 'exclude_flagged': 'true'};

    expect((await lab.getDataset()).reviewedSessions, [session]);
    await lab.getMeasure('chan5_slope_adr', reading, year: 2020, sa: 0.5);
    expect(query(), {...trades, 'year': '2020', 'sa': '0.5'});
    await lab.getCorrelations();
    await lab.getMonths(reading);
    expect(query(), trades);
    await lab.listCandidates(
      reading,
      month: DateTime.utc(2020, 3),
      status: CandidateStatus.noBreakout,
    );
    expect(query(), {...trades, 'month': '2020-03', 'status': 'no_breakout'});
    expect((await lab.getDay('tkr:DECK:2018-01-31', session, reading)).replay, isNotNull);
    expect(query(), {'pivot': 'pivot3', 'signal': 'sig'});
    expect(await lab.getReview(session), isNotEmpty);
    await expectLater(lab.getReview(DateTime.utc(2018, 10, 30)), throwsA(isA<NotFoundException>()));
  });

  test('the replay review goes to the backend, which holds its state (ADR 0107)', () async {
    final seen = <http.Request>[];
    const base = '/lab/replays/20190315-ABC';
    final state = {
      'id': '20190315-ABC',
      'instrument_id': 'I1',
      'ticker': 'ABC',
      'sessions': 40,
      'revealed': 1,
      'next_session': '2019-02-26',
      'done': false,
      'daily': [
        for (final (day, at) in [('2019-02-22', null), ('2019-02-25', '2026-12-23T21:00:00Z')])
          {
            'time': day,
            'open': 10.0,
            'high': 11.0,
            'low': 9.5,
            'close': 10.5,
            'volume': 1000,
            'ma10': null,
            'ma20': null,
            'ma50': null,
            'revealed_at': at,
          },
      ],
      'marks': [
        {
          'id': 7,
          'kind': 'setup_ready',
          'session': '2019-02-25',
          'position': 1,
          'created_at': '2026-12-23T21:00:01Z',
          'line': {
            'kind': 'resistance',
            'role': null,
            'start': {'date': '2019-02-22', 'price': 11.0, 'snapped': true},
            'end': {'date': '2019-02-25', 'price': 11.0, 'snapped': false},
          },
          'comment': '',
        },
      ],
      'intraday': {
        'session': '2019-02-26',
        'setup_mark_id': 7,
        'slots': 78,
        'bars': <Object?>[],
        'decision': null,
        'line_level': 11.0,
        'prev_close': 10.5,
        'prev_high': 11.0,
        'low_of_day': null,
      },
    };
    final replay = _api({
      'GET /lab/replays': (
        200,
        {
          'items': [
            {
              'id': '20190315-ABC',
              'instrument_id': 'I1',
              'ticker': 'ABC',
              'year': 2019,
              'sessions': 40,
              'revealed': 1,
              'status': 'started',
            },
          ],
        },
      ),
      'GET $base': (200, state),
      'POST $base/next': (200, state),
      'POST $base/marks': (200, state),
      'DELETE $base/marks/7': (409, {'detail': 'la séance en 5 minutes du 2019-02-26 en dépend'}),
      'PUT $base/decision': (200, state),
    }, seen: seen).replay;

    expect((await replay.listReplays()).single.status, ReplayStatus.started);
    final read = await replay.getReplay('20190315-ABC');
    expect((read.context, read.revealed), (1, 1));
    expect(read.marks.single.id, '7');
    expect(read.intraday!.setupMarkId, '7');
    expect(read.openSetup?.slot, DrawnSlot.resistance);
    await replay.next('20190315-ABC');
    expect(seen.last.method, 'POST');
    final entry = DateTime.utc(2019, 2, 26, 14, 35);
    await replay.decide(
      '20190315-ABC',
      IntradayDecision.entry(time: entry, price: 11.02, stop: 10.8),
    );
    expect(jsonDecode(seen.last.body), {
      'kind': 'entry',
      'time': '2019-02-26T14:35:00.000Z',
      'price': 11.02,
      'stop': 10.8,
    });
    await expectLater(replay.deleteMark('20190315-ABC', '7'), throwsA(isA<RefusedException>()));
  });

  test('the confirmation of the breakouts never shows a candle after D (ADR 0108)', () async {
    final seen = <http.Request>[];
    Map<String, Object?> bar(String day) => {
      'time': day,
      'open': 10.0,
      'high': 10.5,
      'low': 9.8,
      'close': 10.2,
      'volume': 1000,
      'ma10': null,
      'ma20': 10.0,
      'ma50': null,
    };
    final check = {
      'id': 'c0123456789',
      'ticker': 'ABC',
      'session': '2019-03-15',
      'consolidation_first': '2019-03-08',
      'consolidation_last': '2019-03-14',
      'bars': [bar('2019-03-14'), bar('2019-03-15'), bar('2019-03-18')],
      'verdict': 'unsure',
      'note': null,
    };
    final breakouts = _api({
      'GET /lab/breakouts': (
        200,
        {
          'items': [
            {'id': 'c0123456789', 'ticker': 'ABC', 'session': '2019-03-15', 'verdict': null},
          ],
        },
      ),
      'GET /lab/breakouts/c0123456789': (200, check),
      'PUT /lab/breakouts/c0123456789/verdict': (200, {...check, 'verdict': 'yes'}),
    }, seen: seen).breakouts;
    final [item] = await breakouts.listChecks();
    expect((item.symbol, item.verdict), ('ABC', null));
    final read = await breakouts.getCheck(item.id);
    expect(read.bars.map((b) => b.bar.time.day), [14, 15]); // the 18th is dropped
    expect(read.verdict, BreakoutVerdict.unsure);
    expect(read.bars.first.ma20, 10.0);
    final answered = await breakouts.setVerdict(item.id, BreakoutVerdict.yes, note: 'nette');
    expect(answered.verdict, BreakoutVerdict.yes);
    expect(jsonDecode(seen.last.body), {'verdict': 'yes', 'note': 'nette'});
  });
}
