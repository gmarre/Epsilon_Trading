import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/equity_chart.dart';
import '../../../core/charts/trade_chart.dart';
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/data_grid.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../runs/data/runs_providers.dart';
import '../lightweight/lwc_chart_view.dart';

/// Run whose data feed the prototype.
const _labRunId = '128';

/// Prototype of P1-15: the same data drawn by Syncfusion (Flutter widget) and by
/// TradingView Lightweight Charts (JS library in a platform view). Decision: ADR 0018.
class ChartsLabPage extends ConsumerWidget {
  const ChartsLabPage({super.key, this.autoStress});

  /// Starts the load test with this many bars (`?stress=20000`), for measurements.
  final int? autoStress;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = context.noam;
    final trades = ref.watch(runTradesProvider((runId: _labRunId, profile: null)));
    final equity = ref.watch(runEquityProvider((runId: _labRunId, profile: null)));
    return PageFrame(
      children: [
        PageHeader(
          title: 'Labo graphiques',
          below: Text(
            'Prototype P1-15 : mêmes données dans Syncfusion (widget Flutter) et dans '
            'TradingView Lightweight Charts (bibliothèque JavaScript intégrée). '
            'Décision consignée dans l\'ADR 0018. Données d\'illustration du run #$_labRunId.',
            style: TextStyle(color: c.muted),
          ),
        ),
        AsyncView(
          value: trades,
          data: (all) {
            final best = all
                .where((t) => !t.shadow)
                .reduce((a, b) => a.resultR >= b.resultR ? a : b);
            return _TradeComparison(trade: best);
          },
        ),
        AsyncView(
          value: equity,
          data: (points) => _EquityComparison(points: points),
        ),
        _StressTest(autoSize: autoStress),
      ],
    );
  }
}

Map<String, Object?> _lwcOptions(NoamColors c) => {
  'layout': {
    'background': {'type': 'solid', 'color': cssColor(c.panel)},
    'textColor': cssColor(c.muted),
    'fontFamily': "'JetBrains Mono', ui-monospace, monospace",
    'fontSize': 11,
    'panes': {'separatorColor': cssColor(c.line)},
  },
  'grid': {
    'vertLines': {'visible': false},
    'horzLines': {'color': cssColor(c.line, alpha: 0.5)},
  },
  'rightPriceScale': {'borderColor': cssColor(c.line)},
  // Default minimum bar spacing (0.5 px) cannot fit 1 826 sessions in ~500 px: fitContent()
  // would then show only the last ~2 years.
  'timeScale': {'borderColor': cssColor(c.line), 'minBarSpacing': 0.001},
  'localization': {'locale': 'fr-FR', 'dateFormat': 'yyyy-MM-dd'},
};

Map<String, Object?> _lwcCandleOptions(NoamColors c) => {
  'upColor': cssColor(c.gain),
  'downColor': cssColor(c.loss),
  'wickUpColor': cssColor(c.gain),
  'wickDownColor': cssColor(c.loss),
  'borderVisible': false,
};

/// Builds a [LwcChartSpec] only when its inputs change (the view redraws on a new spec).
class _SpecCache {
  Object? _key;
  LwcChartSpec? _spec;

  LwcChartSpec get(Object key, LwcChartSpec Function() build) {
    if (_spec == null || _key != key) {
      _key = key;
      _spec = build();
    }
    return _spec!;
  }
}

class _TradeComparison extends ConsumerStatefulWidget {
  const _TradeComparison({required this.trade});

  final Trade trade;

  @override
  ConsumerState<_TradeComparison> createState() => _TradeComparisonState();
}

class _TradeComparisonState extends ConsumerState<_TradeComparison> {
  final _cache = _SpecCache();

  @override
  Widget build(BuildContext context) {
    final t = widget.trade;
    final bars = ref.watch(barsProvider((instrumentId: t.instrumentId, tf: Timeframe.d1)));
    final title = '${t.symbol} · ${Fr.r(t.resultR, decimals: 1)} · daily';
    return AsyncView(
      value: bars,
      data: (series) {
        final c = context.noam;
        final spec = _cache.get((series, c), () => _tradeSpec(c, series.bars, t));
        return ResponsiveRow(
          flex: const [1, 1],
          minWidths: const [420, 420],
          children: [
            Panel(
              title: 'Syncfusion · $title',
              child: TradeChart(bars: series.bars, trade: t),
            ),
            Panel(
              title: 'Lightweight Charts · $title',
              child: LwcChartView(spec: spec, height: 300),
            ),
          ],
        );
      },
    );
  }

