import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/models.dart';
import '../../../core/charts/price_chart.dart' show niceStep;
import '../../../core/format/fr_format.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/time/new_york.dart';

/// A price drawn across the session: the line of the owner at this session, the close and the
/// high of the day before, the low of the day so far, the stop.
typedef IntradayLevel = ({double price, String name, Color color, bool dashed});

/// Where candles and prices are. The whole session has a place from the start, empty after the
/// last revealed candle; the prices span what is shown only.
class IntradayScale {
  IntradayScale(this.bars, this.slots, this.size, {Iterable<double> prices = const []}) {
    for (final p in [
      for (final b in bars) ...[b.low, b.high],
      ...prices,
    ]) {
      low = math.min(low, p);
      high = math.max(high, p);
    }
    if (low > high) low = high = 0;
    final span = math.max(high - low, math.max(high.abs() * 0.004, 0.01));
    low -= span * 0.06;
    high += span * 0.06;
    _span = high - low;
  }

  final List<Bar> bars;
  final int slots;
  final Size size;
  double low = double.infinity, high = double.negativeInfinity;
  late final double _span;

  static const axis = 46.0, names = 92.0, volume = 30.0, times = 16.0;

  double get width => size.width - axis - names;
  double get bottom => size.height - times - volume - 4;
  double get slot => width / slots;
  double x(num i) => (i + 0.5) * slot;
  double y(double price) => 4 + (high - price) / _span * (bottom - 4);
  double priceAt(double dy) => high - (dy - 4) / (bottom - 4) * _span;

  /// The revealed candle under [dx], none before the first.
  int? barAt(double dx) =>
      bars.isEmpty ? null : (dx / slot - 0.5).round().clamp(0, bars.length - 1);
}

/// The session after a ready setup in 5-minute candles, as far as revealed (D88, level 2). While
/// [onPick] is given, a click takes a revealed candle and a price inside it.
class IntradayChart extends StatelessWidget {
  const IntradayChart({
    super.key,
    required this.bars,
    required this.slots,
    this.levels = const [],
    this.entry,
    this.onPick,
    this.height = 380,
  });

  final List<Bar> bars;
  final int slots;
  final List<IntradayLevel> levels;

  /// The candle and price of the entry, chosen or kept.
  final (int, double)? entry;
  final void Function(int index, double price)? onPick;
  final double height;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final size = Size(constraints.maxWidth, height);
      final prices = [for (final l in levels) l.price, ?entry?.$2];
      final scale = IntradayScale(bars, slots, size, prices: prices);
      Widget chart = RepaintBoundary(
        child: CustomPaint(
          size: size,
          painter: _IntradayPainter(
            scale: scale,
            levels: levels,
            entry: entry,
            colors: context.noam,
            mono: context.mono,
          ),
        ),
      );
      final pick = onPick;
      if (pick != null && bars.isNotEmpty) {
        chart = MouseRegion(
          cursor: SystemMouseCursors.precise,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTapUp: (d) {
              final i = scale.barAt(d.localPosition.dx);
              if (i != null) pick(i, scale.priceAt(d.localPosition.dy));
            },
            child: chart,
          ),
        );
      }
      return SizedBox(height: height, child: chart);
    },
  );
}

class _IntradayPainter extends CustomPainter {
  _IntradayPainter({
    required this.scale,
    required this.levels,
    required this.entry,
    required this.colors,
    required this.mono,
  });

  final IntradayScale scale;
  final List<IntradayLevel> levels;
  final (int, double)? entry;
  final NoamColors colors;
  final TextStyle mono;

