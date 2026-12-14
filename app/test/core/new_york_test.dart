import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/time/new_york.dart';

void main() {
  DateTime ny(String utc) => newYorkWallClock(DateTime.parse(utc));

  test('summer and winter offsets', () {
    expect(ny('2024-05-14T13:47:00Z'), DateTime.utc(2024, 5, 14, 9, 47));
    expect(ny('2024-01-10T14:30:00Z'), DateTime.utc(2024, 1, 10, 9, 30));
  });

  test('daylight time starts on the second Sunday of March at 02:00', () {
    // 2024-03-10: 02:00 EST is 07:00 UTC; the clock jumps to 03:00 EDT.
    expect(ny('2024-03-10T06:59:00Z'), DateTime.utc(2024, 3, 10, 1, 59));
    expect(ny('2024-03-10T07:00:00Z'), DateTime.utc(2024, 3, 10, 3, 0));
  });

  test('daylight time ends on the first Sunday of November at 02:00', () {
    // 2024-11-03: 02:00 EDT is 06:00 UTC; the clock goes back to 01:00 EST.
    expect(ny('2024-11-03T05:59:00Z'), DateTime.utc(2024, 11, 3, 1, 59));
    expect(ny('2024-11-03T06:00:00Z'), DateTime.utc(2024, 11, 3, 1, 0));
  });

  test('a month starting on a Sunday (March 2026)', () {
    // 2026-03-01 is a Sunday: the second Sunday is March 8.
    expect(ny('2026-03-08T06:59:00Z'), DateTime.utc(2026, 3, 8, 1, 59));
    expect(ny('2026-03-08T07:00:00Z'), DateTime.utc(2026, 3, 8, 3, 0));
  });

  test('a local instant is converted from its UTC value', () {
    final instant = DateTime.utc(2024, 7, 1, 13, 35);
    expect(newYorkWallClock(instant.toLocal()), DateTime.utc(2024, 7, 1, 9, 35));
  });
}
