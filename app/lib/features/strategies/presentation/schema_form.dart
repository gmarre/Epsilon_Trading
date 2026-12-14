import 'package:material_ui/material_ui.dart';

import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../domain/json_schema.dart';
import '../domain/labels.dart';
import '../domain/strategy_draft.dart';

/// Gives the draft to the form fields below it; they rebuild when it changes.
class DraftScope extends InheritedNotifier<StrategyDraft> {
  const DraftScope({super.key, required StrategyDraft draft, required super.child})
    : super(notifier: draft);

  static StrategyDraft of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<DraftScope>()!.notifier!;
}

/// A value as shown to a reader: French numbers and dates, labels of enum values.
String formatValue(Object? v) => switch (v) {
  null => '—',
  bool b => b ? 'oui' : 'non',
  num n => Fr.compact(n),
  String s when RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(s) => Fr.date(DateTime.parse(s)),
  String s => valueLabel(s),
  List<Object?> l => l.map(formatValue).join(', '),
  Map<String, Object?> m => '${m.length} entrées',
  _ => '$v',
};

/// Short description of a block for a folded section: its first values.
String summarize(Object? value, {int max = 4}) {
  if (value is! Map<String, Object?>) return formatValue(value);
  final parts = <String>[];
  for (final e in value.entries) {
    if (parts.length >= max) break;
    final v = e.value;
    if (e.key == 'schema_version' || e.key == 'hypothesis' || e.key == 'notes') continue;
    if (v is List<Object?>) {
      if (v.isNotEmpty && v.first is! Map) {
        parts.add('${keyLabel(e.key)} : ${formatValue(v)}');
      } else {
        parts.add('${keyLabel(e.key)} : ${v.length}');
      }
    } else if (v is Map<String, Object?>) {
      final inner = summarize(v, max: 2);
      if (inner.isNotEmpty) parts.add(inner);
    } else if (v is String && v.length > 40) {
      continue;
    } else {
      parts.add(e.key == 'type' ? valueLabel(v) : '${keyLabel(e.key)} : ${formatValue(v)}');
    }
  }
  return parts.join(' · ');
}

/// Editor of the value at [path], generated from its [node] of the schema.
class SchemaEditor extends StatelessWidget {
  const SchemaEditor({
    super.key,
    required this.node,
    required this.path,
    required this.name,
    this.isRequired = true,
  });

  final SchemaNode node;
  final JsonPath path;

  /// Key of the value in its parent (labels, units, expressions).
  final String name;
  final bool isRequired;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final value = draft.valueAt(path);
    final n = node;

    if (n.isUnion) return _UnionEditor(node: n, path: path, name: name);
    // Free parameters (`params` of the SA block): the type follows the value.
    if (n.anyOfTypes.length > 1) {
      final kind = switch (value) {
        bool _ => 'boolean',
        num _ => 'number',
        List<Object?> _ => 'array',
        _ => 'string',
      };
      final inferred = SchemaNode.of({
        'type': kind,
        if (kind == 'array') 'items': {'type': 'string'},
      }, n.root);
      return SchemaEditor(node: inferred, path: path, name: name, isRequired: isRequired);
    }
    final e = n.editable;
    final nullable = n.isNullable;
    if (e.isUnion || (e.isObject && e.properties.isNotEmpty) || e.mapValues != null) {
      if (value == null) return const SizedBox.shrink();
      if (e.isUnion) return _UnionEditor(node: e, path: path, name: name);
      if (e.properties.isEmpty && e.mapValues != null) {
        return _MapEditor(node: e, path: path, name: name);
      }
      return ObjectEditor(node: e, path: path);
    }
    if (e.isArray) {
      final items = e.items;
      if (items != null && items.enumValues != null) {
        return _EnumChips(node: e, path: path, name: name);
      }
      if (items != null && items.prefixItems != null) {
        return _TupleList(node: e, path: path, name: name);
      }
      if (items != null && (items.isObject || items.isUnion)) {
        return _ObjectList(node: e, path: path, name: name);
      }
      return _ScalarField(
        node: e,
        path: path,
        name: name,
        isRequired: isRequired && !nullable,
        kind: _Kind.stringList,
      );
    }
    if (e.hasConst) return _ConstField(path: path, name: name, value: e.constValue);
    if (e.enumValues != null) {
      return _EnumField(node: e, path: path, name: name, nullable: nullable || !isRequired);
    }
    if (e.isBoolean) return _BoolField(path: path, name: name);
    final kind = switch (e) {
      SchemaNode(isNumber: true) => _Kind.number,
      SchemaNode(format: 'date') => _Kind.date,
      _ when isExpressionKey(name) => _Kind.expression,
      _ => _Kind.text,
    };
    return _ScalarField(
      node: e,
      path: path,
      name: name,
      isRequired: isRequired && !nullable,
      kind: kind,
      defaultValue: n.hasDefault ? n.defaultValue : null,
    );
  }
}

