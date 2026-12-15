import 'package:material_ui/material_ui.dart';

import '../../../core/api/models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/panel.dart';
import '../domain/replay_timeline.dart';
import 'replay_view.dart' show cursorLabel;

/// Shares held, result taken, and the stop orders in force at the cursor.
class PositionPanel extends StatelessWidget {
  const PositionPanel({super.key, required this.timeline, required this.cursor});

  final ReplayTimeline timeline;
  final ReplayCursor cursor;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final replay = timeline.replay;
    final held = timeline.heldAt(cursor);
    final orders = timeline.stopsAt(cursor);
    final covered = orders.where((o) => !o.software).fold(0, (s, o) => s + o.qty);
    final price = timeline.priceAt(cursor);
    final realized = timeline.realizedAt(cursor);
    final small = TextStyle(fontSize: 12, color: c.muted);
    Widget figure(String label, String value, [Color? color]) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 2,
      children: [
        Text(label, style: small),
        Text(
          value,
          style: context.mono.copyWith(fontSize: 15, fontWeight: FontWeight.w600, color: color),
        ),
      ],
    );
    return Panel(
      title: 'Position et stops',
      trailing: Text(cursorLabel(timeline, cursor), style: small),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          Wrap(
            spacing: 28,
            runSpacing: 10,
            children: [
              figure('Actions détenues', '${Fr.number(held)} / ${Fr.number(replay.trade.shares)}'),
              if (price != null)
                figure(
                  'Dernier cours',
                  '${Fr.price(price)} (${Fr.r(replay.inR(price), decimals: 1)})',
                ),
              figure(
                'Déjà réalisé',
                Fr.r(realized),
                realized.abs() < 0.005 ? null : c.signed(realized),
              ),
            ],
          ),
          if (orders.isEmpty)
            Text(
              cursor.sees(replay.trade.entryTime)
                  ? 'Position soldée : plus aucun stop.'
                  : 'Pas encore de position.',
              style: small,
            )
          else ...[
            DataGrid(
              minWidth: 400,
              columns: const [
                GridColumn('Stop', flex: 10, numeric: true),
                GridColumn('En R', flex: 10, numeric: true),
                GridColumn('Actions', flex: 9, numeric: true),
                GridColumn('Tranches', flex: 11),
                GridColumn('Type', flex: 22),
              ],
              rows: [
                for (final o in orders)
                  GridRow(
                    cells: [
                      Text(Fr.price(o.price)),
                      Text(Fr.r(replay.inR(o.price))),
                      Text(Fr.number(o.qty)),
                      Text(o.tranches.join(' + ')),
                      Text(
                        o.software ? '${o.kind.label} (logiciel)' : o.kind.label,
                        maxLines: 2,
                        softWrap: true,
                      ),
                    ],
                  ),
              ],
            ),
            Text(
              covered == held
                  ? 'Les stops chez le courtier couvrent les ${Fr.number(held)} actions détenues. '
                        'Les stops au même prix forment un seul ordre (D80).'
                  : 'Attention : les stops chez le courtier couvrent ${Fr.number(covered)} actions '
                        'sur ${Fr.number(held)} détenues.',
              style: covered == held ? small : small.copyWith(color: c.loss),
            ),
          ],
        ],
      ),
    );
  }
}

/// The events of the trade seen so far; a tap goes back to one of them.
class JournalPanel extends StatelessWidget {
  const JournalPanel({
    super.key,
    required this.timeline,
    required this.cursor,
    required this.onTap,
  });

  final ReplayTimeline timeline;
  final ReplayCursor cursor;
  final void Function(ReplayEvent) onTap;

