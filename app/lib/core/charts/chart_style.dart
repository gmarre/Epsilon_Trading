import 'package:intl/intl.dart' show DateFormat;
import 'package:material_ui/material_ui.dart';
import 'package:syncfusion_flutter_charts/charts.dart';

import '../format/fr_format.dart';
import '../theme/noam_colors.dart';

/// Axis styling shared by the Syncfusion charts, from the design tokens.
abstract final class ChartStyle {
  static TextStyle labels(NoamColors c) => TextStyle(
    fontFamily: NoamTokens.monoFamily,
    fontFamilyFallback: NoamTokens.monoFallback,
    fontSize: 11,
    color: c.muted,
    fontFeatures: const [FontFeature.tabularFigures()],
  );

  static MajorGridLines grid(NoamColors c) =>
      MajorGridLines(width: 1, color: c.line.withValues(alpha: 0.5));

  /// Value axis on the right, French number labels.
  static NumericAxis valueAxis(
    NoamColors c, {
    String Function(num value)? format,
    List<PlotBand> plotBands = const [],
    bool visible = true,
    double? minimum,
    double? maximum,
    double? interval,
    double? labelsExtent,
  }) {
    return NumericAxis(
      isVisible: visible,
      labelsExtent: labelsExtent,
      opposedPosition: true,
      minimum: minimum,
      maximum: maximum,
      interval: interval,
      axisLine: const AxisLine(width: 0),
      majorTickLines: const MajorTickLines(size: 0),
      majorGridLines: grid(c),
      plotBands: plotBands,
      labelStyle: labels(c),
      axisLabelFormatter: (details) => ChartAxisLabel(
        format == null
            ? Fr.number(details.value, decimals: _decimals(details.value))
            : format(details.value),
        labels(c),
      ),
    );
  }

  /// Time axis of sessions: `2024` when the labels are years, `05/2024` for months,
  /// the full date (DD/MM/YYYY) below that.
  static DateTimeAxis dateAxis(
    NoamColors c, {
    bool visible = true,
    List<PlotBand> plotBands = const [],
  }) => DateTimeAxis(
    isVisible: visible,
    plotBands: plotBands,
    axisLine: AxisLine(color: c.line),
    majorTickLines: const MajorTickLines(size: 0),
    majorGridLines: const MajorGridLines(width: 0),
    labelStyle: labels(c),
    axisLabelFormatter: (details) => ChartAxisLabel(_dateLabel(details), labels(c)),
  );

  /// Session axis without gaps for weekends and holidays (candlesticks). Its label
  /// formatter receives a category index, not a date: the format goes through
  /// [DateFormat] instead (numeric pattern, no locale data needed).
  static DateTimeCategoryAxis sessionAxis(NoamColors c) => DateTimeCategoryAxis(
    axisLine: AxisLine(color: c.line),
    majorTickLines: const MajorTickLines(size: 0),
    majorGridLines: const MajorGridLines(width: 0),
    labelStyle: labels(c),
    labelIntersectAction: AxisLabelIntersectAction.hide,
    dateFormat: DateFormat('dd/MM/yyyy'),
  );

  static String _dateLabel(AxisLabelRenderDetails details) {
    final d = DateTime.fromMillisecondsSinceEpoch(details.value.toInt(), isUtc: true);
    return switch (details.currentDateTimeIntervalType) {
      DateTimeIntervalType.years => '${d.year}',
      DateTimeIntervalType.months => Fr.month(d),
      _ => Fr.date(d),
    };
  }

  static int _decimals(num v) => v.abs() >= 100 || v == v.roundToDouble() ? 0 : 2;
}