/// The members of an object: short fields side by side, blocks below them,
/// optional members that are not set behind « + » chips.
class ObjectEditor extends StatelessWidget {
  const ObjectEditor({super.key, required this.node, required this.path, this.skip = const {}});

  final SchemaNode node;
  final JsonPath path;

  /// Members not to show (the discriminator of a variant, shown above).
  final Set<String> skip;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final c = context.noam;
    final value = draft.valueAt(path);
    final map = value is Map<String, Object?> ? value : const <String, Object?>{};
    final required = node.required;
    final short = <Widget>[];
    final blocks = <Widget>[];
    final absent = <MapEntry<String, SchemaNode>>[];

    for (final e in node.properties.entries) {
      if (skip.contains(e.key)) continue;
      final p = e.value;
      final isReq = required.contains(e.key);
      final present = map.containsKey(e.key) && map[e.key] != null;
      final complex = _isBlock(p, e.key);
      if (complex && !present) {
        if (!isReq || map[e.key] == null) absent.add(e);
        continue;
      }
      final editor = SchemaEditor(node: p, path: [...path, e.key], name: e.key, isRequired: isReq);
      if (complex) {
        blocks.add(
          _Block(
            label: keyLabel(e.key),
            yamlKey: e.key,
            path: [...path, e.key],
            onRemove: isReq ? null : () => draft.remove([...path, e.key]),
            child: editor,
          ),
        );
      } else {
        short.add(editor);
      }
    }
    // Keys allowed without a schema (account rules): shown, not edited here.
    if (node.allowsAnyKey) {
      for (final e in map.entries) {
        if (node.properties.containsKey(e.key)) continue;
        blocks.add(
          _Block(
            label: e.key,
            yamlKey: e.key,
            path: [...path, e.key],
            child: Text('${e.value}', style: context.mono.copyWith(fontSize: 12, color: c.muted)),
          ),
        );
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        if (short.isNotEmpty) _FieldGrid(children: short),
        ...blocks,
        if (absent.isNotEmpty)
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text('Facultatif :', style: TextStyle(fontSize: 12, color: c.muted)),
              for (final e in absent)
                ActionChip(
                  avatar: const Icon(Icons.add, size: 16),
                  label: Text(keyLabel(e.key)),
                  tooltip: 'Ajouter ${e.key}',
                  onPressed: () => draft.set([...path, e.key], _initial(e.value)),
                ),
            ],
          ),
      ],
    );
  }

  /// A starting value for an optional block: its default, else a skeleton.
  static Object? _initial(SchemaNode p) {
    final e = p.editable;
    final s = e.skeleton();
    if (s != null) return s;
    if (e.isArray) return <Object?>[];
    if (e.isObject || e.mapValues != null) return <String, Object?>{};
    return null;
  }
}

/// Fields taking a full line: blocks, lists, maps, expressions and long texts.
bool _isBlock(SchemaNode p, String name) {
  final e = p.editable;
  if (p.anyOfTypes.length > 1) return false;
  if (e.isUnion || e.isObject || e.mapValues != null) return true;
  if (e.isArray) {
    final items = e.items;
    return items != null && (items.isObject || items.isUnion || items.prefixItems != null);
  }
  return false;
}

