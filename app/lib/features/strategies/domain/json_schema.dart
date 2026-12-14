// Reading and checking of the JSON Schema exported by `noam strategy schema`.
//
// Only the keywords Pydantic v2 emits for the strategy format are handled: $ref to
// $defs, type, const, enum, default, anyOf (nullable fields), oneOf with or without a
// discriminator, properties / required / additionalProperties / patternProperties /
// propertyNames, items / prefixItems, the numeric and length bounds, pattern and
// format date. The server (`POST /strategies/validate`, P1-14) stays the authority:
// it also applies the model validators the schema cannot express.

import '../../../core/api/models.dart' show Json;

export '../../../core/api/models.dart' show Json;

/// A path in a document: map keys (String) and list indexes (int).
typedef JsonPath = List<Object>;

/// `funnel.stages[1].all[0].when`.
String formatPath(JsonPath path) {
  final b = StringBuffer();
  for (final p in path) {
    if (p is int) {
      b.write('[$p]');
    } else {
      if (b.isNotEmpty) b.write('.');
      b.write(p);
    }
  }
  return b.toString();
}

/// A node of the schema, its `$ref` resolved against the root.
class SchemaNode {
  SchemaNode._(this.raw, this.root, this.defName);

  /// The node of [root] itself (the whole document).
  factory SchemaNode.root(Json root) => SchemaNode._(root, root, null);

  /// [raw] resolved: a `{"$ref": "#/$defs/X"}` becomes the definition X.
  factory SchemaNode.of(Object? raw, Json root) {
    var node = raw is Map<String, Object?> ? raw : const <String, Object?>{};
    String? defName;
    for (var guard = 0; node[r'$ref'] is String && guard < 32; guard++) {
      final ref = node[r'$ref']! as String;
      defName = ref.split('/').last;
      final defs = root[r'$defs'] as Json? ?? const {};
      node = defs[defName] as Json? ?? const {};
    }
    return SchemaNode._(node, root, defName);
  }

  final Json raw;
  final Json root;

  // Nodes are equal when they read the same part of the schema.
  @override
  bool operator ==(Object other) => other is SchemaNode && identical(other.raw, raw);

  @override
  int get hashCode => identityHashCode(raw);

  /// Name of the `$defs` entry this node comes from (`Sizing`), if any.
  final String? defName;

  SchemaNode _child(Object? raw) => SchemaNode.of(raw, root);

  String? get type => raw['type'] as String?;
  String? get title => raw['title'] as String?;
  String? get description => raw['description'] as String?;
  String? get format => raw['format'] as String?;
  String? get pattern => raw['pattern'] as String?;

  bool get hasConst => raw.containsKey('const');
  Object? get constValue => raw['const'];
  bool get hasDefault => raw.containsKey('default');
  Object? get defaultValue => raw['default'];
  List<Object?>? get enumValues => raw['enum'] as List<Object?>?;

  num? get minimum => raw['minimum'] as num?;
  num? get maximum => raw['maximum'] as num?;
  num? get exclusiveMinimum => raw['exclusiveMinimum'] as num?;
  num? get exclusiveMaximum => raw['exclusiveMaximum'] as num?;
  int? get minLength => raw['minLength'] as int?;
  int? get minItems => raw['minItems'] as int?;
  int? get maxItems => raw['maxItems'] as int?;
  int? get minProperties => raw['minProperties'] as int?;

  bool get isObject => type == 'object' || raw.containsKey('properties');
  bool get isArray => type == 'array';
  bool get isNumber => type == 'number' || type == 'integer';
  bool get isInteger => type == 'integer';
  bool get isBoolean => type == 'boolean';
  bool get isString => type == 'string';

  /// Properties in the schema's order.
  Map<String, SchemaNode> get properties => {
    for (final e in ((raw['properties'] as Json?) ?? const {}).entries) e.key: _child(e.value),
  };

  Set<String> get required => {
    for (final r in (raw['required'] as List<Object?>?) ?? []) r! as String,
  };

  /// Schema of the values of a map with free keys (`additionalProperties` as a schema,
  /// or the single `patternProperties` entry); null when keys are fixed.
  SchemaNode? get mapValues {
    final additional = raw['additionalProperties'];
    if (additional is Map<String, Object?>) return _child(additional);
    final patterns = raw['patternProperties'] as Json?;
    if (patterns != null && patterns.isNotEmpty) return _child(patterns.values.first);
    return null;
  }

  /// Pattern of the free keys (`patternProperties`), if any.
  String? get keyPattern => (raw['patternProperties'] as Json?)?.keys.firstOrNull;

  /// Allowed free keys (`propertyNames.enum`), if listed.
  List<String>? get keyEnum =>
      ((raw['propertyNames'] as Json?)?['enum'] as List<Object?>?)?.cast<String>();

