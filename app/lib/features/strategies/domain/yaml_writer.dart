// YAML text of a strategy document, read back by PyYAML (`yaml.safe_load`, YAML 1.1)
// on the backend.
//
// Block style, two-space indent, keys in document order. Short maps and lists of
// scalars are written in flow style (`{ selection: 1d, entry: 5m }`, `[NYSE, NASDAQ]`)
// like the files of `strategies/`. Strings are quoted whenever YAML 1.1 could read
// them as something else (number, boolean, null, date-time, sexagesimal…). Comments
// of the original file are not kept: the document carries none.

const _flowMaxLength = 88;
const _foldWidth = 88;

/// The document as YAML, ending with a newline.
String toYaml(Map<String, Object?> document) {
  final out = StringBuffer();
  _writeMap(out, document, 0);
  return out.toString();
}

void _writeMap(StringBuffer out, Map<String, Object?> map, int indent) {
  final pad = ' ' * indent;
  for (final e in map.entries) {
    final key = _key(e.key);
    _writeEntry(out, '$pad$key:', e.value, indent);
  }
}

/// Writes `prefix value`: inline for a scalar or a short flow collection, on the
/// following lines otherwise. [indent] is the indent of the prefix's line.
void _writeEntry(StringBuffer out, String prefix, Object? value, int indent) {
  if (value is Map<String, Object?>) {
    if (value.isEmpty) {
      out.writeln('$prefix {}');
      return;
    }
    final flow = _flow(value);
    if (flow != null && prefix.length + 1 + flow.length <= _flowMaxLength + indent) {
      out.writeln('$prefix $flow');
      return;
    }
    out.writeln(prefix);
    _writeMap(out, value, indent + 2);
    return;
  }
  if (value is List<Object?>) {
    if (value.isEmpty) {
      out.writeln('$prefix []');
      return;
    }
    final flow = _flow(value);
    if (flow != null && prefix.length + 1 + flow.length <= _flowMaxLength + indent) {
      out.writeln('$prefix $flow');
      return;
    }
    out.writeln(prefix);
    _writeList(out, value, indent + 2);
    return;
  }
  if (value is String && _isBlock(value)) {
    _writeFolded(out, prefix, value, indent + 2);
    return;
  }
  out.writeln('$prefix ${_scalar(value, flow: false)}');
}

void _writeList(StringBuffer out, List<Object?> list, int indent) {
  final pad = ' ' * indent;
  for (final item in list) {
    if (item is Map<String, Object?> && item.isNotEmpty) {
      final flow = _flow(item);
      if (flow != null && indent + 2 + flow.length <= _flowMaxLength + indent) {
        out.writeln('$pad- $flow');
        continue;
      }
      // First entry on the dash line, the others aligned under it.
      final entries = item.entries.toList();
      for (var i = 0; i < entries.length; i++) {
        final lead = i == 0 ? '$pad- ' : '$pad  ';
        _writeEntry(out, '$lead${_key(entries[i].key)}:', entries[i].value, indent + 2);
      }
    } else {
      _writeEntry(out, '$pad-', item, indent);
    }
  }
}

/// Flow form of a collection of scalars (or of short lists of scalars), or null.
String? _flow(Object? value) {
  if (value is Map<String, Object?>) {
    if (value.length > 6) return null;
    final parts = <String>[];
    for (final e in value.entries) {
      final v = e.value;
      if (v is Map || v is List || (v is String && _isBlock(v))) return null;
      parts.add('${_key(e.key)}: ${_scalar(v, flow: true)}');
    }
    return '{ ${parts.join(', ')} }';
  }
  if (value is List<Object?>) {
    final parts = <String>[];
    for (final v in value) {
      if (v is Map) return null;
      if (v is List<Object?>) {
        final inner = _flow(v);
        if (inner == null) return null;
        parts.add(inner);
      } else {
        if (v is String && _isBlock(v)) return null;
        parts.add(_scalar(v, flow: true));
      }
    }
    final text = '[${parts.join(', ')}]';
    return text.length <= _flowMaxLength ? text : null;
  }
  return null;
}