/// Short fields side by side, about 260 px each.
class _FieldGrid extends StatelessWidget {
  const _FieldGrid({required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        const gap = 14.0;
        final cols = ((constraints.maxWidth + gap) / (250 + gap)).floor().clamp(1, 4);
        final width = (constraints.maxWidth - gap * (cols - 1)) / cols;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: [
            for (final child in children)
              SizedBox(width: _wide(child) ? constraints.maxWidth : width, child: child),
          ],
        );
      },
    );
  }

  /// Expressions, long texts and lists of words take the whole line.
  static bool _wide(Widget w) =>
      w is _ScalarField &&
      (w.kind == _Kind.expression || w.kind == _Kind.stringList || w.kind == _Kind.longText);
}

/// A titled sub-block, with its YAML key and a way to remove it when optional.
class _Block extends StatelessWidget {
  const _Block({
    required this.label,
    required this.yamlKey,
    required this.path,
    required this.child,
    this.onRemove,
  });

  final String label;
  final String yamlKey;
  final JsonPath path;
  final Widget child;
  final VoidCallback? onRemove;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final modified = draft.modifiedCountAt(path);
    return Container(
      padding: const EdgeInsets.only(left: 12),
      decoration: BoxDecoration(
        border: Border(left: BorderSide(color: modified > 0 ? c.accent : c.line, width: 2)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          _Heading(label: label, yamlKey: yamlKey, modified: modified, onRemove: onRemove),
          child,
          for (final i in draft.issuesAt(path)) _IssueText(i.message),
        ],
      ),
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading({required this.label, required this.yamlKey, this.modified = 0, this.onRemove});

  final String label;
  final String yamlKey;
  final int modified;
  final VoidCallback? onRemove;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Row(
      spacing: 8,
      children: [
        Flexible(
          child: Text(
            label,
            style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
            overflow: TextOverflow.ellipsis,
          ),
        ),
        Text(yamlKey, style: context.mono.copyWith(fontSize: 11, color: c.muted)),
        if (modified > 0) ModifiedTag(count: modified),
        const Spacer(),
        if (onRemove != null)
          IconButton(
            tooltip: 'Retirer $yamlKey',
            iconSize: 18,
            constraints: const BoxConstraints.tightFor(width: 36, height: 36),
            style: IconButton.styleFrom(minimumSize: const Size.square(36)),
            onPressed: onRemove,
            icon: const Icon(Icons.close),
          ),
      ],
    );
  }
}

/// « modifié » (or « 3 modifiés ») in the accent colour.
class ModifiedTag extends StatelessWidget {
  const ModifiedTag({super.key, this.count = 1});

  final int count;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Text(
      count <= 1 ? 'modifié' : '$count modifiés',
      style: TextStyle(fontSize: 11, color: c.accent, fontWeight: FontWeight.w600),
    );
  }
}

class _IssueText extends StatelessWidget {
  const _IssueText(this.message);

  final String message;

  @override
  Widget build(BuildContext context) =>
      Text(message, style: TextStyle(fontSize: 12, color: context.noam.loss));
}

/// Label, the input, then « était : … » when modified and the schema's complaints.
class _FieldFrame extends StatelessWidget {
  const _FieldFrame({required this.path, required this.name, required this.input, this.error});

  final JsonPath path;
  final String name;
  final Widget input;

