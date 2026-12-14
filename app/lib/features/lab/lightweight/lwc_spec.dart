import 'package:material_ui/material_ui.dart';

/// Series types of TradingView Lightweight Charts 5 (names of the JS definitions).
enum LwcSeriesType {
  candlestick('CandlestickSeries'),
  line('LineSeries'),
  area('AreaSeries'),
  baseline('BaselineSeries'),
  histogram('HistogramSeries');

  const LwcSeriesType(this.jsName);
  final String jsName;
}

/// A series and its data, in the library's JSON format (`time`, `value`, OHLC…).
@immutable
class LwcSeries {
  const LwcSeries({
    required this.type,
    required this.data,
    this.options = const {},
    this.priceLines = const [],
    this.markers = const [],
    this.pane = 0,
  });

  final LwcSeriesType type;
  final List<Map<String, Object?>> data;
  final Map<String, Object?> options;
  final List<Map<String, Object?>> priceLines;
  final List<Map<String, Object?>> markers;

  /// Pane index (0 = main pane), e.g. the drawdown below the equity.
  final int pane;
}

/// Everything needed to draw a chart. Compared by identity: build it once per data set.
class LwcChartSpec {
  const LwcChartSpec({
    required this.options,
    required this.series,
    this.priceFormatter,
    this.paneHeights = const {},
  });

  final Map<String, Object?> options;
  final List<LwcSeries> series;

  /// Price labels (the library formats with a decimal point by default).
  final String Function(double price)? priceFormatter;

  /// Height in pixels of the panes other than the main one.
  final Map<int, int> paneHeights;
}

/// CSS colour of a Flutter colour, for the library's options.
String cssColor(Color c, {double? alpha}) {
  int ch(double v) => (v * 255).round();
  return 'rgba(${ch(c.r)}, ${ch(c.g)}, ${ch(c.b)}, ${alpha ?? c.a})';
}
