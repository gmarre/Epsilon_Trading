import 'package:flutter_test/flutter_test.dart';
import 'package:noam_app/core/format/fr_format.dart';

void main() {
  const thin = Fr.thinNbsp;
  const nb = Fr.nbsp;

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

  test('dates are ISO, times to the minute', () {
    expect(Fr.date(DateTime.utc(2024, 5, 4)), '2024-05-04');
    expect(Fr.dateTime(DateTime.utc(2024, 5, 14, 9, 7)), '2024-05-14 09:07');
  });
}
