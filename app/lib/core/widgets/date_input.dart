import 'package:material_ui/material_ui.dart';

import '../format/fr_format.dart';
import '../theme/noam_colors.dart';

/// A date typed as JJ/MM/AAAA or picked in a calendar; [onChanged] receives null
/// while the text is not a valid date.
class DateInput extends StatefulWidget {
  const DateInput({
    super.key,
    required this.value,
    required this.onChanged,
    required this.semanticLabel,
    this.enabled = true,
  });

  final DateTime value;
  final ValueChanged<DateTime?> onChanged;
  final String semanticLabel;
  final bool enabled;

  /// `14/05/2024` (or `2024-05-14`) as a UTC date; null if invalid.
  static DateTime? parse(String text) {
    final t = text.trim();
    final fr = RegExp(r'^(\d{1,2})/(\d{1,2})/(\d{4})$').firstMatch(t);
    final iso = fr == null ? t : '${fr[3]}-${fr[2]!.padLeft(2, '0')}-${fr[1]!.padLeft(2, '0')}';
    if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(iso)) return null;
    final d = DateTime.tryParse('${iso}T00:00:00Z');
    return d != null && d.toIso8601String().startsWith(iso) ? d : null;
  }

  @override
  State<DateInput> createState() => _DateInputState();
}

class _DateInputState extends State<DateInput> {
  late final _controller = TextEditingController(text: Fr.date(widget.value));
  bool _invalid = false;

  @override
  void didUpdateWidget(DateInput old) {
    super.didUpdateWidget(old);
    if (old.value != widget.value && DateInput.parse(_controller.text) != widget.value) {
      _controller.text = Fr.date(widget.value);
      _invalid = false;
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _changed(String text) {
    final d = DateInput.parse(text);
    setState(() => _invalid = d == null);
    widget.onChanged(d);
  }

  Future<void> _pick() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: widget.value,
      firstDate: DateTime.utc(2000),
      lastDate: DateTime.utc(2035, 12, 31),
    );
    if (picked == null || !mounted) return;
    final d = DateTime.utc(picked.year, picked.month, picked.day);
    _controller.text = Fr.date(d);
    _changed(_controller.text);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Semantics(
      label: widget.semanticLabel,
      textField: true,
      child: TextField(
        controller: _controller,
        enabled: widget.enabled,
        onChanged: _changed,
        style: context.mono.copyWith(fontSize: 13),
        decoration: InputDecoration(
          hintText: 'JJ/MM/AAAA',
          isDense: true,
          contentPadding: const EdgeInsets.fromLTRB(10, 12, 0, 12),
          // Secondary action: 36 px (design system §4).
          suffixIconConstraints: const BoxConstraints(minWidth: 36, minHeight: 36),
          errorText: _invalid ? 'date invalide' : null,
          enabledBorder: OutlineInputBorder(
            borderRadius: NoamTokens.borderRadius,
            borderSide: BorderSide(color: _invalid ? c.loss : c.line),
          ),
          suffixIcon: IconButton(
            constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
            padding: EdgeInsets.zero,
            tooltip: 'Choisir une date : ${widget.semanticLabel}',
            icon: const Icon(Icons.calendar_today_outlined, size: 16),
            onPressed: widget.enabled ? _pick : null,
          ),
        ),
      ),
    );
  }
}
