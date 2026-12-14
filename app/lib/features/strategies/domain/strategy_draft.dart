import 'package:material_ui/material_ui.dart' show ChangeNotifier;

import 'json_schema.dart';
import 'yaml_writer.dart';

/// Settings of a strategy being edited: the document as loaded and as modified.
///
/// Edits are copy-on-write: [original] is never changed. Modified parameters are
/// the leaves that differ between the two documents.
class StrategyDraft extends ChangeNotifier {
  StrategyDraft({required this.schema, required Json original})
    : original = original,
      _current = original;

  final SchemaNode schema;
  final Json original;
  Json _current;

  Json get current => _current;

  List<JsonPath>? _modified;
  List<SchemaIssue>? _issues;

  /// Paths of the leaves that differ from the original.
  List<JsonPath> get modifiedPaths => _modified ??= [..._diffPaths(original, _current, const [])];

  bool get isModified => modifiedPaths.isNotEmpty;

  /// [path] or something under it was modified.
  bool isModifiedAt(JsonPath path) => modifiedPaths.any((p) => _startsWith(p, path));

  /// Number of modified parameters under [path].
  int modifiedCountAt(JsonPath path) => modifiedPaths.where((p) => _startsWith(p, path)).length;

  Object? valueAt(JsonPath path) => _get(_current, path);
  Object? originalAt(JsonPath path) => _get(original, path);
  bool existsAt(JsonPath path) => _exists(_current, path);
  bool existedAt(JsonPath path) => _exists(original, path);

  void set(JsonPath path, Object? value) {
    _current = _set(_current, path, value) as Json;
    _changed();
  }

  /// Removes a map entry or a list item.
  void remove(JsonPath path) {
    _current = _remove(_current, path) as Json;
    _changed();
  }

  void reset() {
    _current = original;
    _changed();
  }

  void _changed() {
    _modified = null;
    _issues = null;
    notifyListeners();
  }

  /// Version of the original (`meta.version`).
  String get originalVersion => (_get(original, const ['meta', 'version']) as String?) ?? '';

  /// Version to save under: the next minor version once something changed, unless
  /// the version itself was edited.
  String get targetVersion {
    final edited = _get(_current, const ['meta', 'version']) as String? ?? '';
    if (!isModified || edited != originalVersion) return edited;
    return nextMinor(originalVersion);
  }

  /// The document to write: [current] with [targetVersion].
  Json get output {
    final v = targetVersion;
    if (v == (_get(_current, const ['meta', 'version']) as String?)) return _current;
    return _set(_current, const ['meta', 'version'], v) as Json;
  }

  String get originalYaml => toYaml(original);
  String get outputYaml => toYaml(output);

  /// Schema issues of the document as it would be written.
  List<SchemaIssue> get issues => _issues ??= validate(schema, output);

  /// Issues at [path] itself.
  List<SchemaIssue> issuesAt(JsonPath path) => [
    for (final i in issues)
      if (_samePath(i.path, path)) i,
  ];
}

/// `0.1.0` → `0.2.0`; anything else is returned as is.
String nextMinor(String version) {
  final m = RegExp(r'^(\d+)\.(\d+)\.(\d+)$').firstMatch(version);
  if (m == null) return version;
  return '${m[1]}.${int.parse(m[2]!) + 1}.0';
}

bool _startsWith(JsonPath path, JsonPath prefix) {
  if (path.length < prefix.length) return false;
  for (var i = 0; i < prefix.length; i++) {
    if (path[i] != prefix[i]) return false;
  }
  return true;
}

bool _samePath(JsonPath a, JsonPath b) => a.length == b.length && _startsWith(a, b);

Iterable<JsonPath> _diffPaths(Object? a, Object? b, JsonPath path) sync* {
  if (identical(a, b)) return;
  if (a is Map<String, Object?> && b is Map<String, Object?>) {
    for (final k in {...a.keys, ...b.keys}) {
      if (!a.containsKey(k) || !b.containsKey(k)) {
        yield [...path, k];
      } else {
        yield* _diffPaths(a[k], b[k], [...path, k]);
      }
    }
    return;
  }
  if (a is List<Object?> && b is List<Object?>) {
    final n = a.length > b.length ? a.length : b.length;
    for (var i = 0; i < n; i++) {
      if (i >= a.length || i >= b.length) {
        yield [...path, i];
      } else {
        yield* _diffPaths(a[i], b[i], [...path, i]);
      }
    }
    return;
  }
  if (a != b) yield path;
}

Object? _get(Object? node, JsonPath path) {
  var n = node;
  for (final p in path) {
    if (p is String && n is Map<String, Object?>) {
      n = n[p];
    } else if (p is int && n is List<Object?> && p < n.length) {
      n = n[p];
    } else {
      return null;
    }
  }
  return n;
}

bool _exists(Object? node, JsonPath path) {
  var n = node;
  for (final p in path) {
    if (p is String && n is Map<String, Object?> && n.containsKey(p)) {
      n = n[p];
    } else if (p is int && n is List<Object?> && p < n.length) {
      n = n[p];
    } else {
      return false;
    }
  }
  return true;
}

Object? _set(Object? node, JsonPath path, Object? value) {
  if (path.isEmpty) return value;
  final head = path.first;
  final rest = path.sublist(1);
  if (head is String) {
    final map = node is Map<String, Object?> ? node : const <String, Object?>{};
    return {...map, head: _set(map[head], rest, value)};
  }
  final i = head as int;
  final list = [...(node as List<Object?>? ?? const [])];
  if (i == list.length) {
    list.add(_set(null, rest, value));
  } else {
    list[i] = _set(list[i], rest, value);
  }
  return list;
}

Object? _remove(Object? node, JsonPath path) {
  if (path.isEmpty) return node;
  final head = path.first;
  if (path.length == 1) {
    if (head is String && node is Map<String, Object?>) return {...node}..remove(head);
    if (head is int && node is List<Object?>) return [...node]..removeAt(head);
    return node;
  }
  final rest = path.sublist(1);
  if (head is String && node is Map<String, Object?>) {
    return {...node, head: _remove(node[head], rest)};
  }
  if (head is int && node is List<Object?>) {
    return [...node]..[head] = _remove(node[head], rest);
  }
  return node;
}
