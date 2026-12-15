import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/format/fr_format.dart';

void main() {
  const thin = Fr.thinNbsp;
  const nb = Fr.nbsp;

  test('the no-break spaces are not plain ones', () {
    expect(nb.codeUnits, [0xa0]);
    expect(thin.codeUnits, [0x202f]);
  });

  group('Fr.number', () {
    test('groups thousands with a narrow no-break space and uses a decimal comma', () {
      expect(Fr.number(5120), '5${thin}120');
      expect(Fr.number(1234567.891, decimals: 2), '1${thin}234${thin}567,89');
      expect(Fr.number(999), '999');
    });

    test('writes negative values with a true minus sign', () {
      expect(Fr.number(-11.8, decimals: 1), '−11,8');
    });

    test('signs positive values on request, never zero', () {
      expect(Fr.number(0.31, decimals: 2, signed: true), '+0,31');
      expect(Fr.number(0.001, decimals: 2, signed: true), '0,00');
      expect(Fr.number(-0.001, decimals: 2), '0,00');
    });
  });

  test('units are separated by a no-break space', () {
    expect(Fr.r(0.31), '+0,31${nb}R');
    expect(Fr.r(-1), '−1,00${nb}R');
    expect(Fr.percent(0.106, signed: true), '+10,6$nb%');
    expect(Fr.percent(0.41, decimals: 0), '41$nb%');
    expect(Fr.usd(10000), '10${thin}000$nb\$');
    expect(Fr.price(84.1), '84,10');
  });

  test('dates are DD/MM/YYYY, times to the minute', () {
    expect(Fr.date(DateTime.utc(2024, 5, 4)), '04/05/2024');
    expect(Fr.month(DateTime.utc(2024, 5, 4)), '05/2024');
    expect(Fr.dateTime(DateTime.utc(2024, 5, 14, 9, 7)), '14/05/2024 09:07');
  });

  test('market times are in New York time with the zone written', () {
    // 13:47 UTC on 14 May 2024 is 09:47 in New York (daylight time).
    expect(Fr.marketDateTime(DateTime.utc(2024, 5, 14, 13, 47)), '14/05/2024 09:47${nb}NY');
  });

  test('compact numbers keep only the decimals they need', () {
    expect(Fr.compact(20), '20');
    expect(Fr.compact(2.5), '2,5');
    expect(Fr.compact(0.6), '0,6');
    expect(Fr.compact(20000000), '20${thin}000${thin}000');
  });

  test('durations for a progress line', () {
    expect(Fr.duration(const Duration(seconds: 45)), '45${nb}s');
    expect(Fr.duration(const Duration(seconds: 200)), '3${nb}min 20${nb}s');
    expect(Fr.duration(const Duration(minutes: 65)), '1${nb}h 05${nb}min');
  });
}
