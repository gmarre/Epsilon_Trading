import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../features/breakout_check/presentation/breakout_check_page.dart';
import '../../features/blind_replay/presentation/replay_review_page.dart';
import '../../features/compare/presentation/compare_page.dart';
import '../../features/data/presentation/data_page.dart';
import '../../features/diagnostic/presentation/diagnostic_page.dart';
import '../../features/lab/presentation/charts_lab_page.dart';
import '../../features/laboratory/presentation/day_page.dart';
import '../../features/laboratory/presentation/lab_page_frame.dart' show readingQuery;
import '../../features/laboratory/presentation/measures_page.dart';
import '../../features/laboratory/presentation/months_page.dart';
import '../../features/laboratory/presentation/review_page.dart';
import '../../features/market/presentation/market_page.dart';
import '../../features/regime/presentation/regime_page.dart';
import '../../features/replay/presentation/trade_replay_page.dart';
import '../../features/runs/presentation/launch_page.dart';
import '../../features/runs/presentation/run_detail_page.dart';
import '../../features/runs/presentation/runs_page.dart';
import '../../features/strategies/presentation/strategies_page.dart';
import '../../features/strategies/presentation/strategy_page.dart';
import '../../features/verdict/presentation/verdict_page.dart';
import '../api/models.dart';
import '../layout/app_shell.dart';
import '../layout/coming_soon_page.dart';

final routerProvider = Provider<GoRouter>((ref) {
  final router = buildRouter();
  ref.onDispose(router.dispose);
  return router;
});

/// Routes of the design system's screen map (docs/design/DESIGN_SYSTEM.md §7).
GoRouter buildRouter({String initialLocation = '/runs'}) {
  Page<void> page(GoRouterState state, Widget child) =>
      NoTransitionPage<void>(key: state.pageKey, child: child);

  return GoRouter(
    initialLocation: initialLocation,
    errorBuilder: (context, state) => NotFoundPage(path: state.uri.path),
    routes: [
      GoRoute(path: '/', redirect: (context, state) => '/runs'),
      ShellRoute(
        builder: (context, state, child) => AppShell(location: state.uri.path, child: child),
        routes: [
          GoRoute(
            path: '/market',
            pageBuilder: (context, state) => page(
              state,
              MarketPage(date: DateTime.tryParse('${state.uri.queryParameters['date']}T00:00:00Z')),
            ),
          ),
          GoRoute(
            path: '/strategies',
            pageBuilder: (context, state) => page(state, const StrategiesPage()),
            routes: [
              GoRoute(
                path: ':strategyId',
                pageBuilder: (context, state) =>
                    page(state, StrategyPage(strategyId: state.pathParameters['strategyId']!)),
              ),
            ],
          ),
          GoRoute(
            path: '/runs',
            pageBuilder: (context, state) => page(state, const RunsPage()),
            routes: [
              // Before `:runId`, which would match `new` too.
              GoRoute(
                path: 'new',
                pageBuilder: (context, state) => page(
                  state,
                  LaunchPage(
                    strategyId: state.uri.queryParameters['strategy'],
                    costMultiplier: double.tryParse(state.uri.queryParameters['costs'] ?? ''),
                  ),
                ),
              ),
              GoRoute(
                path: ':runId',
                pageBuilder: (context, state) => page(
                  state,
                  RunDetailPage(
                    runId: state.pathParameters['runId']!,
                    profile: RunProfile.parse(state.uri.queryParameters['profile']),
                  ),
                ),
                routes: [
                  GoRoute(
                    path: 'trades/:tradeId',
                    pageBuilder: (context, state) => page(
                      state,
                      TradeReplayPage(
                        runId: state.pathParameters['runId']!,
                        tradeId: state.pathParameters['tradeId']!,
                        profile: RunProfile.parse(state.uri.queryParameters['profile']),
                      ),
                    ),
                  ),
                  GoRoute(
                    path: 'verdict',
                    redirect: (context, state) => '/verdict?run=${state.pathParameters['runId']}',
                  ),
                  // Screen map of the design system; the menu entry is `/diagnostic`.
                  GoRoute(
                    path: 'diagnostic',
                    redirect: (context, state) =>
                        '/diagnostic?run=${state.pathParameters['runId']}',
                  ),
                  GoRoute(
                    path: 'regime',
                    redirect: (context, state) => '/regime?run=${state.pathParameters['runId']}',
                  ),
                ],
              ),
            ],
          ),
          GoRoute(
            path: '/verdict',
            pageBuilder: (context, state) =>
                page(state, VerdictPage(runId: state.uri.queryParameters['run'])),
          ),
          GoRoute(
            path: '/diagnostic',
            pageBuilder: (context, state) =>
                page(state, DiagnosticPage(runId: state.uri.queryParameters['run'])),
          ),
          GoRoute(
            path: '/regime',
            pageBuilder: (context, state) =>
                page(state, RegimePage(runId: state.uri.queryParameters['run'])),
          ),
          GoRoute(
            path: '/compare',
            pageBuilder: (context, state) => page(
              state,
              ComparePage(
                ids: [
                  for (final id in (state.uri.queryParameters['ids'] ?? '').split(','))
                    if (id.trim().isNotEmpty) id.trim(),
                ],
                profile: RunProfile.parse(state.uri.queryParameters['profile']),
              ),
            ),
          ),
          GoRoute(
            path: '/data',
            pageBuilder: (context, state) =>
                page(state, DataPage(instrumentId: state.uri.queryParameters['id'])),
          ),
          GoRoute(
            path: MeasuresPage.path,
            pageBuilder: (context, state) {
              final q = state.uri.queryParameters;
              return page(
                state,
                MeasuresPage(
                  measure: q['mesure'],
                  year: int.tryParse(q['an'] ?? ''),
                  sa: double.tryParse(q['sa'] ?? ''),
                  reading: readingQuery(q),
                ),
              );
            },
          ),
          GoRoute(
            path: DayPage.path,
            pageBuilder: (context, state) {
              final q = state.uri.queryParameters;
              return page(
                state,
                DayPage(
                  instrumentId: q['id'],
                  session: DateTime.tryParse('${q['date']}T00:00:00Z'),
                  reading: readingQuery(q),
                ),
              );
            },
          ),
          GoRoute(
            path: ReviewPage.path,
            pageBuilder: (context, state) {
              final q = state.uri.queryParameters;
              return page(
                state,
                ReviewPage(
                  session: DateTime.tryParse('${q['date']}T00:00:00Z'),
                  instrumentId: q['titre'],
                  day: DateTime.tryParse('${q['jour']}T00:00:00Z'),
                ),
              );
            },
          ),
          GoRoute(
            path: ReplayReviewPage.path,
            pageBuilder: (context, state) =>
                page(state, ReplayReviewPage(id: state.uri.queryParameters['id'])),
          ),
          GoRoute(
            path: BreakoutCheckPage.path,
            pageBuilder: (context, state) =>
                page(state, BreakoutCheckPage(id: state.uri.queryParameters['id'])),
          ),
          GoRoute(
            path: MonthsPage.path,
            pageBuilder: (context, state) {
              final q = state.uri.queryParameters;
              return page(
                state,
                MonthsPage(
                  month: DateTime.tryParse('${q['mois']}-01T00:00:00Z'),
                  reading: readingQuery(q),
                ),
              );
            },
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