  static LwcChartSpec _tradeSpec(NoamColors c, List<Bar> bars, Trade t) {
    String day(DateTime d) => Fr.date(d);
    return LwcChartSpec(
      options: _lwcOptions(c),
      priceFormatter: (p) => Fr.price(p),
      series: [
        LwcSeries(
          type: LwcSeriesType.candlestick,
          options: _lwcCandleOptions(c),
          data: [
            for (final b in bars)
              {'time': day(b.time), 'open': b.open, 'high': b.high, 'low': b.low, 'close': b.close},
          ],
          priceLines: [
            {
              'price': t.entryPrice,
              'color': cssColor(c.accent),
              'lineWidth': 1,
              'lineStyle': 2,
              'title': 'Entrée',
            },
            {
              'price': t.initialStop,
              'color': cssColor(c.loss),
              'lineWidth': 1,
              'lineStyle': 2,
              'title': 'Stop initial',
            },
          ],
          markers: [
            {
              'time': day(t.entryTime),
              'position': 'belowBar',
              'shape': 'arrowUp',
              'color': cssColor(c.accent),
              'text': 'Entrée',
            },
            {
              'time': day(t.exitTime),
              'position': 'aboveBar',
              'shape': 'arrowDown',
              'color': cssColor(c.text),
              'text': 'Sortie',
            },
          ],
        ),
      ],
    );
  }
}

class _EquityComparison extends StatefulWidget {
  const _EquityComparison({required this.points});

  final List<EquityPoint> points;

  @override
  State<_EquityComparison> createState() => _EquityComparisonState();
}

class _EquityComparisonState extends State<_EquityComparison> {
  final _cache = _SpecCache();

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final spec = _cache.get((widget.points, c), () => _equitySpec(c, widget.points));
    final title = 'equity, SPY et drawdown · ${Fr.number(widget.points.length)} séances';
    return ResponsiveRow(
      flex: const [1, 1],
      minWidths: const [420, 420],
      children: [
        Panel(
          title: 'Syncfusion · $title',
          child: EquityChart(points: widget.points, animate: false),
        ),
        Panel(
          title: 'Lightweight Charts · $title',
          child: LwcChartView(spec: spec, height: 304),
        ),
      ],
    );
  }

  static LwcChartSpec _equitySpec(NoamColors c, List<EquityPoint> points) {
    List<Map<String, Object?>> line(double Function(EquityPoint p) value) => [
      for (final p in points) {'time': Fr.date(p.date), 'value': value(p)},
    ];
    return LwcChartSpec(
      options: _lwcOptions(c),
      priceFormatter: (p) => Fr.number(p, decimals: p.abs() >= 100 ? 0 : 1),
      paneHeights: const {1: 80},
      series: [
        LwcSeries(
          type: LwcSeriesType.line,
          options: {'color': cssColor(c.muted), 'lineWidth': 1, 'title': 'SPY'},
          data: line((p) => p.benchmark),
        ),
        LwcSeries(
          type: LwcSeriesType.line,
          options: {'color': cssColor(c.accent), 'lineWidth': 2, 'title': 'Stratégie'},
          data: line((p) => p.equity),
        ),
        LwcSeries(
          type: LwcSeriesType.baseline,
          pane: 1,
          options: {
            'baseValue': {'type': 'price', 'price': 0},
            'topLineColor': 'rgba(0, 0, 0, 0)',
            'topFillColor1': 'rgba(0, 0, 0, 0)',
            'topFillColor2': 'rgba(0, 0, 0, 0)',
            'bottomLineColor': cssColor(c.loss),
            'bottomFillColor1': cssColor(c.loss, alpha: 0.35),
            'bottomFillColor2': cssColor(c.loss, alpha: 0.35),
            'lineWidth': 1,
          },
          data: line((p) => p.drawdown * 100),
        ),
      ],
    );
  }
}

/// Load test: N synthetic 5-minute candles drawn by each library in turn.
class _StressTest extends StatefulWidget {
  const _StressTest({this.autoSize});

  final int? autoSize;

  @override
  State<_StressTest> createState() => _StressTestState();
}

enum _Stage { idle, syncfusion, lightweight, done }

class _StressTestState extends State<_StressTest> {
  static const _sizes = [2000, 20000, 100000];

  int _size = 20000;
  _Stage _stage = _Stage.idle;
  List<Bar> _bars = const [];
  LwcChartSpec? _lwcSpec;
  final _watch = Stopwatch();
  final _results = <(int, String, Duration)>[];

  @override
  void initState() {
    super.initState();
    if (widget.autoSize case final n?) {
      _size = n;
      WidgetsBinding.instance.addPostFrameCallback((_) => _start());
    }
  }