  @override
  void paint(Canvas canvas, Size size) {
    final s = scale, bars = s.bars, x = s.x, y = s.y;

    void text(String words, Offset at, {Color? color, bool centre = false}) {
      final painter = TextPainter(
        text: TextSpan(
          text: words,
          style: mono.copyWith(fontSize: 10, color: color ?? colors.muted),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      painter.paint(canvas, at + Offset(centre ? -painter.width / 2 : 0, -painter.height / 2));
      painter.dispose();
    }

    // What is still to come: a place, never a candle.
    canvas.drawRect(
      Rect.fromLTRB(bars.length * s.slot, 0, s.width, size.height - IntradayScale.times),
      Paint()..color = colors.chip,
    );

    final grid = Paint()..color = colors.line.withValues(alpha: 0.5);
    final step = niceStep((s.high - s.low) / 5);
    for (var v = (s.low / step).ceil() * step; v <= s.high; v += step) {
      canvas.drawLine(Offset(0, y(v)), Offset(s.width, y(v)), grid);
      text(Fr.number(v, decimals: step < 1 ? 2 : 0), Offset(s.width + 6, y(v)));
    }

    // Hours of the session: every 90 minutes from 09:30, known before any candle.
    final base = size.height - IntradayScale.times;
    for (var k = 0; k < s.slots; k += 18) {
      final minutes = 9 * 60 + 30 + 5 * k;
      final label = '${minutes ~/ 60}:${(minutes % 60).toString().padLeft(2, '0')}';
      canvas.drawLine(Offset(x(k) - s.slot / 2, 0), Offset(x(k) - s.slot / 2, base), grid);
      text(
        label,
        Offset(x(k) - s.slot / 2 + 2, base + IntradayScale.times / 2),
        color: colors.muted,
      );
    }

    final body = math.max(1.0, s.slot * 0.66);
    final most = bars.fold(1, (m, b) => math.max(m, b.volume));
    for (final (i, b) in bars.indexed) {
      final up = b.close >= b.open;
      final paint = Paint()..color = up ? colors.gain : colors.loss;
      canvas
        ..drawRect(
          Rect.fromLTRB(
            x(i) - body / 2,
            base - b.volume / most * IntradayScale.volume,
            x(i) + body / 2,
            base,
          ),
          Paint()..color = colors.line,
        )
        ..drawLine(Offset(x(i), y(b.high)), Offset(x(i), y(b.low)), paint);
      final top = y(math.max(b.open, b.close)), end = y(math.min(b.open, b.close));
      canvas.drawRect(
        Rect.fromLTRB(x(i) - body / 2, top, x(i) + body / 2, math.max(end, top + 1)),
        paint,
      );
    }

    final names = <(double, String, Color)>[];
    canvas
      ..save()
      ..clipRect(Rect.fromLTRB(0, 0, s.width, s.bottom + 2));
    for (final l in levels) {
      final paint = Paint()
        ..color = l.color
        ..strokeWidth = 1.5;
      final at = y(l.price);
      if (l.dashed) {
        for (var d = 0.0; d < s.width; d += 7) {
          canvas.drawLine(Offset(d, at), Offset(math.min(d + 4, s.width), at), paint);
        }
      } else {
        canvas.drawLine(Offset(0, at), Offset(s.width, at), paint);
      }
      names.add((at, '${l.name} ${Fr.number(l.price, decimals: 2)}', l.color));
    }
    if (entry case (final i, final price)?) {
      final at = Offset(x(i), y(price));
      canvas
        ..drawCircle(at, 6, Paint()..color = colors.accent)
        ..drawCircle(
          at,
          6,
          Paint()
            ..color = colors.panel
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.5,
        );
      names.add((at.dy, 'entrée ${Fr.number(price, decimals: 2)}', colors.accent));
    }
    canvas.restore();

    names.sort((a, b) => a.$1.compareTo(b.$1));
    final at = [for (final n in names) n.$1.clamp(6.0, s.bottom)];
    for (var i = 1; i < at.length; i++) {
      at[i] = math.max(at[i], at[i - 1] + 12);
    }
    for (var i = at.length - 1, most = s.bottom; i >= 0; i--, most -= 12) {
      at[i] = math.min(at[i], most);
    }
    for (final (i, n) in names.indexed) {
      text(n.$2, Offset(s.width + IntradayScale.axis, at[i]), color: n.$3);
    }
  }

  @override
  bool shouldRepaint(_IntradayPainter old) =>
      !listEquals(old.scale.bars, scale.bars) ||
      old.scale.size != scale.size ||
      !listEquals(old.levels, levels) ||
      old.entry != entry ||
      old.colors != colors;
}

/// New York time of a 5-minute candle: « 09:45 ».
String marketTime(DateTime instant) => Fr.time(newYorkWallClock(instant));