  static String _detail(TradeReplay r, ReplayEvent e) => [
    if (e.qty != null) '×${Fr.nbsp}${Fr.number(e.qty!)}',
    if (e.price case final p?) ...[
      'à ${Fr.price(p)}',
      if (e.kind.sale) Fr.r(r.inR(p)),
    ] else if (e.stop case final s?)
      'à ${Fr.price(s)}',
  ].join(' · ');

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final small = TextStyle(fontSize: 12, color: c.muted);
    final figures = context.mono.copyWith(fontSize: 12);
    final seen = timeline.eventsAt(cursor);
    final left = timeline.replay.events.length - seen.length;
    final s = left > 1 ? 's' : '';
    return Panel(
      title: 'Journal du trade',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          if (seen.isEmpty)
            Text('Pas encore d\'événement.', style: small)
          else
            DataGrid(
              minWidth: 480,
              columns: const [
                GridColumn('New York', flex: 16),
                GridColumn('Événement', flex: 22),
                GridColumn('Détail', flex: 22),
                GridColumn('Reste', flex: 8, numeric: true),
              ],
              rows: [
                for (final (i, e) in seen.indexed)
                  GridRow(
                    selected: i == seen.length - 1,
                    onTap: () => onTap(e),
                    semanticLabel: 'Aller à : ${e.kind.label}',
                    cells: [
                      Text(Fr.dayTime(newYorkWallClock(e.time)), style: figures),
                      Text(e.kind.label, maxLines: 2, softWrap: true),
                      Text(
                        _detail(timeline.replay, e),
                        style: figures,
                        maxLines: 2,
                        softWrap: true,
                      ),
                      Text(Fr.number(e.remaining)),
                    ],
                  ),
              ],
            ),
          if (left > 0)
            Text('$left événement$s à venir, caché$s jusqu\'à leur heure.', style: small),
        ],
      ),
    );
  }
}

/// The follow-up under the moving average (D80), one row per session it was armed for.
class FollowPanel extends StatelessWidget {
  const FollowPanel({
    super.key,
    required this.timeline,
    required this.cursor,
    required this.average,
  });

  final ReplayTimeline timeline;
  final ReplayCursor cursor;
  final String average;

  @override
  Widget build(BuildContext context) {
    final small = TextStyle(fontSize: 12, color: context.noam.muted);
    final rows = timeline.followAt(cursor);
    String price(double? v) => v == null ? '—' : Fr.price(v);
    return Panel(
      title: 'Suivi sous la $average (D80)',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          Text(
            'Quand le trade est free et clôture sous la $average, rien n\'est vendu le soir. Le '
            'lendemain, après la bougie 09:30–09:35, le logiciel tient un stop un tick sous son '
            'plus bas jusqu\'à la clôture. Les stops chez le courtier ne bougent pas.',
            style: small,
          ),
          if (rows.isEmpty)
            Text('Aucune séance suivie jusqu\'ici.', style: small)
          else
            DataGrid(
              minWidth: 900,
              columns: [
                const GridColumn('Clôture sous la moyenne', flex: 17),
                const GridColumn('Clôture', flex: 9, numeric: true),
                GridColumn(average, flex: 9, numeric: true),
                const GridColumn('Séance suivie', flex: 13),
                const GridColumn('Plus bas 09:30–09:35', flex: 16, numeric: true),
                const GridColumn('Stop logiciel', flex: 11, numeric: true),
                const GridColumn('Résultat', flex: 27),
              ],
              rows: [
                for (final f in rows)
                  GridRow(
                    cells: [
                      Text(Fr.shortDay(f.signalSession)),
                      Text(Fr.price(f.signalClose)),
                      Text(Fr.price(f.signalAverage)),
                      Text(Fr.shortDay(f.session)),
                      Text(_rangeOver(f) ? price(f.openingLow) : '…'),
                      Text(_rangeOver(f) ? price(f.stop) : '…'),
                      Text(_outcome(f)),
                    ],
                  ),
              ],
            ),
        ],
      ),
    );
  }

  bool _running(FollowedSession f) => f.session == cursor.session && cursor.until != null;

  /// The opening range is known once the bar after it has begun.
  bool _rangeOver(FollowedSession f) {
    if (!_running(f)) return true;
    final bars = timeline.barsOf(f.session);
    return bars.length > 1 && cursor.sees(bars[1].time);
  }

  /// Known at the sale, or at the end of the session.
  String _outcome(FollowedSession f) {
    final sold = f.outcome == FollowOutcome.hit && cursor.sees(timeline.replay.trade.exitTime);
    return _running(f) && !sold ? 'séance en cours' : f.outcome.label;
  }
}