  /// A local error (text that does not parse), shown before the schema's issues.
  final String? error;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final modified = draft.isModifiedAt(path);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 4,
      children: [
        Row(
          spacing: 6,
          children: [
            Flexible(
              child: Tooltip(
                message: formatPath(path),
                child: Text(
                  keyLabel(name),
                  style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
            if (modified) const ModifiedTag(),
          ],
        ),
        input,
        if (modified)
          Text(
            draft.existedAt(path)
                ? 'était : ${formatValue(draft.originalAt(path))}'
                : 'était : absent',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        if (error != null) _IssueText(error!),
        if (error == null)
          for (final i in draft.issuesAt(path)) _IssueText(i.message),
      ],
    );
  }
}

/// Input decoration of a field: accent border once modified (design system §5).
InputDecoration _decoration(
  BuildContext context, {
  required bool modified,
  String? suffix,
  String? hint,
}) {
  final c = context.noam;
  final border = OutlineInputBorder(
    borderRadius: NoamTokens.borderRadius,
    borderSide: BorderSide(color: modified ? c.accent : c.line),
  );
  return InputDecoration(
    enabledBorder: border,
    border: border,
    suffixText: suffix,
    suffixStyle: TextStyle(fontSize: 12, color: c.muted),
    hintText: hint,
  );
}

enum _Kind { number, text, longText, expression, date, stringList }

/// Number, text, expression, date or list of words, typed in a text field.
class _ScalarField extends StatefulWidget {
  const _ScalarField({
    required this.node,
    required this.path,
    required this.name,
    required this.isRequired,
    required this.kind,
    this.defaultValue,
  });

  final SchemaNode node;
  final JsonPath path;
  final String name;
  final bool isRequired;
  final _Kind kind;
  final Object? defaultValue;

  @override
  State<_ScalarField> createState() => _ScalarFieldState();
}

class _ScalarFieldState extends State<_ScalarField> {
  final _controller = TextEditingController();
  String? _error;

  /// The value the text shows; the text is rewritten only when the draft moves away
  /// from it (reset, another field), never while typing.
  Object? _shown = _unset;
  static const _unset = Object();

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final value = DraftScope.of(context).valueAt(widget.path);
    if (_shown == _unset || !_same(value, _shown)) {
      _shown = value;
      _error = null;
      _controller.text = _format(value);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  String _format(Object? v) {
    if (v == null) return '';
    return switch (widget.kind) {
      _Kind.number => v is num ? Fr.compact(v) : '$v',
      _Kind.date =>
        v is String && RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(v)
            ? Fr.date(DateTime.parse(v))
            : '$v',
      _Kind.stringList => v is List ? v.join(', ') : '$v',
      _ => '$v',
    };
  }

  /// The typed text as a value, or a French error message.
  (Object?, String?) _parse(String text) {
    final t = text.trim();
    if (t.isEmpty) return (null, null);
    switch (widget.kind) {
      case _Kind.number:
        final cleaned = t
            .replaceAll(RegExp(r'[\s  ]'), '')
            .replaceAll(',', '.')
            .replaceAll(Fr.minus, '-');
        if (widget.node.isInteger) {
          final i = int.tryParse(cleaned);
          return i == null ? (null, 'nombre entier attendu') : (i, null);
        }
        final d = double.tryParse(cleaned);
        if (d == null) return (null, 'nombre attendu');
        // A whole number stays an integer where the value was one (free parameters).
        final before = DraftScope.of(context).valueAt(widget.path);
        if (d == d.roundToDouble() && before is int) return (d.toInt(), null);
        return (d, null);
      case _Kind.date:
        final fr = RegExp(r'^(\d{1,2})/(\d{1,2})/(\d{4})$').firstMatch(t);
        final iso = fr == null ? t : '${fr[3]}-${fr[2]!.padLeft(2, '0')}-${fr[1]!.padLeft(2, '0')}';
        final d = DateTime.tryParse('${iso}T00:00:00Z');
        if (d == null || !d.toIso8601String().startsWith(iso)) {
          return (null, 'date attendue (JJ/MM/AAAA)');
        }
        return (iso, null);
      case _Kind.stringList:
        return (
          [
            for (final s in t.split(','))
              if (s.trim().isNotEmpty) s.trim(),
          ],
          null,
        );
      case _Kind.text || _Kind.longText || _Kind.expression:
        return (text, null);
    }
  }

  void _changed(String text) {
    final draft = DraftScope.of(context);
    final (value, error) = _parse(text);
    setState(() => _error = error);
    if (error != null) return;
    _shown = value;
    if (value == null && !widget.isRequired) {
      if (draft.existsAt(widget.path)) draft.remove(widget.path);
    } else {
      draft.set(widget.path, value);
    }
  }

  Future<void> _pickDate() async {
    final draft = DraftScope.of(context);
    final current = DateTime.tryParse('${draft.valueAt(widget.path)}') ?? DateTime.utc(2024);
    final picked = await showDatePicker(
      context: context,
      initialDate: current,
      firstDate: DateTime.utc(2000),
      lastDate: DateTime.utc(2035, 12, 31),
    );
    if (picked == null || !mounted) return;
    final text = Fr.date(picked);
    _controller.text = text;
    _changed(text);
  }

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final modified = draft.isModifiedAt(widget.path);
    final kind = widget.kind;
    final mono = kind == _Kind.expression || kind == _Kind.number;
    final hint = widget.defaultValue != null
        ? 'défaut : ${formatValue(widget.defaultValue)}'
        : kind == _Kind.stringList
        ? 'valeurs séparées par des virgules'
        : kind == _Kind.date
        ? 'JJ/MM/AAAA'
        : (widget.isRequired ? null : 'non défini');
    final multiline = kind == _Kind.expression || kind == _Kind.longText || _isLong;
    return _FieldFrame(
      path: widget.path,
      name: widget.name,
      error: _error,
      input: TextField(
        key: ValueKey('field:${formatPath(widget.path)}'),
        controller: _controller,
        onChanged: _changed,
        minLines: 1,
        maxLines: multiline ? 6 : 1,
        keyboardType: kind == _Kind.number
            ? const TextInputType.numberWithOptions(decimal: true, signed: true)
            : (multiline ? TextInputType.multiline : TextInputType.text),
        textAlign: kind == _Kind.number ? TextAlign.right : TextAlign.start,
        style: mono ? context.mono.copyWith(fontSize: 13) : const TextStyle(fontSize: 13),
        decoration:
            _decoration(
              context,
              modified: modified,
              suffix: kind == _Kind.number ? unitOf(widget.name) : null,
              hint: hint,
            ).copyWith(
              suffixIcon: kind == _Kind.date
                  ? IconButton(
                      tooltip: 'Choisir une date',
                      icon: const Icon(Icons.calendar_today_outlined, size: 16),
                      onPressed: _pickDate,
                    )
                  : null,
            ),
      ),
    );
  }

  bool get _isLong => _controller.text.length > 60;
}

bool _same(Object? a, Object? b) {
  if (a is List && b is List) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }
  return a == b;
}

class _ConstField extends StatelessWidget {
  const _ConstField({required this.path, required this.name, required this.value});

