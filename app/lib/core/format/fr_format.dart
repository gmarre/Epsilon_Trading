/// French number formatting for the interface.
///
/// Decimal comma, narrow no-break space between thousands, true minus sign (U+2212)
/// and a no-break space before units: `+0,31 R`, `−11,8 %`, `10 000 $`.
abstract final class Fr {
  static const minus = '−';
  static const nbsp = ' ';
  static const thinNbsp = ' ';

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

  /// Result in R, always signed: `+0,31 R`.
  static String r(num value, {int decimals = 2}) =>
      '${number(value, decimals: decimals, signed: true)}${nbsp}R';

  /// A ratio (0.106) as a percentage: `10,6 %`.
  static String percent(num ratio, {int decimals = 1, bool signed = false}) =>
      '${number(ratio * 100, decimals: decimals, signed: signed)}$nbsp%';

  /// Amount in US dollars: `10 000 $`.
  static String usd(num value, {int decimals = 0}) => '${number(value, decimals: decimals)}$nbsp\$';

  /// A price: `84,12`.
  static String price(num value) => number(value, decimals: 2);

  /// A session date: `2024-05-14`.
  static String date(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${_two(d.month)}-${_two(d.day)}';

  /// Date and time to the minute: `2024-05-14 09:47`.
  static String dateTime(DateTime d) => '${date(d)} ${_two(d.hour)}:${_two(d.minute)}';

  static String _two(int v) => v.toString().padLeft(2, '0');
}
