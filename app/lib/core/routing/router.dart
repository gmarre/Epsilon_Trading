import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../features/lab/presentation/charts_lab_page.dart';
import '../../features/runs/presentation/run_detail_page.dart';
import '../../features/runs/presentation/runs_page.dart';
import '../layout/app_shell.dart';
import '../layout/coming_soon_page.dart';

final routerProvider = Provider<GoRouter>((ref) {
  final router = buildRouter();
  ref.onDispose(router.dispose);
  return router;
});

GoRouter buildRouter({String initialLocation = '/backtests'}) {
  Page<void> page(GoRouterState state, Widget child) =>
      NoTransitionPage<void>(key: state.pageKey, child: child);

  GoRoute soon(String path, String title, String task, String description) => GoRoute(
    path: path,
    pageBuilder: (context, state) =>
        page(state, ComingSoonPage(title: title, task: task, description: description)),
  );

  return GoRouter(
    initialLocation: initialLocation,
    errorBuilder: (context, state) => NotFoundPage(path: state.uri.path),
    routes: [
      GoRoute(path: '/', redirect: (context, state) => '/backtests'),
      ShellRoute(
        builder: (context, state, child) => AppShell(location: state.uri.path, child: child),
        routes: [
          GoRoute(
            path: '/backtests',
            pageBuilder: (context, state) => page(state, const RunsPage()),
            routes: [
              GoRoute(
                path: ':runId',
                pageBuilder: (context, state) =>
                    page(state, RunDetailPage(runId: state.pathParameters['runId']!)),
              ),
            ],
          ),
          soon(
            '/marche',
            'Marché et entonnoir',
            'P1-16',
            'Régime de marché (VIX, SPY, QQQ, IWM et leurs moyennes mobiles, multiplicateur SA) '
                'et univers du jour : titres listés à une date, filtres, données daily.',
          ),
          soon(
            '/strategies',
            'Stratégies',
            'P1-16',
            'Liste, fiche, éditeur YAML avec validation et formulaire des paramètres.',
          ),
          soon(
            '/diagnostic',
            'Diagnostic',
            'P1-16',
            'Comment on perd, conditions récurrentes des pertes, trades manqués, voisinage des réglages.',
          ),
          soon(
            '/comparaison',
            'Comparaison de runs',
            'P1-16',
            'Courbes d\'equity superposées, différences de paramètres, indicateurs côte à côte.',
          ),
          soon(
            '/donnees',
            'Données',
            'P1-16',
            'État de DATA_ROOT : couverture, versions, incidents de qualité.',
          ),
          GoRoute(
            path: '/labo/graphiques',
            pageBuilder: (context, state) => page(
              state,
              ChartsLabPage(autoStress: int.tryParse(state.uri.queryParameters['stress'] ?? '')),
            ),
          ),
        ],
      ),
    ],
  );
}