  final JsonPath path;
  final String name;
  final Object? value;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return _FieldFrame(
      path: path,
      name: name,
      input: Container(
        constraints: const BoxConstraints(minHeight: 36),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        decoration: BoxDecoration(color: c.chip, borderRadius: NoamTokens.borderRadius),
        child: Text('${valueLabel(value)} (fixe)', style: TextStyle(fontSize: 13, color: c.muted)),
      ),
    );
  }
}

class _EnumField extends StatelessWidget {
  const _EnumField({
    required this.node,
    required this.path,
    required this.name,
    required this.nullable,
  });

  final SchemaNode node;
  final JsonPath path;
  final String name;
  final bool nullable;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final value = draft.valueAt(path);
    final options = [if (nullable) null, ...node.enumValues!];
    return _FieldFrame(
      path: path,
      name: name,
      input: DropdownButtonFormField<Object?>(
        key: ValueKey(value),
        initialValue: options.contains(value) ? value : null,
        isExpanded: true,
        decoration: _decoration(context, modified: draft.isModifiedAt(path)),
        style: TextStyle(fontSize: 13, color: context.noam.text),
        items: [
          for (final o in options)
            DropdownMenuItem(
              value: o,
              child: Text(
                o == null ? '— (non défini)' : valueLabel(o),
                overflow: TextOverflow.ellipsis,
              ),
            ),
        ],
        onChanged: (v) => v == null && !draft.originalAt(path).isDefined
            ? draft.remove(path)
            : draft.set(path, v),
      ),
    );
  }
}