  /// `additionalProperties: true`: unknown keys allowed, without a schema.
  bool get allowsAnyKey => raw['additionalProperties'] == true;

  /// `additionalProperties: false`.
  bool get closed => raw['additionalProperties'] == false;

  SchemaNode? get items => raw['items'] == null ? null : _child(raw['items']);
  List<SchemaNode>? get prefixItems => (raw['prefixItems'] as List<Object?>?)?.map(_child).toList();

  /// The alternatives of `anyOf` other than `null`.
  List<SchemaNode> get _anyOfNonNull => [
    for (final a in (raw['anyOf'] as List<Object?>?) ?? const [])
      if ((a as Json)['type'] != 'null') _child(a),
  ];

  /// `anyOf: [X, {type: null}]`: the field may be null.
  bool get isNullable =>
      ((raw['anyOf'] as List<Object?>?) ?? const []).any((a) => (a as Json)['type'] == 'null');

  /// The schema to edit a value with: X for a nullable `anyOf [X, null]`, this node
  /// otherwise. A multi-type `anyOf` (free parameters) returns this node.
  SchemaNode get editable {
    final options = _anyOfNonNull;
    if (options.length != 1) return this;
    final x = options.single;
    // Keep the outer default (`default: null` of an optional field).
    return x;
  }

  /// Types allowed by a multi-type `anyOf` (`number`, `string`, `array`…).
  List<String> get anyOfTypes => [for (final a in _anyOfNonNull) a.type ?? 'object'];

  /// The variants of a `oneOf`, resolved.
  List<SchemaNode> get variants => [
    for (final v in (raw['oneOf'] as List<Object?>?) ?? const []) _child(v),
  ];

  bool get isUnion => raw.containsKey('oneOf');

  /// Property that tells the variants apart (`type`, `kind`, `model`, `enabled`).
  String? get discriminator {
    final d = raw['discriminator'] as Json?;
    if (d != null) return d['propertyName'] as String?;
    for (final key in const ['type', 'kind', 'model', 'enabled']) {
      if (variants.every((v) => v.properties[key]?.hasConst ?? false)) return key;
    }
    for (final key in const ['type', 'kind', 'model']) {
      if (variants.any((v) => v.properties[key]?.hasConst ?? false)) return key;
    }
    return null;
  }

  /// The variant [value] belongs to: every constant property it has must match, and
  /// a missing constant property must not be required.
  SchemaNode? variantOf(Object? value) {
    if (value is! Map<String, Object?>) return null;
    SchemaNode? best;
    var bestScore = -1;
    for (final v in variants) {
      var score = 0;
      var ok = true;
      for (final e in v.properties.entries) {
        if (!e.value.hasConst) continue;
        if (value.containsKey(e.key)) {
          if (value[e.key] != e.value.constValue) ok = false;
          score++;
        } else if (v.required.contains(e.key)) {
          ok = false;
        }
      }
      if (ok && score > bestScore) {
        best = v;
        bestScore = score;
      }
    }
    return best;
  }

  /// The constant that names a variant (`opening_range_breakout`, `false` for a
  /// disabled block).
  Object? variantKey(SchemaNode variant) {
    final d = discriminator;
    if (d != null && (variant.properties[d]?.hasConst ?? false)) {
      // `enabled` alone tells a disabled block apart; the other variants have a type.
      if (d == 'enabled' && variant.properties[d]!.constValue == true) {
        for (final key in const ['type', 'kind', 'model']) {
          final p = variant.properties[key];
          if (p != null && p.hasConst) return p.constValue;
        }
      }
      return variant.properties[d]!.constValue;
    }
    for (final key in const ['type', 'kind', 'model', 'enabled']) {
      final p = variant.properties[key];
      if (p != null && p.hasConst) return p.constValue;
    }
    return variant.defName;
  }

  /// A minimal valid-looking value: constants, defaults, required members.
  Object? skeleton() {
    if (hasConst) return constValue;
    if (hasDefault && defaultValue != null) return _copy(defaultValue);
    if (isNullable) return null;
    if (isUnion) return variants.first.skeleton();
    if (isObject) {
      final out = <String, Object?>{};
      final req = required;
      for (final e in properties.entries) {
        if (req.contains(e.key) || e.value.hasConst) out[e.key] = e.value.skeleton();
      }
      return out;
    }
    if (isArray) {
      final prefix = prefixItems;
      if (prefix != null) return [for (final p in prefix) p.skeleton()];
      return <Object?>[];
    }
    if (enumValues case final values? when values.isNotEmpty) return values.first;
    return switch (type) {
      'string' => '',
      'integer' => minimum ?? 0,
      'number' => minimum ?? 0,
      'boolean' => false,
      _ => null,
    };
  }
}

Object? _copy(Object? v) => switch (v) {
  Map<String, Object?> m => {for (final e in m.entries) e.key: _copy(e.value)},
  List<Object?> l => [for (final x in l) _copy(x)],
  _ => v,
};

