import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/widgets/notice_banner.dart';
import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/kpi.dart';
import '../../../core/widgets/meter_bar.dart';
import '../../../core/widgets/noam_chip.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../data/market_providers.dart';

/// Market health and the funnel of a session (`/market?date=`).
///
/// Mock-up: `docs/design/Entonnoir.dc.html`. The regime is the one of D−1 used at
/// the session; the cascade shows how many stocks each step keeps and, for a sample,
/// why the others fell; the sensitivity of the criteria is in counts only.
class MarketPage extends ConsumerWidget {
  const MarketPage({super.key, this.date});

  /// `?date=YYYY-MM-DD`; the latest session when absent or unknown.
  final DateTime? date;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final sessions = ref.watch(marketSessionsProvider);
    return switch (sessions) {
      AsyncData(:final value) when value.dates.isNotEmpty => _MarketView(
        sessions: value,
        date: value.dates.contains(date) ? date! : value.dates.last,
      ),
      AsyncData() => const PageFrame(
        children: [
          PageHeader(title: 'Marché et entonnoir'),
          Text('Aucune séance calculée.'),
        ],
      ),
      _ => PageFrame(
        children: [
          const PageHeader(title: 'Marché et entonnoir'),
          AsyncView(
            value: sessions,
            onRetry: () => ref.invalidate(marketSessionsProvider),
            data: (_) => const SizedBox.shrink(),
          ),
        ],
      ),
    };
  }
}

class _MarketView extends ConsumerStatefulWidget {
  const _MarketView({required this.sessions, required this.date});

  final MarketSessions sessions;
  final DateTime date;

  @override
  ConsumerState<_MarketView> createState() => _MarketViewState();
}

class _MarketViewState extends ConsumerState<_MarketView> {
  /// Step whose eliminated stocks are shown.
  String? _stage = 'base';

  /// Stock whose checks are shown; the first of the list by default.
  String? _symbol;

