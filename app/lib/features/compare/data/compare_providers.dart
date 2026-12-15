import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../runs/data/runs_providers.dart';
import '../domain/comparison.dart';

/// Runs of `ids` (comma separated, in order) that can be compared: succeeded ones only.
final comparisonProvider = FutureProvider.autoDispose
    .family<({List<ComparedRun> runs, List<String> skipped}), String>((ref, ids) async {
      // `GET /runs/compare` sorts out the runs with figures; equity and trades per run
      final comparison = await ref
          .watch(noamApiProvider)
          .compareRuns(ids.split(',').where((s) => s.isNotEmpty).toList());
      final runs = <ComparedRun>[];
      for (final detail in comparison.runs) {
        final id = detail.summary.id;
        final (equity, trades) = await (
          ref.watch(runEquityProvider(id).future),
          ref.watch(runTradesProvider(id).future),
        ).wait;
        runs.add(
          ComparedRun(
            summary: detail.summary,
            metrics: detail.metrics!,
            equity: equity,
            // Trades played « à blanc » (D76) are not results: not compared.
            trades: [
              for (final t in trades)
                if (!t.shadow) t,
            ],
          ),
        );
      }
      return (runs: runs, skipped: [for (final s in comparison.skipped) s.id]);
    });
