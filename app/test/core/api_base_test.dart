import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:noam_app/core/api/api_base.dart';
import 'package:noam_app/core/api/http_noam_api.dart';
import 'package:noam_app/core/api/noam_api.dart';

void main() {
  final page = Uri.parse('http://noam-vps:8080/#/labo/revue?date=2019-09-24');

  group('the address of the API', () {
    test('the default stays the local API, whatever the page', () {
      expect(apiBaseUrlSetting, 'http://127.0.0.1:8000');
      expect(resolveApiBase(apiBaseUrlSetting, page), Uri.parse('http://127.0.0.1:8000'));
    });

    test('a relative address is taken on the origin of the page', () {
      expect(resolveApiBase('/api', page), Uri.parse('http://noam-vps:8080/api'));
      expect(resolveApiBase('/api/', page), Uri.parse('http://noam-vps:8080/api'));
      expect(
        resolveApiBase('/api', Uri.parse('https://noam-vps.tail1234.ts.net/runs?x=1#/verdict')),
        Uri.parse('https://noam-vps.tail1234.ts.net/api'),
      );
    });

    test('an absolute address is kept', () {
      expect(
        resolveApiBase('http://noam-vps:8080/api', page),
        Uri.parse('http://noam-vps:8080/api'),
      );
    });

    test('the sockets follow the page: ws over http, wss over https', () {
      expect(
        socketUri(Uri.parse('http://noam-vps:8080/api'), '/ws/jobs/7'),
        Uri.parse('ws://noam-vps:8080/api/ws/jobs/7'),
      );
      expect(
        socketUri(Uri.parse('https://noam-vps.tail1234.ts.net/api'), '/ws/jobs/7'),
        Uri.parse('wss://noam-vps.tail1234.ts.net/api/ws/jobs/7'),
      );
      expect(
        socketUri(Uri.parse('http://127.0.0.1:8000'), '/ws/jobs/7'),
        Uri.parse('ws://127.0.0.1:8000/ws/jobs/7'),
      );
    });
  });

  group('behind the /api prefix', () {
    final base = resolveApiBase('/api', Uri.parse('https://noam-vps.tail1234.ts.net/#/runs'));

    test('requests and the job socket keep the prefix', () async {
      final seen = <Uri>[];
      Uri? socket;
      final api = HttpNoamApi(
        base,
        client: MockClient((request) async {
          seen.add(request.url);
          return http.Response.bytes(
            utf8.encode(jsonEncode({'items': <Object?>[]})),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
        connect: (uri) {
          socket = uri;
          throw StateError('no socket in tests');
        },
      );
      expect(await api.listRuns(), isEmpty);
      expect(seen.single, Uri.parse('https://noam-vps.tail1234.ts.net/api/runs'));
      await expectLater(api.watchJob('job 7').toList(), throwsStateError);
      expect(socket, Uri.parse('wss://noam-vps.tail1234.ts.net/api/ws/jobs/job%207'));
      expect(api.sourceLabel, 'API · noam-vps.tail1234.ts.net/api');
    });

    test('an unreachable remote API does not ask to launch noam serve', () async {
      final api = HttpNoamApi(
        base,
        client: MockClient((_) async => throw http.ClientException('connexion refusée')),
      );
      await expectLater(
        api.listRuns(),
        throwsA(isA<NoamApiException>().having((e) => e.message, 'message', contains('Tailscale'))),
      );
    });
  });
}
