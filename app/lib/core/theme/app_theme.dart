import 'package:material_ui/material_ui.dart';

import 'noam_colors.dart';

/// Material themes built from the design tokens ([NoamColors]).
abstract final class AppTheme {
  static ThemeData dark() => _build(NoamColors.dark, Brightness.dark);
  static ThemeData light() => _build(NoamColors.light, Brightness.light);

  static ThemeData _build(NoamColors c, Brightness brightness) {
    final scheme = ColorScheme(
      brightness: brightness,
      primary: c.accent,
      onPrimary: c.onAccent,
      secondary: c.accent,
      onSecondary: c.onAccent,
      error: c.loss,
      onError: c.onAccent,
      surface: c.panel,
      onSurface: c.text,
      onSurfaceVariant: c.muted,
      surfaceContainerLowest: c.bg,
      surfaceContainerLow: c.bg,
      surfaceContainer: c.panel,
      surfaceContainerHigh: c.chip,
      surfaceContainerHighest: c.chip,
      outline: c.line,
      outlineVariant: c.line,
    );

    final base = ThemeData(
      brightness: brightness,
      colorScheme: scheme,
      fontFamily: NoamTokens.fontFamily,
      scaffoldBackgroundColor: c.bg,
      canvasColor: c.bg,
      dividerColor: c.line,
      splashFactory: NoSplash.splashFactory,
      visualDensity: VisualDensity.standard,
    );
    final text = base.textTheme
        .copyWith(
          // h1 of a page (28/700), h2 of a panel (16/600), body 14, labels 12–13.
          headlineMedium: const TextStyle(fontSize: 28, fontWeight: FontWeight.w700, height: 1.2),
          titleMedium: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          titleSmall: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
          bodyLarge: const TextStyle(fontSize: 15),
          bodyMedium: const TextStyle(fontSize: 14),
          bodySmall: TextStyle(fontSize: 12, color: c.muted),
          labelLarge: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
          labelMedium: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
          labelSmall: TextStyle(fontSize: 11, letterSpacing: 0.8, color: c.muted),
        )
        .apply(fontFamily: NoamTokens.fontFamily, bodyColor: c.text, displayColor: c.text);

    const shape = RoundedRectangleBorder(borderRadius: NoamTokens.borderRadius);
    final buttonPadding = const EdgeInsets.symmetric(horizontal: 16);
    const buttonSize = Size(64, NoamTokens.tapTarget);

    return base.copyWith(
      textTheme: text,
      extensions: [c],
      cardTheme: CardThemeData(
        color: c.panel,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: NoamTokens.borderRadius,
          side: BorderSide(color: c.line),
        ),
      ),
      dividerTheme: DividerThemeData(color: c.line, space: 1, thickness: 1),
      appBarTheme: AppBarTheme(
        backgroundColor: c.bg,
        foregroundColor: c.text,
        elevation: 0,
        scrolledUnderElevation: 0,
        shape: Border(bottom: BorderSide(color: c.line)),
      ),
      drawerTheme: DrawerThemeData(backgroundColor: c.bg, shape: const RoundedRectangleBorder()),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: c.accent,
          foregroundColor: c.onAccent,
          minimumSize: buttonSize,
          padding: buttonPadding,
          shape: shape,
          textStyle: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: c.text,
          minimumSize: buttonSize,
          padding: buttonPadding,
          shape: shape,
          side: BorderSide(color: c.line),
          textStyle: const TextStyle(fontWeight: FontWeight.w500, fontSize: 14),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(foregroundColor: c.accent, shape: shape),
      ),
      iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(
          foregroundColor: c.muted,
          minimumSize: const Size.square(NoamTokens.tapTarget),
          shape: shape,
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        isDense: true,
        constraints: const BoxConstraints(minHeight: 36),
        contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
        hintStyle: TextStyle(color: c.muted),
        border: OutlineInputBorder(
          borderRadius: NoamTokens.borderRadius,
          borderSide: BorderSide(color: c.line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: NoamTokens.borderRadius,
          borderSide: BorderSide(color: c.line),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: NoamTokens.borderRadius,
          borderSide: BorderSide(color: c.accent),
        ),
      ),
      progressIndicatorTheme: ProgressIndicatorThemeData(color: c.accent, linearTrackColor: c.chip),
      tooltipTheme: TooltipThemeData(
        decoration: BoxDecoration(
          color: c.chip,
          borderRadius: NoamTokens.borderRadius,
          border: Border.all(color: c.line),
        ),
        textStyle: TextStyle(color: c.text, fontSize: 12),
      ),
      segmentedButtonTheme: SegmentedButtonThemeData(
        style: SegmentedButton.styleFrom(
          selectedBackgroundColor: c.chip,
          selectedForegroundColor: c.text,
          foregroundColor: c.muted,
          side: BorderSide(color: c.line),
          shape: shape,
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        backgroundColor: c.chip,
        contentTextStyle: TextStyle(color: c.text),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }
}
