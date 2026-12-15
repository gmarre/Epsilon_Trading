import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../runs/data/runs_providers.dart';
import '../domain/comparison.dart';

/// Runs to compare: `ids` comma separated, in order, all on the same [profile] (D77); the
/// reference profile of the first run when null.
typedef ComparisonKey = ({String ids, RunProfile? profile});

/// The runs that can be compared, those without figures ([skipped]) and those without the
/// profile asked for ([withoutProfile]). [profiles]: those found among the runs.
typedef ComparisonData = ({
  List<ComparedRun> runs,
  List<String> skipped,
  List<String> withoutProfile,
  RunProfile? profile,
  RunProfile? reference,
  List<RunProfile> profiles,
});

final comparisonProvider = FutureProvider.autoDispose.family<ComparisonData, ComparisonKey>((
  ref,
  key,
) async {
  // `GET /runs/compare` sorts out the runs with figures; equity and trades per run
  final comparison = await ref
      .watch(noamApiProvider)
      .compareRuns(key.ids.split(',').where((s) => s.isNotEmpty).toList());
  final reference = comparison.runs.firstOrNull?.reference?.profile;
  final profile = key.profile ?? reference;
  final found = {for (final r in comparison.runs) ...r.profiles.map((p) => p.profile)};
  final runs = <ComparedRun>[];
  final without = <String>[];
  for (final detail in comparison.runs) {
    final id = detail.summary.id;
    final results = detail.results(profile);
    if (results == null) {
      without.add(id);
      continue;
    }
    final ProfileKey source = (runId: id, profile: profile);
    final (equity, trades) = await (
      ref.watch(runEquityProvider(source).future),
      ref.watch(runTradesProvider(source).future),
    ).wait;
    runs.add(
      ComparedRun(
        summary: detail.summary,
        metrics: results.metrics,
        equity: equity,
        // Trades played « à blanc » (D76) are not results: not compared.
        trades: [
          for (final t in trades)
            if (!t.shadow) t,
        ],
      ),
    );
  }
  return (
    runs: runs,
    skipped: [for (final s in comparison.skipped) s.id],
    withoutProfile: without,
    profile: profile,
    reference: reference,
    profiles: [
      for (final p in RunProfile.values)
        if (found.contains(p)) p,
    ],
  );
});
