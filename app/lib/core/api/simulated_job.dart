import 'dart:math' as math;

import '../format/fr_format.dart';
import 'models.dart';

/// Progress of a backtest job, simulated for the fake API: the three passes over the
/// sessions of the request, counters in the proportions of the P1-09 run, a partial
/// equity from a seeded random walk. Illustrative, not computed.
class SimulatedJob {
  SimulatedJob({required this.request, required this.runId, required this.jobId, this.steps = 60});

  final RunRequest request;
  final String runId;
  final String jobId;

  /// Messages until the end; one per tick.
  final int steps;

  bool _cancelled = false;

  void cancel() => _cancelled = true;

  /// Sessions (weekdays) of the measured periods, warm-up excluded.
  int get sessions {
    final last = switch (request.touched.last) {
      ResearchPeriod.train => request.train.to,
      ResearchPeriod.test => request.test.to,
      ResearchPeriod.validation => request.validation.to,
    };
    var n = 0;
    for (var d = request.train.from; !d.isAfter(last); d = d.add(const Duration(days: 1))) {
      if (d.weekday <= DateTime.friday) n++;
    }
    return n;
  }

  Stream<JobProgress> run(Duration tick) async* {
    final total = sessions;
    final rnd = math.Random(runId.hashCode);
    final equity = <double>[];
    var value = request.capital;
    final log = <String>[];
    String at(int step) {
      final s = (step * tick.inMilliseconds / 1000).round();
      return '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';
    }

    log.add(
      '${at(0)} run #$runId créé : ${request.touched.map((p) => p.label).join(' + ')}, '
      '${Fr.number(total)} séances, coûts ×${Fr.compact(request.costMultiplier)}',
    );
    if (request.unlockValidation) {
      log.add('${at(0)} validation déverrouillée (--unlock-validation), journalisé');
    }
    for (var step = 0; step <= steps; step++) {
      if (step > 0) await Future<void>.delayed(tick);
      if (_cancelled) {
        log.add('${at(step)} run annulé');
        yield _message(step, total, equity, log, RunStatus.cancelled);
        return;
      }
      final f = step / steps;
      final b = ((f - 0.2) / 0.65).clamp(0.0, 1.0);
      if (b > 0) {
        while (equity.length < (b * 60).round()) {
          value *= 1 + (rnd.nextDouble() - 0.46) * 0.02;
          equity.add(value);
        }
      }
      if (step == (steps * 0.2).round()) {
        log.add('${at(step)} passe A terminée : ${Fr.number(total)} séances');
      }
      if (step > (steps * 0.2).round() && step < (steps * 0.85).round() && step % 8 == 0) {
        final session = (b * total).round();
        log.add(
          '${at(step)} passe B : séance ${Fr.number(session)} / ${Fr.number(total)} · '
          '${Fr.date(_sessionDate(session))}',
        );
      }
      if (step == (steps * 0.85).round()) log.add('${at(step)} passe B terminée');
      if (step == steps) log.add('${at(step)} passe C terminée, run enregistré');
      yield _message(
        step,
        total,
        equity,
        log,
        step == steps ? RunStatus.succeeded : RunStatus.running,
      );
    }
  }

  DateTime _sessionDate(int session) {
    var d = request.train.from;
    var n = 0;
    while (n < session) {
      d = d.add(const Duration(days: 1));
      if (d.weekday <= DateTime.friday) n++;
    }
    return d;
  }

  JobProgress _message(
    int step,
    int total,
    List<double> equity,
    List<String> log,
    RunStatus status,
  ) {
    final f = step / steps;
    final a = (f / 0.2).clamp(0.0, 1.0);
    final b = ((f - 0.2) / 0.65).clamp(0.0, 1.0);
    final c = ((f - 0.85) / 0.15).clamp(0.0, 1.0);
    PhaseState state(double p) =>
        p >= 1 ? PhaseState.done : (p > 0 ? PhaseState.running : PhaseState.waiting);
    final session = (b * total).round();
    final perSecond = total / (steps * 0.65) * 4;
    return JobProgress(
      jobId: jobId,
      runId: runId,
      status: status,
      progress: f,
      remaining: status == RunStatus.running
          ? Duration(seconds: ((1 - f) * request.engine.secondsPerRun(total)).round())
          : null,
      phases: [
        PhaseProgress(
          key: 'a',
          label: 'Passe A · entonnoir daily',
          state: state(a),
          progress: a,
          detail: '${Fr.number((a * total).round())} / ${Fr.number(total)} séances',
        ),
        PhaseProgress(
          key: 'b',
          label: 'Passe B · chemins intraday',
          state: state(b),
          progress: b,
          detail: b == 0
              ? 'lecture des barres minute des candidats'
              : 'séance ${Fr.number(session)} / ${Fr.number(total)} · '
                    '${Fr.number(perSecond, decimals: 1)} séances / s',
        ),
        PhaseProgress(
          key: 'c',
          label: 'Passe C · portefeuille',
          state: state(c),
          progress: c,
          detail: 'hard rules, tailles, coûts, paliers DD',
        ),
      ],
      counters: {
        'signals': (session * 4.9).round(),
        'trades': (session * 0.19 * (0.4 + 0.6 * c)).round(),
        'hard_rule_refusals': (session * 0.31 * c).round(),
        'non_executions': (session * 0.04 * c).round(),
      },
      equity: [...equity],
      log: [...log],
    );
  }
}

extension on EngineMode {
  /// Rough duration of a whole run, for the remaining time (P1-09 timings).
  double secondsPerRun(int sessions) => switch (this) {
    EngineMode.fast => sessions * 1.0,
    EngineMode.reference => sessions * 6.0,
  };
}
