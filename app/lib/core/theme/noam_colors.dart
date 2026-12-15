import 'package:material_ui/material_ui.dart';

/// Design tokens of the app (docs/design, `Main.dc.html`): dark and light palettes.
///
/// Gains and losses are blue and orange, never green and red, so that they stay
/// distinguishable for colour-blind readers.
@immutable
class NoamColors extends ThemeExtension<NoamColors> {
  const NoamColors({
    required this.bg,
    required this.panel,
    required this.line,
    required this.chip,
    required this.text,
    required this.muted,
    required this.accent,
    required this.onAccent,
    required this.gain,
    required this.loss,
  });

  static const dark = NoamColors(
    bg: Color(0xFF0D1117),
    panel: Color(0xFF161B22),
    line: Color(0xFF30363D),
    chip: Color(0xFF21262D),
    text: Color(0xFFE6EDF3),
    muted: Color(0xFF9DA7B3),
    accent: Color(0xFF58A6FF),
    onAccent: Color(0xFF0D1117),
    gain: Color(0xFF58A6FF),
    loss: Color(0xFFF0883E),
  );

  static const light = NoamColors(
    bg: Color(0xFFF6F8FA),
    panel: Color(0xFFFFFFFF),
    line: Color(0xFFD0D7DE),
    chip: Color(0xFFEEF1F4),
    text: Color(0xFF1F2328),
    muted: Color(0xFF59636E),
    accent: Color(0xFF0969DA),
    onAccent: Color(0xFFFFFFFF),
    gain: Color(0xFF0969DA),
    loss: Color(0xFFBC4C00),
  );

  /// Page background.
  final Color bg;

  /// Cards and panels.
  final Color panel;

  /// Borders and separators.
  final Color line;

  /// Chips, bar tracks, selected rows.
  final Color chip;
  final Color text;

  /// Secondary text, labels, the benchmark series.
  final Color muted;
  final Color accent;
  final Color onAccent;
  final Color gain;
  final Color loss;

  /// Colour of a signed value: gain above zero, loss below, plain text at zero.
  Color signed(num? value) {
    if (value == null || value == 0) return text;
    return value > 0 ? gain : loss;
  }

  @override
  NoamColors copyWith({
    Color? bg,
    Color? panel,
    Color? line,
    Color? chip,
    Color? text,
    Color? muted,
    Color? accent,
    Color? onAccent,
    Color? gain,
    Color? loss,
  }) {
    return NoamColors(
      bg: bg ?? this.bg,
      panel: panel ?? this.panel,
      line: line ?? this.line,
      chip: chip ?? this.chip,
      text: text ?? this.text,
      muted: muted ?? this.muted,
      accent: accent ?? this.accent,
      onAccent: onAccent ?? this.onAccent,
      gain: gain ?? this.gain,
      loss: loss ?? this.loss,
    );
  }

  @override
  NoamColors lerp(covariant NoamColors? other, double t) {
    if (other == null) return this;
    Color mix(Color a, Color b) => Color.lerp(a, b, t)!;
    return NoamColors(
      bg: mix(bg, other.bg),
      panel: mix(panel, other.panel),
      line: mix(line, other.line),
      chip: mix(chip, other.chip),
      text: mix(text, other.text),
      muted: mix(muted, other.muted),
      accent: mix(accent, other.accent),
      onAccent: mix(onAccent, other.onAccent),
      gain: mix(gain, other.gain),
      loss: mix(loss, other.loss),
    );
  }
}

/// Typography and shape tokens shared by both themes.
abstract final class NoamTokens {
  static const fontFamily = 'Inter';
  static const monoFamily = 'JetBrains Mono';

  /// JetBrains Mono has no narrow no-break space (U+202F, between thousands): taken from
  /// Inter, never from a font downloaded at run time.
  static const monoFallback = [fontFamily];
  static const radius = 6.0;
  static const borderRadius = BorderRadius.all(Radius.circular(radius));

  /// Minimum height of a tap target (buttons, menu entries).
  static const tapTarget = 44.0;
}

extension NoamThemeContext on BuildContext {
  NoamColors get noam => Theme.of(this).extension<NoamColors>()!;

  /// Monospace style for figures: JetBrains Mono with tabular digits.
  TextStyle get mono => TextStyle(
    fontFamily: NoamTokens.monoFamily,
    fontFamilyFallback: NoamTokens.monoFallback,
    fontFeatures: const [FontFeature.tabularFigures()],
    color: noam.text,
  );
}
