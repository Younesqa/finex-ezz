import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/financial_statement_screen.dart';
import 'package:mobile/services/financial_report_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _account(String code, String amount) => {
  'account_code': code,
  'account_name': 'Account $code',
  'amount_usd': amount,
};

Map<String, dynamic> _sheet({
  String payable = '100.0000',
  String difference = '0.0000',
}) => {
  'branch_name': 'الخليل',
  'as_of': '2026-12-25T00:00:00Z',
  'assets': [_account('1100', '1102.5000'), _account('1999', '0.0000')],
  'liabilities': [_account('2100', payable)],
  'equity': [_account('3100', '1000.0000')],
  'accumulated_result': '2.5000',
  'total_assets': '1102.5000',
  'total_liabilities': payable,
  'total_equity': '1002.5000',
  'difference': difference,
};

Map<String, dynamic> _income({String net = '2.7000'}) => {
  'branch_name': 'الخليل',
  'created_from': '2026-12-01T00:00:00Z',
  'created_to': '2026-12-25T00:00:00Z',
  'revenue': [_account('4100', '2.8000')],
  'expenses': [_account('5500', '0.1000')],
  'total_revenue': '2.8000',
  'total_expenses': '0.1000',
  'net_result': net,
};

void main() {
  tearDown(FinExSession.clear);

  Future<RecordingApi> open(
    WidgetTester tester,
    FutureOr<http.Response> Function(http.Request request) answer, {
    bool sheet = true,
  }) async {
    final api = await RecordingApi.signIn(answer);
    final service = FinancialReportService(apiClient: api.client);
    await showScreen(
      tester,
      sheet
          ? FinancialStatementScreen.balanceSheet(service: service)
          : FinancialStatementScreen.income(service: service),
    );
    return api;
  }

  /// The amount in the same row as [label].
  void shows(String label, String amount) => expect(
    find.descendant(
      of: find.ancestor(of: find.text(label), matching: find.byType(Row)).first,
      matching: find.text(amount),
    ),
    findsOneWidget,
    reason: label,
  );

  testWidgets('the balance sheet shows the amounts of the server', (
    tester,
  ) async {
    final api = await open(tester, (_) => jsonReply(_sheet()));
    final request = api.requests.single;
    expect(request.url.path, '/api/reports/balance-sheet');
    final now = DateTime.now();
    expect(
      DateTime.parse(request.url.queryParameters['as_of']!),
      DateTime(now.year, now.month, now.day + 1).toUtc(),
    );
    expect(find.textContaining('الفرع: الخليل'), findsOneWidget);
    shows('النقد في الصناديق', '1102.50');
    // An account that the app has no Arabic name for keeps its own.
    shows('Account 1999', '0.00');
    shows('الحوالات المستحقة', '100.00');
    shows('الأرباح أو الخسائر المتراكمة', '2.50');
    shows('إجمالي الأصول', '1102.50');
    shows('إجمالي حقوق الملكية', '1002.50');
    expect(find.textContaining('غير متوازنة'), findsNothing);
    expect(find.textContaining('الرصيد السالب'), findsNothing);
  });

  testWidgets('a negative transfer balance is explained', (tester) async {
    await open(tester, (_) => jsonReply(_sheet(payable: '-100.5000')));
    shows('الحوالات المستحقة', '-100.50');
    expect(find.textContaining('الرصيد السالب'), findsOneWidget);
  });

  testWidgets('a sheet that does not balance is not shown silently', (
    tester,
  ) async {
    await open(tester, (_) => jsonReply(_sheet(difference: '-0.0100')));
    expect(find.textContaining('غير متوازنة، والفرق -0.01'), findsOneWidget);
  });

  testWidgets('the income statement covers this month until today', (
    tester,
  ) async {
    final api = await open(tester, (_) => jsonReply(_income()), sheet: false);
    final query = api.requests.single.url.queryParameters;
    final now = DateTime.now();
    expect(api.requests.single.url.path, '/api/reports/income-statement');
    expect(
      DateTime.parse(query['created_from']!),
      DateTime(now.year, now.month).toUtc(),
    );
    expect(
      DateTime.parse(query['created_to']!),
      DateTime(now.year, now.month, now.day + 1).toUtc(),
    );
    shows('أرباح الصرافة', '2.80');
    shows('خسائر الصرافة', '0.10');
    shows('صافي الربح', '2.70');
  });

  testWidgets('a loss is called a loss', (tester) async {
    await open(tester, (_) => jsonReply(_income(net: '-0.3000')), sheet: false);
    shows('صافي الخسارة', '-0.30');
    expect(find.text('صافي الربح'), findsNothing);
  });

  testWidgets('another date asks the server again', (tester) async {
    final api = await open(tester, (_) => jsonReply(_sheet()));
    await tester.tap(find.byIcon(Icons.calendar_today_outlined));
    await tester.pumpAndSettle();
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(api.requests, hasLength(2));
  });

  testWidgets('a failure shows the reason and no amounts', (tester) async {
    var fail = false;
    await open(
      tester,
      (_) => fail
          ? jsonReply({
              'detail': 'القوائم المالية غير مفعّلة على الخادم بعد.',
            }, 503)
          : jsonReply(_sheet()),
    );
    fail = true;
    await tester.tap(find.byIcon(Icons.calendar_today_outlined));
    await tester.pumpAndSettle();
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(find.textContaining('غير مفعّلة على الخادم'), findsOneWidget);
    expect(find.text('إجمالي الأصول'), findsNothing);
    fail = false;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(find.text('إجمالي الأصول'), findsOneWidget);
  });

  testWidgets('a refusal is explained', (tester) async {
    await open(
      tester,
      (_) => jsonReply({
        'detail': 'You do not have permission to view financial reports',
      }, 403),
    );
    expect(find.text('ليست لديك صلاحية لتنفيذ هذه العملية.'), findsOneWidget);
  });
}