  void _start() {
    final bars = _syntheticBars(_size);
    _watch
      ..reset()
      ..start();
    setState(() {
      _bars = bars;
      _lwcSpec = null;
      _stage = _Stage.syncfusion;
    });
  }

  void _syncfusionDone() {
    _watch.stop();
    _record('Syncfusion', _watch.elapsed);
    final c = context.noam;
    setState(() {
      _stage = _Stage.lightweight;
      _lwcSpec = LwcChartSpec(
        options: _lwcOptions(c),
        series: [
          LwcSeries(
            type: LwcSeriesType.candlestick,
            options: _lwcCandleOptions(c),
            data: [
              for (final b in _bars)
                {
                  'time': b.time.millisecondsSinceEpoch ~/ 1000,
                  'open': b.open,
                  'high': b.high,
                  'low': b.low,
                  'close': b.close,
                },
            ],
          ),
        ],
      );
    });
  }

  void _lightweightDone(Duration elapsed) {
    _record('Lightweight Charts', elapsed);
    if (mounted) setState(() => _stage = _Stage.done);
  }

  void _record(String library, Duration elapsed) {
    _results.add((_bars.length, library, elapsed));
    // Read by the headless measurement (Chrome console), see ADR 0018.
    debugPrint('LAB_STRESS bars=${_bars.length} library=$library ms=${elapsed.inMilliseconds}');
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final busy = _stage == _Stage.syncfusion || _stage == _Stage.lightweight;
    return Panel(
      title: 'Test de charge · bougies 5 min synthétiques',
      trailing: Wrap(
        spacing: 10,
        runSpacing: 10,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          SegmentedButton<int>(
            showSelectedIcon: false,
            segments: [for (final n in _sizes) ButtonSegment(value: n, label: Text(Fr.number(n)))],
            selected: {_size},
            onSelectionChanged: busy ? null : (s) => setState(() => _size = s.single),
          ),
          FilledButton(onPressed: busy ? null : _start, child: const Text('Lancer')),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          Text(
            '20 000 bougies ≈ un an de barres 5 min. Temps mesuré de la création du graphique '
            'à la première image (Syncfusion : construction et peinture Flutter ; '
            'Lightweight Charts : création, données et première animation). Les deux tournent '
            'l\'un après l\'autre.',
            style: TextStyle(fontSize: 12, color: c.muted),
          ),
          if (_results.isNotEmpty)
            DataGrid(
              columns: const [
                GridColumn('Bougies', numeric: true),
                GridColumn('Bibliothèque', flex: 2),
                GridColumn('Première image', numeric: true),
              ],
              rows: [
                for (final (n, lib, d) in _results.reversed)
                  GridRow(
                    cells: [
                      Text(Fr.number(n)),
                      Text(lib),
                      Text(
                        '${Fr.number(d.inMilliseconds)} ms',
                        style: context.mono.copyWith(fontSize: 13),
                      ),
                    ],
                  ),
              ],
            ),
          if (_stage != _Stage.idle && _bars.isNotEmpty)
            ResponsiveRow(
              flex: const [1, 1],
              minWidths: const [420, 420],
              children: [
                TradeChart(
                  key: ValueKey(('sf', _bars)),
                  bars: _bars,
                  trade: null,
                  height: 260,
                  animate: false,
                  onFirstFrame: _syncfusionDone,
                ),
                if (_lwcSpec case final spec?)
                  LwcChartView(spec: spec, height: 260, onRendered: _lightweightDone)
                else
                  const SizedBox(height: 260, child: Center(child: CircularProgressIndicator())),
              ],
            ),
        ],
      ),
    );
  }

  static List<Bar> _syntheticBars(int n) {
    final rnd = math.Random(42);
    final bars = <Bar>[];
    var day = DateTime.utc(2024, 1, 2);
    var close = 100.0;
    while (bars.length < n) {
      if (day.weekday <= DateTime.friday) {
        // 78 bars from 09:30 New York (14:30 UTC in winter; the offset does not matter here).
        for (var k = 0; k < 78 && bars.length < n; k++) {
          final open = close;
          close = math.max(1, open * (1 + (rnd.nextDouble() - 0.5) * 0.004));
          bars.add(
            Bar(
              time: day.add(Duration(hours: 14, minutes: 30 + 5 * k)),
              open: open,
              high: math.max(open, close) * (1 + rnd.nextDouble() * 0.001),
              low: math.min(open, close) * (1 - rnd.nextDouble() * 0.001),
              close: close,
              volume: 1000 + rnd.nextInt(5000),
            ),
          );
        }
      }
      day = day.add(const Duration(days: 1));
    }
    return bars;
  }
}