extension on Object? {
  bool get isDefined => this != null;
}

class _BoolField extends StatelessWidget {
  const _BoolField({required this.path, required this.name});

  final JsonPath path;
  final String name;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final value = draft.valueAt(path) == true;
    return _FieldFrame(
      path: path,
      name: name,
      input: Align(
        alignment: Alignment.centerLeft,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 8,
          children: [
            Switch(value: value, onChanged: (v) => draft.set(path, v)),
            Text(value ? 'oui' : 'non', style: const TextStyle(fontSize: 13)),
          ],
        ),
      ),
    );
  }
}

/// Several values of a list (`exchanges`, `applies_to`): one chip per allowed value.
class _EnumChips extends StatelessWidget {
  const _EnumChips({required this.node, required this.path, required this.name});

  final SchemaNode node;
  final JsonPath path;
  final String name;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final selected = [...(draft.valueAt(path) as List<Object?>?) ?? const <Object?>[]];
    final options = node.items!.enumValues!;
    return _FieldFrame(
      path: path,
      name: name,
      input: Wrap(
        spacing: 6,
        runSpacing: 6,
        children: [
          for (final o in options)
            FilterChip(
              label: Text('$o'),
              tooltip: valueLabel(o),
              selected: selected.contains(o),
              onSelected: (on) {
                // Keep the schema's order.
                final next = [
                  for (final x in options)
                    if (x == o ? on : selected.contains(x)) x,
                ];
                draft.set(path, next);
              },
            ),
        ],
      ),
    );
  }
}

/// Lists of pairs of numbers (`tiers_bps`): one row per pair.
class _TupleList extends StatelessWidget {
  const _TupleList({required this.node, required this.path, required this.name});

  final SchemaNode node;
  final JsonPath path;
  final String name;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final rows = (draft.valueAt(path) as List<Object?>?) ?? const [];
    final prefix = node.items!.prefixItems!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 8,
      children: [
        for (var i = 0; i < rows.length; i++)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 10,
            children: [
              for (var j = 0; j < prefix.length; j++)
                Expanded(
                  child: _ScalarField(
                    node: prefix[j],
                    path: [...path, i, j],
                    name: '${keyLabel(name)} ${i + 1}.${j + 1}',
                    isRequired: true,
                    kind: _Kind.number,
                  ),
                ),
              Padding(
                padding: const EdgeInsets.only(top: 18),
                child: IconButton(
                  tooltip: 'Retirer la ligne ${i + 1}',
                  onPressed: () => draft.remove([...path, i]),
                  icon: const Icon(Icons.close, size: 18),
                ),
              ),
            ],
          ),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => draft.set([...path, rows.length], node.items!.skeleton()),
            icon: const Icon(Icons.add, size: 16),
            label: const Text('Ajouter une ligne'),
          ),
        ),
      ],
    );
  }
}

/// A list of blocks (stages, branches, criteria, triggers, rules).
class _ObjectList extends StatelessWidget {
  const _ObjectList({required this.node, required this.path, required this.name});

