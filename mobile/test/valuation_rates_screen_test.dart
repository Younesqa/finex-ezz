import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/valuation_rate_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/valuation_rates_screen.dart';

import 'transfer_test_support.dart';

Map<String, dynamic> _rate(int id, String status) => {
  'valuation_id': id,
  'branch_id': 1,
  'currency_code': 'ILS',
  'base_currency_code': 'USD',
  'usd_per_unit': '0.2700000000',
  'effective_at': '2026-12-21T10:00:00Z',
  'approval_source': 'قرار 1',
  'notes': null,
  'created_at': '2026-12-21T09:00:00Z',
  'created_by_name': 'المدير',
  'cancelled_by_name': null,
  'status': status,
};

Map<String, dynamic> _body(List<Map<String, dynamic>> rates) => {
  'currencies': [
    for (final (i, code) in ['USD', 'JOD', 'EUR', 'ILS'].indexed)
      {
        'currency_id': i + 1,
        'currency_code': code,
        'is_active': true,
        'enabled': code == 'USD' || (code == 'ILS' && rates.isNotEmpty),
      },
  ],
  'rates': rates,
};

void main() {
  late List<http.Request> requests;

  Future<void> show(
    WidgetTester tester,
    http.Response Function(http.Request request) answer, {
    bool manager = true,
  }) async {
    requests = [];
    AuthService.resetForTesting();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: '1',
      manager: manager,
      grants: {'manage_exchange_rates': true},
    );
    addTearDown(FinExSession.clear);
    final service = ValuationRateService(
      apiClient: ApiClient(
        authService: auth,
        client: MockClient((request) async {
          requests.add(request);
          return answer(request);
        }),
      ),
    );
    tester.view
      ..physicalSize = const Size(1000, 2600)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(home: ValuationRatesScreen(service: service)),
    );
    await tester.pumpAndSettle();
  }

  Finder status(String code, String label) => find.descendant(
    of: find.byKey(ValueKey('valuation-$code')),
    matching: find.text(label),
  );

  Future<void> submit(WidgetTester tester) async {
    await tester.tap(find.byKey(const ValueKey('valuation-add')));
    await tester.pumpAndSettle();
  }

  testWidgets('adds a rate only with a source and a confirmation', (
    tester,
  ) async {
    await show(
      tester,
      (request) => request.method == 'POST'
          ? jsonReply(_body([_rate(5, 'current')]), 201)
          : jsonReply(_body([])),
    );
    for (final code in ['ILS', 'JOD', 'EUR']) {
      expect(status(code, 'غير مفعّلة محاسبياً'), findsOneWidget);
    }
    expect(find.text('لا توجد أسعار معتمدة بعد.'), findsOneWidget);
    final rate = find.byKey(const ValueKey('valuation-rate'));
    expect(
      tester
          .widget<EditableText>(
            find.descendant(of: rate, matching: find.byType(EditableText)),
          )
          .controller
          .text,
      isEmpty,
    );

    await tester.enterText(rate, '0');
    await submit(tester);
    expect(find.text('اختر العملة'), findsOneWidget);
    expect(find.textContaining('أدخل سعراً أكبر من صفر'), findsOneWidget);
    expect(find.text('مصدر الاعتماد مطلوب'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('valuation-currency')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('ILS').last);
    await tester.pumpAndSettle();
    await tester.enterText(rate, '0.27');
    await tester.enterText(
      find.byKey(const ValueKey('valuation-source')),
      ' قرار 1 ',
    );
    await submit(tester);
    expect(find.textContaining('1 ILS = 0.27 USD'), findsOneWidget);
    expect(find.textContaining('1 USD ≈ 3.7037 ILS'), findsOneWidget);
    expect(requests.where((r) => r.method == 'POST'), isEmpty);

    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
    expect(jsonDecode(requests.last.body), {
      'currency_id': 4,
      'usd_per_unit': '0.27',
      'approval_source': 'قرار 1',
      'effective_at': null,
      'notes': null,
    });
    expect(status('ILS', 'مفعّلة محاسبياً'), findsOneWidget);
    expect(status('EUR', 'غير مفعّلة محاسبياً'), findsOneWidget);
    expect(find.text('ساري'), findsOneWidget);
    expect(find.text('إلغاء المجدول'), findsNothing);
  });

  testWidgets('a refused cancellation shows the reason', (tester) async {
    await show(
      tester,
      (request) => request.method == 'POST'
          ? jsonReply({
              'detail': 'Historical accounting valuation rates cannot be updated or deleted',
            }, 409)
          : jsonReply(_body([_rate(9, 'scheduled')])),
    );
    await tester.tap(find.text('إلغاء المجدول'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
    expect(requests.last.url.path, '/valuation-rates/9/cancel');
    expect(
      find.text('لا يمكن إلغاء سعر بدأ سريانه أو أُلغي سابقاً.'),
      findsOneWidget,
    );
    expect(find.text('إلغاء المجدول'), findsOneWidget);
  });

  testWidgets('an employee reads the rates in force and changes nothing', (
    tester,
  ) async {
    await show(
      tester,
      (_) => jsonReply(_body([_rate(5, 'current')])),
      manager: false,
    );
    expect(find.text('الأسعار السارية في فرعك'), findsOneWidget);
    expect(find.text('1 ILS = 0.27 USD'), findsOneWidget);
    expect(status('ILS', 'مفعّلة محاسبياً'), findsOneWidget);
    expect(status('JOD', 'غير مفعّلة محاسبياً'), findsOneWidget);
    expect(find.byKey(const ValueKey('valuation-add')), findsNothing);
    expect(find.text('إلغاء المجدول'), findsNothing);
    expect(requests.map((r) => r.method), ['GET']);
  });
}
