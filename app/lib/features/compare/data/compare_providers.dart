import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../runs/data/runs_providers.dart';
import '../domain/comparison.dart';

/// Runs of `ids` (comma separated, in order) that can be compared: succeeded ones only.
final comparisonProvider = FutureProvider.autoDispose
    .family<({List<ComparedRun> runs, List<String> skipped}), String>((ref, ids) async {
      final runs = <ComparedRun>[];
      final skipped = <String>[];
      for (final id in ids.split(',').where((s) => s.isNotEmpty)) {
        final detail = await ref.watch(runDetailProvider(id).future);
        final metrics = detail.metrics;
        if (metrics == null) {
          skipped.add(id);
          continue;
        }
        final (equity, trades) = await (
          ref.watch(runEquityProvider(id).future),
          ref.watch(runTradesProvider(id).future),
        ).wait;
        runs.add(
          ComparedRun(summary: detail.summary, metrics: metrics, equity: equity, trades: trades),
        );
      }
      return (runs: runs, skipped: skipped);
    });
