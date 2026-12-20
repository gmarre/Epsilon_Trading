import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/lab/lab_models.dart';
import '../../../core/theme/noam_colors.dart';

/// Answer of the keys 1, 2 and 3. Position of the key, not its character: on an AZERTY keyboard,
/// the 1 key gives « & ».
SetupAnswer? answerOfKey(PhysicalKeyboardKey key) => switch (key) {
  PhysicalKeyboardKey.digit1 || PhysicalKeyboardKey.numpad1 => SetupAnswer.yes,
  PhysicalKeyboardKey.digit2 || PhysicalKeyboardKey.numpad2 => SetupAnswer.no,
  PhysicalKeyboardKey.digit3 || PhysicalKeyboardKey.numpad3 => SetupAnswer.maybe,
  _ => null,
};

/// The three answers to a chart, with their keys.
class AnswerRow extends StatelessWidget {
  const AnswerRow({super.key, required this.chosen, required this.onAnswer});

  final SetupAnswer? chosen;

  /// Null when the answer given is pressed: it is taken back.
  final ValueChanged<SetupAnswer?> onAnswer;

  @override
  Widget build(BuildContext context) => Row(
    spacing: 8,
    children: [
      for (final (i, a) in SetupAnswer.values.indexed)
        Expanded(
          child: _AnswerButton(
            answer: a,
            shortcut: '${i + 1}',
            chosen: chosen == a,
            onPressed: () => onAnswer(chosen == a ? null : a),
          ),
        ),
    ],
  );
}

class _AnswerButton extends StatelessWidget {
  const _AnswerButton({
    required this.answer,
    required this.shortcut,
    required this.chosen,
    required this.onPressed,
  });

  final SetupAnswer answer;
  final String shortcut;
  final bool chosen;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final child = Text.rich(
      TextSpan(
        text: answer.label,
        children: [
          TextSpan(
            text: '  $shortcut',
            style: TextStyle(fontSize: 11, color: chosen ? c.onAccent : c.muted),
          ),
        ],
      ),
    );
    const size = Size(0, NoamTokens.tapTarget);
    return Semantics(
      selected: chosen,
      child: chosen
          ? FilledButton(
              style: FilledButton.styleFrom(minimumSize: size, padding: EdgeInsets.zero),
              onPressed: onPressed,
              child: child,
            )
          : OutlinedButton(
              style: OutlinedButton.styleFrom(minimumSize: size, padding: EdgeInsets.zero),
              onPressed: onPressed,
              child: child,
            ),
    );
  }
}

/// Discreet reminder above the answers, as long as none is given: the owner's line serves to
/// tune the detector only when drawn blind, before the answer (D85, ADR 0105). [onTap] opens
/// the large chart, where the line is drawn.
class DrawFirstHint extends StatelessWidget {
  const DrawFirstHint({super.key, this.onTap});

  static const text = 'Trace ta résistance avant de répondre';

  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final muted = context.noam.muted;
    final hint = Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 6,
      children: [
        Icon(Icons.show_chart, size: 14, color: muted),
        Flexible(
          child: Text(text, style: TextStyle(fontSize: 12, color: muted)),
        ),
      ],
    );
    return Align(
      alignment: Alignment.centerLeft,
      child: onTap == null
          ? hint
          : InkWell(
              onTap: onTap,
              borderRadius: NoamTokens.borderRadius,
              child: Padding(padding: const EdgeInsets.symmetric(vertical: 2), child: hint),
            ),
    );
  }
}
