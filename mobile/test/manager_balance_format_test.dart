import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';

void main() {
  test('formats finite numeric balances to two decimal places', () {
    expect(formatCashboxBalance(125), '125.00');
    expect(formatCashboxBalance('125.5'), '125.50');
  });

  test('rejects null, malformed, and non-finite balances', () {
    expect(formatCashboxBalance(null), isNull);
    expect(formatCashboxBalance('not-a-number'), isNull);
    expect(formatCashboxBalance(double.nan), isNull);
    expect(formatCashboxBalance(double.infinity), isNull);
    expect(formatCashboxBalance(true), isNull);
  });
}
