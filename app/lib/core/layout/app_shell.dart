import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../api/api_providers.dart';
import '../theme/noam_colors.dart';
import '../theme/theme_mode.dart';
import 'breakpoints.dart';
import 'destinations.dart';

export 'breakpoints.dart';

/// Frame of every screen: side menu (or drawer on a narrow screen) and the current page.
class AppShell extends StatelessWidget {
  const AppShell({super.key, required this.location, required this.child});

  /// Current path, to highlight the menu entry.
  final String location;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final c = context.noam;
    if (width >= Breakpoints.wide) {
      return Scaffold(
        body: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SizedBox(
              width: Breakpoints.menuWidth,
              child: SideNav(location: location),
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
        width: 260,
        child: SafeArea(
          child: SideNav(
            location: location,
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
  const Brand({super.key});

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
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
      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, letterSpacing: 0.36),
    );
  }
}

/// The side menu (design system §5): active entry on `panel`, text 600.
class SideNav extends ConsumerWidget {
  const SideNav({super.key, required this.location, this.showBrand = true, this.onNavigate});

  final String location;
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
        padding: const EdgeInsets.symmetric(vertical: 24, horizontal: 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (showBrand)
              const Padding(padding: EdgeInsets.fromLTRB(10, 0, 0, 20), child: Brand()),
            Expanded(
              child: ListView(
                children: [
                  for (final section in navSections) ...[
                    if (section.title != null)
                      Padding(
                        padding: const EdgeInsets.fromLTRB(10, 16, 10, 6),
                        child: Text(
                          section.title!.toUpperCase(),
                          style: Theme.of(context).textTheme.labelSmall,
                        ),
                      ),
                    for (final d in section.destinations)
                      _NavItem(
                        destination: d,
                        selected: d.matches(location),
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
                    spacing: 6,
                    children: [
                      Icon(Icons.science_outlined, size: 16, color: c.loss),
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
            const ThemeModeSwitch(),
          ],
        ),
      ),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({required this.destination, required this.selected, required this.onTap});

  final NavDestination destination;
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
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              child: Row(
                spacing: 10,
                children: [
                  Icon(d.icon, size: 18, color: d.enabled ? color : c.muted.withValues(alpha: 0.6)),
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
    return Padding(padding: const EdgeInsets.only(bottom: 4), child: item);
  }
}

/// Dark / light / system theme switch at the bottom of the menu (remembered).
class ThemeModeSwitch extends ConsumerWidget {
  const ThemeModeSwitch({super.key});

  static const _modes = [
    (ThemeMode.dark, Icons.dark_mode_outlined, 'Thème sombre'),
    (ThemeMode.light, Icons.light_mode_outlined, 'Thème clair'),
    (ThemeMode.system, Icons.brightness_auto_outlined, 'Thème du système'),
  ];

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mode = ref.watch(themeModeProvider);
    return SegmentedButton<ThemeMode>(
      showSelectedIcon: false,
      segments: [
        for (final m in _modes)
          ButtonSegment(value: m.$1, icon: Icon(m.$2, size: 18), tooltip: m.$3),
      ],
      selected: {mode},
      onSelectionChanged: (s) => ref.read(themeModeProvider.notifier).set(s.single),
    );
  }
}
