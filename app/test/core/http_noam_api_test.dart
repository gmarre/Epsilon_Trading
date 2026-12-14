import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:noam_app/core/api/generated/noam_api_client.dart';
import 'package:noam_app/core/api/http_noam_api.dart';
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
    expect(detail.metrics, isNull);
    expect(detail.notes, ['Passes A et B seulement']);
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

  test('resources the backend does not serve yet say so', () async {
    final api = _api({});
    await expectLater(api.getDataStatus(), throwsA(isA<NotServedException>()));
    await expectLater(api.listMarketSessions(), throwsA(isA<NotServedException>()));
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

    test('the enums of the app are those of the API', () {
      expect(RunStatus.values.map((s) => s.name), ApiEnums.runSummaryStatus);
      expect(ResearchPeriod.values.map((p) => p.name), ApiEnums.runPeriodTouched);
      expect(EngineMode.values.map((e) => e.wire), ApiEnums.runCreateEngine);
      expect(PhaseState.values.map((p) => p.name), ApiEnums.phaseProgressState);
    });
  });
}