/// Long prose or text with line breaks goes into a block scalar.
bool _isBlock(String s) => s.contains('\n') || s.length > 160;

/// `>` folded scalar (`|` when the text has inner line breaks), wrapped at spaces.
void _writeFolded(StringBuffer out, String prefix, String text, int indent) {
  final pad = ' ' * indent;
  final trailing = text.endsWith('\n');
  final body = trailing ? text.substring(0, text.length - 1) : text;
  if (body.contains('\n') || body.startsWith(' ') || body.contains('  ')) {
    out.writeln('$prefix |${trailing ? '' : '-'}');
    for (final line in body.split('\n')) {
      out.writeln(line.isEmpty ? '' : '$pad$line');
    }
    return;
  }
  out.writeln('$prefix >${trailing ? '' : '-'}');
  var line = StringBuffer();
  for (final word in body.split(' ')) {
    if (line.isNotEmpty && indent + line.length + 1 + word.length > _foldWidth) {
      out.writeln('$pad$line');
      line = StringBuffer();
    }
    if (line.isNotEmpty) line.write(' ');
    line.write(word);
  }
  if (line.isNotEmpty) out.writeln('$pad$line');
}

final _plainKey = RegExp(r'^[A-Za-z_][A-Za-z0-9_]*$');

String _key(String key) => _plainKey.hasMatch(key) ? key : _quoted(key);

String _scalar(Object? v, {required bool flow}) => switch (v) {
  null => 'null',
  bool b => b ? 'true' : 'false',
  int i => '$i',
  double d => _double(d),
  String s => _needsQuotes(s, flow: flow) ? _quoted(s) : s,
  _ => _quoted(v.toString()),
};

/// YAML 1.1 floats need a dot: `1.0`, `0.001`, `1.0e-07`.
String _double(double d) {
  if (d.isNaN) return '.nan';
  if (d.isInfinite) return d > 0 ? '.inf' : '-.inf';
  if (d == d.truncateToDouble() && d.abs() < 1e15) return d.toStringAsFixed(1);
  final s = d.toString();
  if (!s.contains('e')) return s;
  final mantissa = s.split('e');
  final m = mantissa[0].contains('.') ? mantissa[0] : '${mantissa[0]}.0';
  return '${m}e${mantissa[1]}';
}

// Plain strings PyYAML would read as another type.
final _special = RegExp(
  r'^(?:~|null|Null|NULL|true|True|TRUE|false|False|FALSE|yes|Yes|YES|no|No|NO|on|On|ON'
  r'|off|Off|OFF|y|Y|n|N|\.inf|\.Inf|\.INF|-\.inf|\.nan|\.NaN|\.NAN|=|<<)$',
);
final _numberLike = RegExp(r'^[-+]?(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9_]+)(?:[eE][-+]?[0-9]+)?$');
final _baseNumber = RegExp(r'^[-+]?0(?:x[0-9a-fA-F_]+|b[01_]+|o?[0-7_]+)$');
final _sexagesimal = RegExp(r'^[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?$');
final _timestamp = RegExp(r'^[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}[Tt ]');

bool _needsQuotes(String s, {required bool flow}) {
  if (s.isEmpty || s.trim() != s) return true;
  if (_special.hasMatch(s) || _numberLike.hasMatch(s) || _baseNumber.hasMatch(s)) return true;
  if (_sexagesimal.hasMatch(s) || _timestamp.hasMatch(s)) return true;
  // A bare date (2018-01-01) stays plain: PyYAML reads a date, the schema wants one.
  const leading = '-?:,[]{}#&*!|>\'"%@`';
  if (leading.contains(s[0])) return true;
  if (s.contains(': ') || s.contains(' #') || s.endsWith(':')) return true;
  if (s.contains('\t') || s.contains('\n')) return true;
  if (flow && RegExp(r'[,\[\]{}]').hasMatch(s)) return true;
  return false;
}

String _quoted(String s) {
  final escaped = s
      .replaceAll(r'\', r'\\')
      .replaceAll('"', r'\"')
      .replaceAll('\n', r'\n')
      .replaceAll('\t', r'\t');
  return '"$escaped"';
}
