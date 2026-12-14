import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../api/api_providers.dart';
import '../theme/noam_colors.dart';
import '../theme/theme_mode.dart';
import 'destinations.dart';

/// Width breakpoints of the shell.
abstract final class Breakpoints {
  /// From here, the full side menu with labels.
  static const extended = 1100.0;

  /// From here, a compact menu (icons); below, a drawer behind a top bar.
  static const compact = 720.0;
}

/// Frame of every screen: side menu (full, compact or drawer depending on the width)
/// and the current page.
class AppShell extends StatelessWidget {
  const AppShell({super.key, required this.location, required this.child});

  /// Current path, to highlight the menu entry.
  final String location;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final c = context.noam;
    if (width >= Breakpoints.compact) {
      final extended = width >= Breakpoints.extended;
      return Scaffold(
        body: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SizedBox(
              width: extended ? 232 : 76,
              child: SideNav(location: location, extended: extended),
            ),
            VerticalDivider(width: 1, color: c.line),
            Expanded(child: child),
          ],
        ),
      );
    }
    return Scaffold(
      appBar: AppBar(title: const Brand(), titleSpacing: 0, toolbarHeight: 56),
      drawer: Drawer(
        width: 280,
        child: SafeArea(
          child: SideNav(
            location: location,
            extended: true,
            showBrand: false,
            onNavigate: () => Navigator.of(context).maybePop(),
          ),
        ),
      ),
      body: child,
    );
  }
}

class Brand extends StatelessWidget {
  const Brand({super.key, this.compact = false});

  final bool compact;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    const style = TextStyle(fontSize: 18, fontWeight: FontWeight.w700, letterSpacing: 0.36);
    if (compact) {
      return Semantics(
        label: 'Epsilon Trading',
        child: ExcludeSemantics(
          child: Text('ε▲', style: style.copyWith(color: c.accent)),
        ),
      );
    }
    return Text.rich(
      TextSpan(
        text: 'Epsilon',
        children: [
          TextSpan(
            text: ' ▲',
            style: TextStyle(color: c.accent),
          ),
          const TextSpan(text: ' Trading'),
        ],
      ),
      style: style,
    );
  }
}

/// The side menu, with labels ([extended]) or icons only.
class SideNav extends ConsumerWidget {
  const SideNav({
    super.key,
    required this.location,
    required this.extended,
    this.showBrand = true,
    this.onNavigate,
  });

  final String location;
  final bool extended;
  final bool showBrand;

  /// Called after a navigation (closes the drawer).
  final VoidCallback? onNavigate;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final api = ref.watch(noamApiProvider);
    return Semantics(
      container: true,
      explicitChildNodes: true,
      label: 'Navigation principale',
      child: Padding(
        padding: EdgeInsets.symmetric(vertical: 24, horizontal: extended ? 16 : 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (showBrand)
              Padding(
                padding: EdgeInsets.fromLTRB(extended ? 12 : 0, 0, 0, 20),
                child: extended ? const Brand() : const Center(child: Brand(compact: true)),
              ),
            Expanded(
              child: ListView(
                children: [
                  for (final section in navSections) ...[
                    if (section.title != null)
                      extended
                          ? Padding(
                              padding: const EdgeInsets.fromLTRB(12, 16, 12, 6),
                              child: Text(
                                section.title!.toUpperCase(),
                                style: Theme.of(context).textTheme.labelSmall,
                              ),
                            )
                          : Divider(height: 25, indent: 8, endIndent: 8, color: c.line),
                    for (final d in section.destinations)
                      _NavItem(
                        destination: d,
                        extended: extended,
                        selected: d.path != null && location.startsWith(d.path!),
                        onTap: d.path == null
                            ? null
                            : () {
                                context.go(d.path!);
                                onNavigate?.call();
                              },
                      ),
                  ],
                ],
              ),
            ),
            if (api.isIllustrative)
              Tooltip(
                message: api.sourceLabel,
                child: Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: Row(
                    mainAxisAlignment: extended
                        ? MainAxisAlignment.start
                        : MainAxisAlignment.center,
                    spacing: 6,
                    children: [
                      Icon(Icons.science_outlined, size: 16, color: c.loss),
                      if (extended)
                        Flexible(
                          child: Text(
                            'API factice',
                            style: TextStyle(fontSize: 12, color: c.loss),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ThemeModeSwitch(compact: !extended),
          ],
        ),
      ),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({
    required this.destination,
    required this.extended,
    required this.selected,
    required this.onTap,
  });

  final NavDestination destination;
  final bool extended;
  final bool selected;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final d = destination;
    final color = selected ? c.text : c.muted;
    final label = d.phase == null ? d.label : '${d.label} · ${d.phase}';
    final item = Semantics(
      selected: selected,
      enabled: d.enabled,
      button: true,
      label: extended ? null : label,
      child: Material(
        color: selected ? c.panel : Colors.transparent,
        borderRadius: NoamTokens.borderRadius,
        child: InkWell(
          onTap: onTap,
          borderRadius: NoamTokens.borderRadius,
          hoverColor: c.chip,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: NoamTokens.tapTarget),
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: extended ? 12 : 0, vertical: 8),
              child: Row(
                mainAxisAlignment: extended ? MainAxisAlignment.start : MainAxisAlignment.center,
                spacing: 10,
                children: [
                  Icon(d.icon, size: 18, color: d.enabled ? color : c.muted.withValues(alpha: 0.6)),
                  if (extended)
                    Expanded(
                      child: Text(
                        label,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 14,
                          color: d.enabled ? color : c.muted.withValues(alpha: 0.8),
                          fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: extended ? item : Tooltip(message: label, preferBelow: false, child: item),
    );
  }
}

/// Dark / light / system theme switch at the bottom of the menu.
class ThemeModeSwitch extends ConsumerWidget {
  const ThemeModeSwitch({super.key, this.compact = false});

  final bool compact;

  static const _modes = [
    (ThemeMode.dark, Icons.dark_mode_outlined, 'Thème sombre'),
    (ThemeMode.light, Icons.light_mode_outlined, 'Thème clair'),
    (ThemeMode.system, Icons.brightness_auto_outlined, 'Thème du système'),
  ];

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mode = ref.watch(themeModeProvider);
    final controller = ref.read(themeModeProvider.notifier);
    if (compact) {
      final i = _modes.indexWhere((m) => m.$1 == mode);
      final next = _modes[(i + 1) % _modes.length];
      return IconButton(
        tooltip: '${_modes[i].$3} (changer)',
        icon: Icon(_modes[i].$2),
        onPressed: () => controller.set(next.$1),
      );
    }
    return SegmentedButton<ThemeMode>(
      showSelectedIcon: false,
      segments: [
        for (final m in _modes)
          ButtonSegment(value: m.$1, icon: Icon(m.$2, size: 18), tooltip: m.$3),
      ],
      selected: {mode},
      onSelectionChanged: (s) => controller.set(s.single),
    );
  }
}
