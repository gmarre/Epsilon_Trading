import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../domain/json_schema.dart';

final strategiesProvider = FutureProvider.autoDispose<List<StrategySummary>>(
  (ref) => ref.watch(noamApiProvider).listStrategies(),
);

final strategyProvider = FutureProvider.autoDispose.family<StrategyDetail, String>(
  (ref, id) => ref.watch(noamApiProvider).getStrategy(id),
);

/// The schema of the format, read once.
final strategySchemaProvider = FutureProvider<SchemaNode>(
  (ref) async => SchemaNode.root(await ref.watch(noamApiProvider).getStrategySchema()),
);