/// A problem found in a document.
class SchemaIssue {
  const SchemaIssue(this.path, this.message);

  final JsonPath path;
  final String message;

  @override
  String toString() => '${formatPath(path)} : $message';
}

final _isoDate = RegExp(r'^\d{4}-\d{2}-\d{2}$');

/// Checks [value] against [node]; issues in French, in document order.
List<SchemaIssue> validate(SchemaNode node, Object? value, [JsonPath path = const []]) {
  final out = <SchemaIssue>[];
  _validate(node, value, path, out);
  return out;
}

void _validate(SchemaNode node, Object? value, JsonPath path, List<SchemaIssue> out) {
  void issue(String message) => out.add(SchemaIssue(path, message));

  if (node.raw.containsKey('anyOf')) {
    if (value == null) {
      if (!node.isNullable) issue('valeur requise');
      return;
    }
    final options = node._anyOfNonNull;
    for (final o in options) {
      final probe = <SchemaIssue>[];
      _validate(o, value, path, probe);
      if (probe.isEmpty) return;
      if (options.length == 1) {
        out.addAll(probe);
        return;
      }
    }
    issue('type de valeur non accepté');
    return;
  }
  if (node.isUnion) {
    final variant = node.variantOf(value);
    if (variant == null) {
      issue('variante inconnue');
      return;
    }
    _validate(variant, value, path, out);
    return;
  }
  if (node.hasConst && value != node.constValue) {
    issue('doit valoir ${node.constValue}');
    return;
  }
  if (node.enumValues case final values? when !values.contains(value)) {
    issue('valeur hors liste : ${values.join(', ')}');
    return;
  }
  switch (node.type) {
    case 'string':
      if (value is! String) return issue('texte attendu');
      if (node.minLength case final m? when value.length < m) {
        issue(m == 1 ? 'ne doit pas être vide' : 'au moins $m caractères');
      }
      if (node.pattern case final p? when !RegExp(p).hasMatch(value)) {
        issue('format invalide ($p)');
      }
      if (node.format == 'date' && !_validDate(value)) issue('date invalide (AAAA-MM-JJ)');
    case 'integer' || 'number':
      if (value is! num) return issue('nombre attendu');
      if (node.isInteger && value != value.roundToDouble()) issue('nombre entier attendu');
      if (node.minimum case final m? when value < m) issue('doit être ≥ $m');
      if (node.maximum case final m? when value > m) issue('doit être ≤ $m');
      if (node.exclusiveMinimum case final m? when value <= m) issue('doit être > $m');
      if (node.exclusiveMaximum case final m? when value >= m) issue('doit être < $m');
    case 'boolean':
      if (value is! bool) issue('vrai ou faux attendu');
    case 'array':
      if (value is! List<Object?>) return issue('liste attendue');
      if (node.minItems case final m? when value.length < m) {
        issue(m == 1 ? 'au moins un élément' : 'au moins $m éléments');
      }
      if (node.maxItems case final m? when value.length > m) issue('au plus $m éléments');
      final prefix = node.prefixItems;
      for (var i = 0; i < value.length; i++) {
        final schema = prefix != null && i < prefix.length ? prefix[i] : node.items;
        if (schema != null) _validate(schema, value[i], [...path, i], out);
      }
    case 'object' || null when node.isObject || node.type == 'object':
      if (value is! Map<String, Object?>) return issue('bloc attendu');
      final props = node.properties;
      for (final key in node.required) {
        if (!value.containsKey(key)) out.add(SchemaIssue([...path, key], 'champ requis'));
      }
      if (node.minProperties case final m? when value.length < m) {
        issue(m == 1 ? 'au moins une entrée' : 'au moins $m entrées');
      }
      final free = node.mapValues;
      final keyPattern = node.keyPattern;
      final keyEnum = node.keyEnum;
      for (final e in value.entries) {
        final p = props[e.key];
        if (p != null) {
          _validate(p, e.value, [...path, e.key], out);
        } else if (free != null) {
          if (keyPattern != null && !RegExp(keyPattern).hasMatch(e.key)) {
            out.add(SchemaIssue([...path, e.key], 'nom de clé invalide ($keyPattern)'));
          }
          if (keyEnum != null && !keyEnum.contains(e.key)) {
            out.add(SchemaIssue([...path, e.key], 'clé hors liste : ${keyEnum.join(', ')}'));
          }
          _validate(free, e.value, [...path, e.key], out);
        } else if (node.closed) {
          out.add(SchemaIssue([...path, e.key], 'champ inconnu'));
        }
      }
    default:
      break;
  }
}

bool _validDate(String s) {
  if (!_isoDate.hasMatch(s)) return false;
  final d = DateTime.tryParse('${s}T00:00:00Z');
  return d != null && d.toIso8601String().startsWith(s);
}
