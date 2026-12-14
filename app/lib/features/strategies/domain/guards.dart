import 'json_schema.dart';

/// Result of a guard rail of the strategy editor.
enum GuardLevel { ok, warning, error, info }

class GuardCheck {
  const GuardCheck(this.level, this.text);

  final GuardLevel level;
  final String text;
}

/// Checks the editor can do without the server: the schema, the D62 periods (in
/// order, without overlap), the scope against the universe, the trial budget.
/// Hard rules need `config/hard_rules.yaml`: the server checks them (P1-14).
List<GuardCheck> strategyGuards(Json doc, {required List<SchemaIssue> issues, int? trialsUsed}) {
  final out = <GuardCheck>[
    if (issues.isEmpty)
      const GuardCheck(GuardLevel.ok, 'Conforme au schéma du format')
    else
      GuardCheck(
        GuardLevel.error,
        issues.length == 1
            ? '1 problème à corriger dans les réglages'
            : '${issues.length} problèmes à corriger dans les réglages',
      ),
  ];

  final periods = _map(_map(doc['research'])?['periods']);
  if (periods != null) {
    final names = ['train', 'test', 'validation'];
    final bounds = <(DateTime, DateTime)?>[for (final n in names) _period(_map(periods[n]))];
    if (bounds.any((b) => b == null)) {
      out.add(const GuardCheck(GuardLevel.error, 'Périodes incomplètes ou dates invalides'));
    } else {
      var ordered = true;
      for (var i = 0; i < bounds.length; i++) {
        final (from, to) = bounds[i]!;
        if (from.isAfter(to)) ordered = false;
        if (i > 0 && !bounds[i - 1]!.$2.isBefore(from)) ordered = false;
      }
      out.add(
        ordered
            ? const GuardCheck(GuardLevel.ok, 'Les périodes se suivent sans se chevaucher')
            : const GuardCheck(
                GuardLevel.error,
                'Les périodes doivent se suivre sans se chevaucher : entraînement, test, validation',
              ),
      );
    }
  }

  final scope = _map(doc['meta'])?['scope'];
  final universe = _map(doc['universe'])?['type'];
  if (scope != null && universe != null) {
    final consistent =
        (scope == 'multi' && universe == 'us_equities') ||
        (scope == 'mono' && universe == 'fixed_symbols');
    out.add(
      consistent
          ? const GuardCheck(GuardLevel.ok, 'Portée et univers cohérents')
          : const GuardCheck(
              GuardLevel.error,
              'Portée multi : univers us_equities ; portée mono : univers fixed_symbols',
            ),
    );
  }

  final maxTrials = _map(doc['research'])?['max_trials'];
  if (trialsUsed != null && maxTrials is int) {
    final left = maxTrials - trialsUsed;
    out.add(
      GuardCheck(
        left > 0 ? GuardLevel.warning : GuardLevel.error,
        left > 0
            ? 'Essais restants avant la limite : $left sur $maxTrials'
            : 'Limite d\'essais atteinte ($maxTrials)',
      ),
    );
  }

  out.add(
    const GuardCheck(
      GuardLevel.info,
      'Hard rules : vérifiées par le serveur (POST /strategies/validate, P1-14)',
    ),
  );
  return out;
}

Json? _map(Object? v) => v is Map<String, Object?> ? v : null;

(DateTime, DateTime)? _period(Json? p) {
  if (p == null) return null;
  final from = DateTime.tryParse('${p['from']}');
  final to = DateTime.tryParse('${p['to']}');
  return from == null || to == null ? null : (from, to);
}