  final SchemaNode node;
  final JsonPath path;
  final String name;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final items = (draft.valueAt(path) as List<Object?>?) ?? const [];
    final itemNode = node.items!;
    final variants = itemNode.isUnion ? itemNode.variants : const <SchemaNode>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 8,
      children: [
        for (var i = 0; i < items.length; i++)
          _ListItem(
            key: ValueKey('${formatPath(path)}#$i#${items.length}'),
            node: itemNode,
            path: [...path, i],
            index: i,
            initiallyOpen: items.length <= 3,
          ),
        Align(
          alignment: Alignment.centerLeft,
          child: variants.isEmpty
              ? TextButton.icon(
                  onPressed: () => draft.set([...path, items.length], itemNode.skeleton()),
                  icon: const Icon(Icons.add, size: 16),
                  label: Text('Ajouter (${keyLabel(name).toLowerCase()})'),
                )
              : PopupMenuButton<SchemaNode>(
                  tooltip: 'Ajouter',
                  onSelected: (v) => draft.set([...path, items.length], v.skeleton()),
                  itemBuilder: (context) => [
                    for (final v in variants)
                      PopupMenuItem(value: v, child: Text(valueLabel(itemNode.variantKey(v)))),
                  ],
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      spacing: 6,
                      children: [
                        Icon(Icons.add, size: 16, color: context.noam.accent),
                        Text(
                          'Ajouter (${keyLabel(name).toLowerCase()})',
                          style: TextStyle(color: context.noam.accent),
                        ),
                      ],
                    ),
                  ),
                ),
        ),
      ],
    );
  }
}

class _ListItem extends StatefulWidget {
  const _ListItem({
    super.key,
    required this.node,
    required this.path,
    required this.index,
    required this.initiallyOpen,
  });

  final SchemaNode node;
  final JsonPath path;
  final int index;
  final bool initiallyOpen;

  @override
  State<_ListItem> createState() => _ListItemState();
}

