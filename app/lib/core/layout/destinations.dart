import 'package:material_ui/material_ui.dart';

/// An entry of the side menu. [path] is null for screens of a later phase.
class NavDestination {
  const NavDestination(this.label, this.icon, this.path, {this.phase});

  final String label;
  final IconData icon;
  final String? path;

  /// Phase in which the screen arrives (`P2`, `P3`) when it is not available yet.
  final String? phase;

  bool get enabled => path != null;

  /// The entry is the current one for [location] and its sub-pages.
  bool matches(String location) =>
      path != null && (location == path || location.startsWith('$path/'));
}

class NavSection {
  const NavSection(this.title, this.destinations);

  /// Null for the main section (no heading).
  final String? title;
  final List<NavDestination> destinations;
}

/// Menu of the design system (§5) with the routes of its screen map (§7),
/// plus the prototypes kept until the end of P1-16.
const navSections = [
  NavSection(null, [
    NavDestination('Marché et entonnoir', Icons.filter_alt_outlined, '/market'),
    NavDestination('Stratégies', Icons.description_outlined, '/strategies'),
    NavDestination('Backtests', Icons.show_chart, '/runs'),
    NavDestination('Verdict', Icons.fact_check_outlined, '/verdict'),
    NavDestination('Diagnostic', Icons.troubleshoot, '/diagnostic'),
    NavDestination('Régime', Icons.thermostat, '/regime'),
    NavDestination('Comparaison de runs', Icons.compare_arrows, '/compare'),
    NavDestination('Données', Icons.storage_outlined, '/data'),
  ]),
  NavSection('Laboratoire', [
    NavDestination('Mesures', Icons.bar_chart, '/labo/mesures'),
    NavDestination('Titre × jour', Icons.candlestick_chart, '/labo/titre'),
    NavDestination('Revue des setups', Icons.rule, '/labo/revue'),
    NavDestination('Revue en rejeu', Icons.slow_motion_video, '/labo/rejeu'),
    NavDestination('Confirmation des cassures', Icons.call_made, '/labo/cassures'),
    NavDestination('Régime par mois', Icons.calendar_view_month, '/labo/regime'),
  ]),
  NavSection('Plus tard', [
    NavDestination('Fondamentaux', Icons.table_chart_outlined, null, phase: 'P2'),
    NavDestination('Live IBKR', Icons.bolt_outlined, null, phase: 'P3'),
  ]),
  NavSection('Prototypes', [
    NavDestination('Labo graphiques', Icons.candlestick_chart_outlined, '/labo/graphiques'),
  ]),
];
