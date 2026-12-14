/// Wall-clock time in New York (America/New_York) of a UTC instant.
///
/// The API stores and sends instants in UTC; trading screens show them in market
/// time. US rules in force since 2007: daylight time from the second Sunday of March
/// at 02:00 to the first Sunday of November at 02:00 (local time). The data start in
/// 2016, so earlier rules are not needed.
///
/// The result is a UTC-flagged [DateTime] whose fields are the New York wall clock:
/// format it, do not compare it with real instants.
DateTime newYorkWallClock(DateTime instant) {
  final utc = instant.toUtc();
  final start = _nthSunday(utc.year, DateTime.march, 2).add(const Duration(hours: 7));
  final end = _nthSunday(utc.year, DateTime.november, 1).add(const Duration(hours: 6));
  final daylight = !utc.isBefore(start) && utc.isBefore(end);
  return utc.subtract(Duration(hours: daylight ? 4 : 5));
}

DateTime _nthSunday(int year, int month, int nth) {
  final first = DateTime.utc(year, month);
  final toSunday = (DateTime.sunday - first.weekday) % 7;
  return first.add(Duration(days: toSunday + 7 * (nth - 1)));
}