class _ListItemState extends State<_ListItem> {
  late bool _open = widget.initiallyOpen;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final value = draft.valueAt(widget.path);
    final map = value is Map<String, Object?> ? value : const <String, Object?>{};
    final title = [
      '${widget.index + 1}.',
      if (map['id'] != null) '${map['id']}',
      if (map['label'] is String && (map['label']! as String).isNotEmpty) '${map['label']}',
      if (map['type'] != null) valueLabel(map['type']),
      if (map['kind'] != null) valueLabel(map['kind']),
    ].join(' ');
    final modified = draft.modifiedCountAt(widget.path);
    return Container(
      decoration: BoxDecoration(
        border: Border.all(color: modified > 0 ? c.accent : c.line),
        borderRadius: NoamTokens.borderRadius,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            onTap: () => setState(() => _open = !_open),
            borderRadius: NoamTokens.borderRadius,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 44),
              child: Padding(
                padding: const EdgeInsets.only(left: 12, right: 4),
                child: Row(
                  spacing: 8,
                  children: [
                    Icon(_open ? Icons.expand_less : Icons.expand_more, size: 18, color: c.muted),
                    Expanded(
                      child: Text(
                        title,
                        style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    if (modified > 0) ModifiedTag(count: modified),
                    IconButton(
                      tooltip: 'Retirer l\'élément ${widget.index + 1}',
                      onPressed: () => draft.remove(widget.path),
                      icon: const Icon(Icons.delete_outline, size: 18),
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (_open)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  SchemaEditor(
                    node: widget.node,
                    path: widget.path,
                    name: widget.path.length > 1 ? '${widget.path[widget.path.length - 2]}' : '',
                  ),
                  for (final i in draft.issuesAt(widget.path)) _IssueText(i.message),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// A block with variants (`universe`, `regime`, a trigger, a stop): the variant is
/// chosen in a list, its members below.
class _UnionEditor extends StatelessWidget {
  const _UnionEditor({required this.node, required this.path, required this.name});

  final SchemaNode node;
  final JsonPath path;
  final String name;

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final value = draft.valueAt(path);
    final variants = node.variants;
    final current = node.variantOf(value);
    final d = node.discriminator;
    final modified =
        draft.originalAt(path) != null &&
        node.variantOf(draft.originalAt(path)) != null &&
        current != null &&
        node.variantKey(node.variantOf(draft.originalAt(path))!) != node.variantKey(current);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        SizedBox(
          width: 360,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 4,
            children: [
              Row(
                spacing: 6,
                children: [
                  Text(
                    d == null ? 'Variante' : keyLabel(d),
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500),
                  ),
                  if (modified) const ModifiedTag(),
                ],
              ),
              DropdownButtonFormField<SchemaNode>(
                key: ValueKey(current == null ? null : node.variantKey(current)),
                initialValue: current,
                isExpanded: true,
                decoration: _decoration(context, modified: modified),
                style: TextStyle(fontSize: 13, color: context.noam.text),
                items: [
                  for (final v in variants)
                    DropdownMenuItem(
                      value: v,
                      child: Text(valueLabel(node.variantKey(v)), overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) {
                  if (v == null || v == current) return;
                  // Same variant as the original: take its values back.
                  final original = draft.originalAt(path);
                  final back =
                      node.variantOf(original) != null &&
                      node.variantKey(node.variantOf(original)!) == node.variantKey(v);
                  draft.set(path, back ? original : v.skeleton());
                },
              ),
            ],
          ),
        ),
        if (current == null)
          const _IssueText('Variante non reconnue : à corriger dans le YAML.')
        else
          ObjectEditor(
            node: current,
            path: path,
            skip: {
              for (final e in current.properties.entries)
                if (e.value.hasConst) e.key,
            },
          ),
      ],
    );
  }
}

/// A map with free keys (`levels`, `conditions`, `outcomes`, `params`, `rates_pct`).
class _MapEditor extends StatefulWidget {
  const _MapEditor({required this.node, required this.path, required this.name});

  final SchemaNode node;
  final JsonPath path;
  final String name;

  @override
  State<_MapEditor> createState() => _MapEditorState();
}

class _MapEditorState extends State<_MapEditor> {
  final _newKey = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _newKey.dispose();
    super.dispose();
  }

  void _add(StrategyDraft draft, Map<String, Object?> map) {
    final key = _newKey.text.trim();
    final pattern = widget.node.keyPattern;
    final allowed = widget.node.keyEnum;
    String? error;
    if (key.isEmpty) {
      error = 'nom de clé requis';
    } else if (map.containsKey(key)) {
      error = 'clé déjà présente';
    } else if (pattern != null && !RegExp(pattern).hasMatch(key)) {
      error = 'nom de clé invalide ($pattern)';
    } else if (allowed != null && !allowed.contains(key)) {
      error = 'clé hors liste : ${allowed.join(', ')}';
    }
    setState(() => _error = error);
    if (error != null) return;
    final values = widget.node.mapValues!;
    final start = values.anyOfTypes.length > 1 ? 0 : values.skeleton();
    draft.set([...widget.path, key], start);
    _newKey.clear();
  }

  @override
  Widget build(BuildContext context) {
    final draft = DraftScope.of(context);
    final c = context.noam;
    final value = draft.valueAt(widget.path);
    final map = value is Map<String, Object?> ? value : const <String, Object?>{};
    final values = widget.node.mapValues!;
    final complex = values.isObject || values.isUnion;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        for (final key in map.keys)
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: [
              Expanded(
                child: complex
                    ? _Block(
                        label: key,
                        yamlKey: key,
                        path: [...widget.path, key],
                        onRemove: () => draft.remove([...widget.path, key]),
                        child: SchemaEditor(node: values, path: [...widget.path, key], name: key),
                      )
                    : SchemaEditor(node: values, path: [...widget.path, key], name: key),
              ),
              if (!complex)
                Padding(
                  padding: const EdgeInsets.only(top: 18),
                  child: IconButton(
                    tooltip: 'Retirer $key',
                    onPressed: () => draft.remove([...widget.path, key]),
                    icon: const Icon(Icons.close, size: 18),
                  ),
                ),
            ],
          ),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 8,
          children: [
            Flexible(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 220),
                child: TextField(
                  controller: _newKey,
                  style: context.mono.copyWith(fontSize: 13),
                  decoration: InputDecoration(
                    hintText: widget.node.keyEnum?.join(', ') ?? 'nouvelle_cle',
                    errorText: _error,
                  ),
                  onSubmitted: (_) => _add(draft, map),
                ),
              ),
            ),
            TextButton.icon(
              onPressed: () => _add(draft, map),
              icon: Icon(Icons.add, size: 16, color: c.accent),
              label: const Text('Ajouter'),
            ),
          ],
        ),
      ],
    );
  }
}
