import '../time/new_york.dart';

/// French formatting for the interface (docs/design/DESIGN_SYSTEM.md §1).
///
/// Decimal comma, narrow no-break space between thousands, true minus sign (U+2212),
/// a no-break space before units (`+0,31 R`, `−11,8 %`, `10 000 $`), dates DD/MM/YYYY
/// and market times in New York time with the zone written out.
abstract final class Fr {
  static const minus = '−';

  /// Written as escapes: a plain space looks the same and lets a unit wrap alone.
  static const nbsp = '\u00a0';
  static const thinNbsp = '\u202f';

  /// Suffix of a market time: the zone is always written (design system §1).
  static const nyZone = 'NY';

  /// [value] with [decimals] digits. [signed] adds `+` to positive values.
  /// A value that rounds to zero never gets a sign.
  static String number(num value, {int decimals = 0, bool signed = false}) {
    final fixed = value.abs().toStringAsFixed(decimals);
    final parts = fixed.split('.');
    final intPart = parts[0];
    final grouped = StringBuffer();
    for (var i = 0; i < intPart.length; i++) {
      if (i > 0 && (intPart.length - i) % 3 == 0) grouped.write(thinNbsp);
      grouped.write(intPart[i]);
    }
    final body = parts.length > 1 ? '$grouped,${parts[1]}' : grouped.toString();
    final isZero = double.parse(fixed) == 0;
    if (isZero) return body;
    if (value < 0) return '$minus$body';
    return signed ? '+$body' : body;
  }

  /// A number with as many decimals as it needs, up to [maxDecimals]: `2,5`, `20`.
  static String compact(num value, {int maxDecimals = 4, bool signed = false}) {
    var decimals = 0;
    while (decimals < maxDecimals &&
        (value * _pow10(decimals)).roundToDouble() != value * _pow10(decimals)) {
      decimals++;
    }
    return number(value, decimals: decimals, signed: signed);
  }

  /// Result in R, always signed: `+0,31 R`.
  static String r(num value, {int decimals = 2}) =>
      '${number(value, decimals: decimals, signed: true)}${nbsp}R';

  /// A ratio (0.106) as a percentage: `10,6 %`.
  static String percent(num ratio, {int decimals = 1, bool signed = false}) =>
      '${number(ratio * 100, decimals: decimals, signed: signed)}$nbsp%';

  /// A profit factor; the backend sends 999 when no trade lost (ADR 0028).
  static String profitFactor(double value) => value >= 999 ? '∞' : number(value, decimals: 2);

  /// Amount in US dollars: `10 000 $`.
  static String usd(num value, {int decimals = 0}) => '${number(value, decimals: decimals)}$nbsp\$';

  /// Amount in euros: `25 000 €`.
  static String eur(num value, {int decimals = 0}) => '${number(value, decimals: decimals)}$nbsp€';

  /// A price: `84,12`.
  static String price(num value) => number(value, decimals: 2);

  /// A calendar date: `14/05/2024`.
  static String date(DateTime d) =>
      '${_two(d.day)}/${_two(d.month)}/${d.year.toString().padLeft(4, '0')}';

  static const _weekdays = [
    'lundi',
    'mardi',
    'mercredi',
    'jeudi',
    'vendredi',
    'samedi',
    'dimanche',
  ];
  static const _months = [
    'janvier',
    'février',
    'mars',
    'avril',
    'mai',
    'juin',
    'juillet',
    'août',
    'septembre',
    'octobre',
    'novembre',
    'décembre',
  ];

  /// A session in words: `vendredi 11 décembre 2026`.
  static String longDate(DateTime d) =>
      '${_weekdays[d.weekday - 1]} ${d.day} ${_months[d.month - 1]} ${d.year}';

  /// A near date with its weekday: `mer. 16/12`.
  static String shortDay(DateTime d) =>
      '${_weekdays[d.weekday - 1].substring(0, 3)}. ${_two(d.day)}/${_two(d.month)}';

  /// A month: `05/2024`.
  static String month(DateTime d) => '${_two(d.month)}/${d.year}';

  /// Time to the minute: `09:47`.
  static String time(DateTime d) => '${_two(d.hour)}:${_two(d.minute)}';

  /// Date and time to the minute, as given: `14/05/2024 09:47`.
  static String dateTime(DateTime d) => '${date(d)} ${time(d)}';

  /// Day and time without the year, where space is short: `14/05 09:47`.
  static String dayTime(DateTime d) => '${_two(d.day)}/${_two(d.month)} ${time(d)}';

  /// A UTC instant in New York market time, zone written: `14/05/2024 09:47 NY`.
  static String marketDateTime(DateTime instant) =>
      '${dateTime(newYorkWallClock(instant))}$nbsp$nyZone';

  /// A duration for a progress line: `45 s`, `3 min 20 s`, `1 h 05 min`.
  static String duration(Duration d) {
    final s = d.inSeconds;
    if (s < 60) return '$s${nbsp}s';
    if (s < 3600) return '${s ~/ 60}${nbsp}min ${_two(s % 60)}${nbsp}s';
    return '${s ~/ 3600}${nbsp}h ${_two((s % 3600) ~/ 60)}${nbsp}min';
  }

  static String _two(int v) => v.toString().padLeft(2, '0');

  static double _pow10(int n) {
    var p = 1.0;
    for (var i = 0; i < n; i++) {
      p *= 10;
    }
    return p;
  }
}