  void _go(DateTime d) {
    setState(() => _symbol = null);
    context.go('/market?date=${d.toIso8601String().substring(0, 10)}');
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final dates = widget.sessions.dates;
    final i = dates.indexOf(widget.date);
    final session = ref.watch(marketSessionProvider(widget.date));
    final strategy = widget.sessions.strategy;
    final illustrative = ref.watch(noamApiProvider).isIllustrative;
    final muted = TextStyle(fontSize: 13, color: c.muted);
    return PageFrame(
      children: [
        PageHeader(
          above: Text(
            'Stratégie ${strategy.name} v${strategy.version}'
            '${illustrative ? ' · données d\'illustration' : ''}',
            style: muted,
          ),
          title: 'Séance du ${Fr.longDate(widget.date)}',
          actions: [
            SizedBox(
              width: 170,
              child: DropdownButtonFormField<DateTime>(
                initialValue: widget.date,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Séance'),
                items: [
                  for (final d in dates.reversed)
                    DropdownMenuItem(
                      value: d,
                      child: Text(Fr.date(d), style: context.mono.copyWith(fontSize: 13)),
                    ),
                ],
                onChanged: (d) => d == null ? null : _go(d),
              ),
            ),
            OutlinedButton(
              onPressed: i > 0 ? () => _go(dates[i - 1]) : null,
              child: const Text('‹ Séance précédente'),
            ),
            OutlinedButton(
              onPressed: i < dates.length - 1 ? () => _go(dates[i + 1]) : null,
              child: const Text('Séance suivante ›'),
            ),
          ],
        ),
        if (!widget.sessions.strategyCurrent)
          const NoticeBanner(
            info: true,
            child: Text(
              'Entonnoir calculé avec une autre version de la stratégie : relancez un run '
              '(passe A au moins) pour voir celui de la version actuelle. Les valeurs des '
              'critères sont celles de la version actuelle.',
            ),
          ),
        AsyncView(
          value: session,
          onRetry: () => ref.invalidate(marketSessionProvider(widget.date)),
          data: (s) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 16,
            children: [
              _RegimeTiles(regime: s.regime),
              _Cascade(
                session: s,
                selected: _stage,
                onSelect: (key) => setState(() => _stage = _stage == key ? null : key),
              ),
              _SensitivityPanel(strategyId: strategy.id),
              ResponsiveRow(
                flex: const [3, 2],
                minWidths: const [560, 300],
                children: [
                  _ActionablePanel(
                    stocks: s.actionable,
                    selected: _symbol ?? s.actionable.firstOrNull?.symbol,
                    onSelect: (sym) => setState(() => _symbol = sym),
                  ),
                  if (s.actionable.isNotEmpty)
                    _WhyPanel(
                      stock: s.actionable.firstWhere(
                        (a) => a.symbol == _symbol,
                        orElse: () => s.actionable.first,
                      ),
                    )
                  else
                    const SizedBox.shrink(),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// The SA block at the session: multiplier and the conditions behind it.
class _RegimeTiles extends StatelessWidget {
  const _RegimeTiles({required this.regime});

  final RegimeSnapshot regime;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final r = regime;
    final vixMax = r.vixMax, extMax = r.extensionMax, bad = r.unfavorable, above = r.indicesAbove;
    final vixBad = r.vix == null || (vixMax != null && r.vix! > vixMax);
    final extBad = r.extensionAtr == null || (extMax != null && r.extensionAtr! >= extMax);
    final multiplier = r.sizeMultiplier;
    final macro = r.nextMacro;
    return Semantics(
      label: 'Santé du marché',
      container: true,
      child: KpiWrap(
        minWidth: 190,
        children: [
          KpiTile(
            label: 'Multiplicateur SA',
            // pass A reads the daily part of the SA (D-1); the multiplier itself is set
            // minute by minute in passes B and C
            value: multiplier == null ? 'en séance' : '×${Fr.nbsp}${Fr.compact(multiplier)}',
            sub: bad == null
                ? (r.blocked ? 'Inconnu : entrées bloquées' : 'Conditions inconnues')
                : '$bad condition${bad > 1 ? 's' : ''} défavorable'
                      '${bad > 1 ? 's' : ''} sur ${r.conditions}',
            color: bad == null || bad > 0 ? c.loss : null,
          ),
          KpiTile(
            label: 'VIX',
            value: r.vix == null ? 'inconnu' : Fr.number(r.vix!, decimals: 1),
            sub: vixBad
                ? (r.vix == null
                      ? 'Inconnu : entrées bloquées'
                      : '! Défavorable (> ${_limit(vixMax)})')
                : 'Seuil défavorable > ${_limit(vixMax)}',
            color: vixBad ? c.loss : null,
          ),
          KpiTile(
            label: 'Indices > MM20',
            value: above == null ? 'inconnu' : '$above / ${r.indices.length}',
            sub: r.indices.join(' · '),
            color: above == null || above < 2 ? c.loss : null,
          ),
          KpiTile(
            label: 'Extension SPY',
            value: r.extensionAtr == null
                ? 'inconnue'
                : '${Fr.number(r.extensionAtr!, decimals: 1)}${Fr.nbsp}ATR',
            sub: extBad
                ? '! Défavorable (≥ ${_limit(extMax)})'
                : 'Défavorable à partir de ${_limit(extMax)}',
            color: extBad ? c.loss : null,
          ),
          KpiTile(
            label: 'Prochain événement macro',
            value: macro == null ? '—' : '${macro.event} · ${Fr.shortDay(macro.date)}',
            sub: macro?.blockedSession == null
                ? null
                : 'Entrées bloquées le ${Fr.shortDay(macro!.blockedSession!)}'
                      '${macro.rule == null ? '' : ' (${macro.rule})'}',
          ),
        ],
      ),
    );
  }
}

/// The steps of the funnel, as bars on a log scale; a step opens its eliminated.
class _Cascade extends StatelessWidget {
  const _Cascade({required this.session, required this.selected, required this.onSelect});

  final MarketSession session;
  final String? selected;
  final ValueChanged<String> onSelect;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final stages = session.stages;
    final top = math.log(stages.first.count + 1);
    final current = stages.where((s) => s.key == selected).firstOrNull;
    return Panel(
      title: 'Cascade de l\'entonnoir',
      trailing: Text(
        'Cliquez une étape pour voir les titres éliminés et leur motif',
        style: TextStyle(fontSize: 12, color: c.muted),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 6,
        children: [
          for (final s in stages)
            Semantics(
              button: true,
              selected: s.key == selected,
              child: Material(
                color: s.key == selected ? c.chip : Colors.transparent,
                borderRadius: NoamTokens.borderRadius,
                child: InkWell(
                  borderRadius: NoamTokens.borderRadius,
                  onTap: () => onSelect(s.key),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 44),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      child: LayoutBuilder(
                        builder: (context, constraints) {
                          final wide = constraints.maxWidth >= 640;
                          final label = SizedBox(
                            width: wide ? 150 : null,
                            child: Text(
                              s.label,
                              style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                            ),
                          );
                          final count = SizedBox(
                            width: 64,
                            child: Text(
                              Fr.number(s.count),
                              textAlign: TextAlign.right,
                              style: context.mono.copyWith(
                                fontSize: 13,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          );
                          final bar = MeterBar(
                            fraction: math.log(s.count + 1) / top,
                            color: s.key == 'actionable'
                                ? c.accent
                                : c.accent.withValues(alpha: 0.6),
                          );
                          final note = Text(s.note, style: TextStyle(fontSize: 12, color: c.muted));
                          if (!wide) {
                            return Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              spacing: 4,
                              children: [
                                Row(
                                  children: [
                                    Expanded(child: label),
                                    count,
                                  ],
                                ),
                                bar,
                                note,
                              ],
                            );
                          }
                          return Row(
                            spacing: 12,
                            children: [
                              label,
                              count,
                              Expanded(flex: 3, child: bar),
                              Expanded(flex: 4, child: note),
                            ],
                          );
                        },
                      ),
                    ),
                  ),
                ),
              ),
            ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text('Contribution des scans :', style: TextStyle(fontSize: 12, color: c.muted)),
              for (final (label, n) in session.scanContributions)
                NoamChip('$label · ${Fr.number(n)}'),
            ],
          ),
          if (current != null) ...[
            const SizedBox(height: 6),
            Text(
              current.eliminated.isEmpty
                  ? '${current.label} : pas de titre éliminé à détailler.'
                  : '${current.label} : titres éliminés (échantillon de ${current.eliminated.length})',
              style: Theme.of(context).textTheme.titleSmall,
            ),
            if (current.eliminated.isNotEmpty)
              DataGrid(
                minWidth: 560,
                columns: const [
                  GridColumn('Titre', flex: 12),
                  GridColumn('Critère', flex: 30),
                  GridColumn('Règle', flex: 40),
                  GridColumn('Verdict', flex: 18),
                ],
                rows: [
                  for (final e in current.eliminated)
                    for (final f in e.failed)
                      GridRow(
                        cells: [
                          Text(e.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                          Text('${f.id} · ${f.label}'),
                          Text(
                            f.when ?? '—',
                            style: context.mono.copyWith(fontSize: 12, color: c.muted),
                          ),
                          VerdictText(f.verdict),
                        ],
                      ),
                ],
              ),
          ],
        ],
      ),
    );
  }
}

/// A verdict with its sign and colour: `✓ VRAI`, `✗ FAUX`, `? INCONNU`.
class VerdictText extends StatelessWidget {
  const VerdictText(this.verdict, {super.key});

  final Verdict verdict;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final (mark, color) = switch (verdict) {
      Verdict.isTrue => ('✓', c.accent),
      Verdict.isFalse => ('✗', c.loss),
      Verdict.unknown => ('?', c.loss),
      Verdict.notApplicable => ('–', c.muted),
    };
    return Text(
      '$mark ${verdict.label}',
      style: TextStyle(fontSize: 12, color: color, fontWeight: FontWeight.w600),
    );
  }
}

class _SensitivityPanel extends ConsumerWidget {
  const _SensitivityPanel({required this.strategyId});

  final String strategyId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final sensitivity = ref.watch(funnelSensitivityProvider(strategyId));
    final period = sensitivity.value;
    return Panel(
      title: period == null
          ? 'Sensibilité des critères'
          : 'Trop sévère ou trop laxiste ? Sensibilité des critères '
                '(${period.from.year} – ${period.to.year})',
      trailing: Text(
        'Comptes de titres uniquement, aucune performance : on calibre sans regarder les gains',
        style: TextStyle(fontSize: 12, color: c.muted),
      ),
      child: AsyncView(
        value: sensitivity,
        onRetry: () => ref.invalidate(funnelSensitivityProvider(strategyId)),
        data: (s) => DataGrid(
          minWidth: 760,
          columns: const [
            GridColumn('Critère', flex: 22),
            GridColumn('Seuil actuel', flex: 18),
            GridColumn('Seul critère en échec', flex: 16, numeric: true),
            GridColumn('ACTIONNABLE si relâché', flex: 16, numeric: true),
            GridColumn('Proposition', flex: 28),
          ],
          rows: [
            for (final item in s.items)
              GridRow(
                cells: [
                  Text(
                    '${item.label} ${item.id}',
                    style: const TextStyle(fontWeight: FontWeight.w500),
                  ),
                  Text(item.threshold),
                  Text(Fr.percent(item.soleFailure, decimals: 0)),
                  Text('${s.actionableMedian} → ${item.actionableMedianRelaxed}'),
                  if (item.note != null)
                    Text(item.note!, style: TextStyle(color: c.muted))
                  else
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton(
                        onPressed: () => context.go('/strategies/$strategyId'),
                        child: const Text('Essayer dans une variante'),
                      ),
                    ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _ActionablePanel extends StatelessWidget {
  const _ActionablePanel({required this.stocks, required this.selected, required this.onSelect});

  final List<ActionableStock> stocks;
  final String? selected;
  final ValueChanged<String> onSelect;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: 'Liste ACTIONNABLE · ${stocks.length} titre${stocks.length > 1 ? 's' : ''}, classés',
      child: stocks.isEmpty
          ? Text('Aucun titre ACTIONNABLE à cette séance.', style: TextStyle(color: c.muted))
          : DataGrid(
              minWidth: 820,
              columns: const [
                GridColumn('Rang', flex: 6, numeric: true),
                GridColumn('Titre', flex: 9),
                GridColumn('Scans', flex: 18),
                GridColumn('EXT50', flex: 8, numeric: true),
                GridColumn('ADR20', flex: 9, numeric: true),
                GridColumn('RS25', flex: 9, numeric: true),
                GridColumn('Pivot', flex: 10, numeric: true),
                GridColumn('Base', flex: 14),
                GridColumn('Résultats', flex: 17),
              ],
              rows: [
                for (final s in stocks)
                  GridRow(
                    selected: s.symbol == selected,
                    onTap: () => onSelect(s.symbol),
                    semanticLabel: 'Voir pourquoi ${s.symbol} est retenu',
                    cells: [
                      Text('${s.rank}'),
                      Text(s.symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
                      Text(s.scans.join(', ')),
                      Text(_or(s.ext50, (v) => Fr.number(v, decimals: 1))),
                      Text(_or(s.adr20, (v) => Fr.percent(v / 100))),
                      Text(
                        _or(s.rs25, (v) => Fr.percent(v / 100, decimals: 0, signed: true)),
                        style: TextStyle(color: c.signed(s.rs25 ?? 0)),
                      ),
                      Text(_or(s.pivot, Fr.price)),
                      Text(_base(s)),
                      Text(
                        s.earningsDate == null
                            ? 'Inconnue'
                            : '${Fr.date(s.earningsDate!)} · ${s.earningsForm}',
                        style: s.earningsDate == null ? TextStyle(color: c.loss) : null,
                      ),
                    ],
                  ),
              ],
            ),
    );
  }
}

/// The rules of a retained stock with their values (EXE-007).
class _WhyPanel extends StatelessWidget {
  const _WhyPanel({required this.stock});

  final ActionableStock stock;

  String _value(RuleCheck check) {
    final v = check.value;
    if (v is! num) return '$v';
    return switch (check.unit) {
      'ratio' => Fr.percent(v, decimals: 0, signed: true),
      '%' => Fr.percent(v / 100),
      'séances' => '${Fr.number(v)}${Fr.nbsp}séances',
      _ => Fr.compact(v, maxDecimals: 1),
    };
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Panel(
      title: '${stock.symbol} · pourquoi il est retenu',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          for (final check in stock.checks)
            Row(
              spacing: 10,
              children: [
                Expanded(child: Text(check.label, style: const TextStyle(fontSize: 13))),
                Text(_value(check), style: context.mono.copyWith(fontSize: 13)),
                SizedBox(width: 96, child: VerdictText(check.verdict)),
              ],
            ),
          Text(
            'Un INCONNU sur un filtre obligatoire bloque l\'entrée (EXE-007).',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
        ],
      ),
    );
  }
}

String _limit(double? v) => v == null ? '?' : Fr.compact(v);

String _or(double? v, String Function(double) show) => v == null ? '—' : show(v);

String _base(ActionableStock s) {
  final n = s.baseSessions, depth = s.baseDepthAdr;
  if (n == null) return '—';
  return depth == null
      ? '$n${Fr.nbsp}s.'
      : '$n${Fr.nbsp}s. · ${Fr.number(depth, decimals: 1)}${Fr.nbsp}ADR';
}
