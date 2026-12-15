import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../runs/domain/setup_labels.dart';
import '../data/replay_providers.dart';
import 'replay_view.dart';

/// A trade played again in candles (`/runs/128/trades/0042`, ADR 0103): the stops as a
/// staircase with their quantities, the sales, and the follow-up under the MM10 (D80).
class TradeReplayPage extends ConsumerWidget {
  const TradeReplayPage({super.key, required this.runId, required this.tradeId, this.profile});

  final String runId;
  final String tradeId;
  final RunProfile? profile;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final key = (runId: runId, tradeId: tradeId, profile: profile);
    final replay = ref.watch(tradeReplayProvider(key));
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final above = _Breadcrumb(runId: runId, tradeId: tradeId, profile: profile);
    if (replay.error case final NoamApiException e
        when e is NotFoundException || e is NotServedException) {
      return PageFrame(
        children: [
          PageHeader(above: above, title: 'Trade $tradeId'),
          NoticeBanner(info: true, child: Text(e.message)),
        ],
      );
    }
    return PageFrame(
      children: [
        AsyncView(
          value: replay,
          onRetry: () => ref.invalidate(tradeReplayProvider(key)),
          data: (r) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 16,
            children: [
              _Header(replay: r, above: above),
              if (illustrative)
                const NoticeBanner(
                  info: true,
                  child: Text(
                    'Données d\'illustration : bougies fabriquées, gestion jouée selon les '
                    'principales règles de la version 0.7.1. Ce n\'est pas un trade du moteur.',
                  ),
                ),
              // Another trade starts from its own steps.
              ReplayView(key: ValueKey('${r.runId}/${r.trade.tradeId}'), replay: r),
            ],
          ),
        ),
      ],
    );
  }
}

class _Breadcrumb extends StatelessWidget {
  const _Breadcrumb({required this.runId, required this.tradeId, this.profile});

  final String runId;
  final String tradeId;
  final RunProfile? profile;

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(fontSize: 13, color: context.noam.muted);
    Widget link(String label, String to) => Semantics(
      link: true,
      child: InkWell(
        onTap: () => context.go(to),
        child: Text(label, style: muted.copyWith(decoration: TextDecoration.underline)),
      ),
    );
    return Wrap(
      children: [
        link('Backtests', '/runs'),
        Text(' › ', style: muted),
        link(
          'Run #$runId',
          profile == null ? '/runs/$runId' : '/runs/$runId?profile=${profile!.wire}',
        ),
        Text(' › Trade $tradeId', style: muted),
      ],
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.replay, required this.above});

  final TradeReplay replay;
  final Widget above;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final t = replay.trade;
    return PageHeader(
      above: above,
      title: t.symbol,
      titleSuffix: setupLabel(t.setup),
      below: Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          NoamChip(Fr.r(t.resultR), color: t.isNeutral ? null : c.signed(t.resultR)),
          NoamChip('Sortie : ${t.exitReason}'),
          NoamChip('Entrée ${Fr.marketDateTime(t.entryTime)} à ${Fr.price(t.entryPrice)}'),
          NoamChip('${Fr.number(t.shares)} actions · 1${Fr.nbsp}R = ${Fr.price(replay.rPrice)}'),
          NoamChip('${t.holdingSessions} séance${t.holdingSessions > 1 ? 's' : ''}'),
        ],
      ),
    );
  }
}
