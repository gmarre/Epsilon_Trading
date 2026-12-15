import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/features/strategies/domain/guards.dart';
import 'package:noam_app/features/strategies/domain/json_schema.dart';
import 'package:noam_app/features/strategies/domain/line_diff.dart';
import 'package:noam_app/features/strategies/domain/strategy_draft.dart';
import 'package:noam_app/features/strategies/domain/yaml_writer.dart';
import 'package:yaml/yaml.dart';

Json _json(String path) => jsonDecode(File(path).readAsStringSync()) as Json;

Object? _plain(Object? node) => switch (node) {
  YamlMap m => {for (final e in m.entries) e.key.toString(): _plain(e.value)},
  YamlList l => [for (final v in l) _plain(v)],
  _ => node,
};

void main() {
  final schema = SchemaNode.root(_json('assets/fixtures/api/strategy_schema.json'));
  final noam = _json('assets/fixtures/api/strategies/noam_breakout_long.json');
  final document = noam['document']! as Json;

  test('the strategy of the repository satisfies the exported schema', () {
    expect(validate(schema, document), isEmpty);
  });

  test('the written YAML reads back as the same document', () {
    final text = toYaml(document);
    expect(_plain(loadYaml(text)), document);
    expect(text, contains('timeframes: { selection: 1d, entry: 5m, decision_step: 1m }'));
    expect(text, contains('exchanges: [NYSE, NASDAQ]'));
    expect(text, contains('from: 2018-01-01'));
  });

  test('strings YAML 1.1 would misread are quoted', () {
    final text = toYaml({
      'a': 'yes',
      'b': '12:30',
      'c': '1e5',
      'd': '- x',
      'e': 'a: b',
      'f': '',
      'g': 'C > AVGC20',
      'h': 1.0,
      'i': 0.001,
      'j': 1e-7,
    });
    expect(text, contains('a: "yes"'));
    expect(text, contains('b: "12:30"'));
    expect(text, contains('c: "1e5"'));
    expect(text, contains('d: "- x"'));
    expect(text, contains('e: "a: b"'));
    expect(text, contains('f: ""'));
    expect(text, contains('g: C > AVGC20'));
    expect(text, contains('h: 1.0'));
    expect(text, contains('i: 0.001'));
    expect(text, contains('j: 1.0e-7'));
  });

  test('schema issues are found and located', () {
    final bad = {
      ...document,
      'risk': {
        ...document['risk']! as Json,
        'sizing': {...((document['risk']! as Json)['sizing']! as Json), 'base_pct': 0, 'extra': 1},
      },
    };
    final issues = validate(schema, bad);
    expect(
      issues.map((i) => formatPath(i.path)),
      containsAll(['risk.sizing.base_pct', 'risk.sizing.extra']),
    );
  });

  test('variants are recognised by their constants', () {
    final regime = SchemaNode.of(schema.properties['regime']!.raw, schema.root);
    final sa = regime.variantOf(document['regime']);
    expect(regime.variantKey(sa!), 'noam_situational_awareness');
    expect(regime.variantKey(regime.variantOf({'enabled': false})!), false);
  });

  group('draft', () {
    test('counts modified leaves, bumps the minor version, resets', () {
      final draft = StrategyDraft(schema: schema, original: document);
      expect(draft.isModified, isFalse);
      expect(draft.targetVersion, '0.5.0');

      draft.set(['regime', 'params', 'vix_max'], 25);
      draft.set(['risk', 'sizing', 'base_pct'], 0.75);
      expect(draft.modifiedPaths.length, 2);
      expect(draft.isModifiedAt(['risk']), isTrue);
      expect(draft.modifiedCountAt(['regime']), 1);
      expect(draft.originalAt(['regime', 'params', 'vix_max']), 20);
      expect(draft.targetVersion, '0.6.0');
      expect(draft.outputYaml, contains('version: 0.6.0'));
      expect(document['regime'], isNot(same(draft.current['regime'])));
      expect(((document['regime']! as Json)['params']! as Json)['vix_max'], 20);

      final diff = diffLines(draft.originalYaml, draft.outputYaml);
      expect(diff.where((l) => l.kind == DiffKind.added).map((l) => l.text.trim()), [
        'version: 0.6.0',
        'params: { vix_max: 25, participation_min: 2, extension_max: 5 }',
        'base_pct: 0.75',
      ]);

      draft.reset();
      expect(draft.isModified, isFalse);
    });

    test('guard rails: overlapping periods and trial budget', () {
      final draft = StrategyDraft(schema: schema, original: document)
        ..set(['research', 'periods', 'test', 'from'], '2022-06-01');
      final checks = strategyGuards(draft.output, issues: draft.issues, trialsUsed: 3);
      expect(
        checks.map((c) => c.text),
        contains(
          'Les périodes doivent se suivre sans se chevaucher : entraînement, test, validation',
        ),
      );
      expect(checks.map((c) => c.text), contains('Essais restants avant la limite : 17 sur 20'));
    });
  });
}
