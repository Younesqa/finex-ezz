import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/opening_balances_screen.dart';
import 'package:mobile/services/cashbox_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _opening(
  int id, {
  bool isCashbox = true,
  String amount = '40.00',
  String? voidReason,
}) => {
  'entry_id': id,
  'is_cashbox': isCashbox,
  'name': isCashbox ? 'عامر' : 'أحمد',
  'currency_code': 'USD',
  'amount': amount,
  'description': null,
  'created_at': '2026-12-25T10:00:00Z',
  'performed_by': 'علي',
  'void_reason': voidReason,
};

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, Widget)> open({
    http.Response Function(http.Request request)? post,
    List<Map<String, dynamic>> Function(String? skip)? list,
  }) async {
    final balances = [
      for (final (id, code, enabled) in [
        (1, 'USD', true),
        (2, 'ILS', true),
        (3, 'JOD', true),
        (4, 'EUR', false),
      ])
        {
          'cashbox_id': 70 + id,
          'currency_id': id,
          'currency_code': code,
          'balance': '10.00',
          'accounting_enabled': enabled,
        },
    ];
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') return post!(request);
      return switch (request.url.path) {
        '/api/customers' => jsonReply([
          {'customer_id': 9, 'full_name_ar': 'أحمد', 'phone': '0590000000'},
        ]),
        '/cashboxes/employees' => jsonReply([
          {
            'user_id': 5,
            'full_name': 'عامر',
            'is_active': true,
            'branch_id': 1,
            'branch_name': 'الخليل',
            'balances': balances,
          },
        ]),
        '/api/expenses/options' => jsonReply({
          'categories': <Object>[],
          'balances': balances,
        }),
        '/api/opening-balances' => jsonReply(
          list?.call(request.url.queryParameters['skip']) ?? <Object>[],
        ),
        _ => jsonReply({'detail': request.url.path}, 404),
      };
    });
    return (
      api,
      OpeningBalancesScreen(
        service: VoucherService(apiClient: api.client),
        customerService: CustomerService(apiClient: api.client),
        cashboxService: CashboxService(apiClient: api.client),
      ),
    );
  }

  Future<void> tap(WidgetTester tester, Finder finder) async {
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  Future<void> choose(WidgetTester tester, String key, String item) async {
    await tap(tester, find.byKey(ValueKey(key)));
    await tap(tester, find.text(item).last);
  }

  testWidgets('the cash of an employee is recorded', (tester) async {
    final (api, screen) = await open(post: (_) => jsonReply(_opening(31), 201));
    await showScreen(tester, screen);
    expect(find.text('لم يُسجَّل أي رصيد افتتاحي في فرعك.'), findsOneWidget);
    await tap(tester, find.text('تسجيل الرصيد'));
    for (final message in ['اختر الموظف', 'اختر العملة']) {
      expect(find.text(message), findsOneWidget);
    }
    expect(find.textContaining('أدخل مبلغاً أكبر من صفر'), findsOneWidget);

    await choose(tester, 'opening-employee', 'عامر');
    await choose(tester, 'opening-currency-cashbox', 'ILS');
    expect(find.text('في الصندوق الآن: 10.00 ILS'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).first, '40');
    await tap(tester, find.text('تسجيل الرصيد'));
    expect(find.textContaining('صندوق عامر: 40.00 ILS'), findsOneWidget);
    await tap(tester, find.text('رجوع'));
    expect(api.sent('POST'), isEmpty);
    await tap(tester, find.text('تسجيل الرصيد'));
    await tap(tester, find.text('تأكيد وترحيل'));
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/opening-balances');
    expect(jsonDecode(request.body), {
      'cashbox_id': 72,
      'amount': '40.00',
      'description': null,
    });
    expect(find.text('سُجّل الرصيد الافتتاحي. رقم القيد #31'), findsOneWidget);
    expect(find.text('40'), findsNothing);
  });

  for (final (side, amount) in [
    ('له عندنا', '40.00'),
    ('عليه لنا', '-40.00'),
  ]) {
    testWidgets('a customer: $side', (tester) async {
      final (api, screen) = await open(
        post: (_) =>
            jsonReply(_opening(32, isCashbox: false, amount: amount), 201),
      );
      await showScreen(tester, screen);
      await tap(tester, find.text('حساب زبون'));
      await tap(tester, find.text('تسجيل الرصيد'));
      expect(find.text('اختر الزبون أولاً.'), findsOneWidget);
      await tap(tester, find.text('اختيار الزبون'));
      await tap(tester, find.text('أحمد'));
      await choose(tester, 'opening-currency-customer', 'JOD');
      await tap(tester, find.text(side));
      await tester.enterText(find.byType(TextFormField).first, '40');
      await tap(tester, find.text('تسجيل الرصيد'));
      expect(find.textContaining('لا يتحرك أي نقد'), findsOneWidget);
      await tap(tester, find.text('تأكيد وترحيل'));
      expect(jsonDecode(api.sent('POST').single.body), {
        'customer_id': 9,
        'currency_id': 3,
        'amount': amount,
        'description': null,
      });
    });
  }

  testWidgets('a refusal keeps the form and reloads the list', (tester) async {
    final (api, screen) = await open(
      post: (_) => jsonReply({'detail': 'سُجّل من قبل.'}, 409),
    );
    await showScreen(tester, screen);
    await choose(tester, 'opening-employee', 'عامر');
    await choose(tester, 'opening-currency-cashbox', 'USD');
    await tester.enterText(find.byType(TextFormField).first, '40');
    int reads() => api.requests
        .where(
          (r) => r.method == 'GET' && r.url.path == '/api/opening-balances',
        )
        .length;
    final before = reads();
    await tap(tester, find.text('تسجيل الرصيد'));
    await tap(tester, find.text('تأكيد وترحيل'));
    expect(find.text('سُجّل من قبل.'), findsOneWidget);
    expect(find.text('40'), findsOneWidget);
    expect(reads(), before + 1);
  });

  testWidgets('one is voided with a reason, and pages follow', (tester) async {
    var voided = false;
    final (api, screen) = await open(
      post: (_) {
        voided = true;
        return jsonReply(_opening(60, voidReason: 'خطأ في الجرد'));
      },
      list: (skip) => skip == '50'
          ? [_opening(1, isCashbox: false, amount: '-7.00')]
          : [
              _opening(60, voidReason: voided ? 'خطأ في الجرد' : null),
              for (var id = 59; id > 10; id--) _opening(id, voidReason: 'قديم'),
            ],
    );
    await showScreen(tester, screen);
    await tap(tester, find.text('إلغاء الرصيد'));
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      'خطأ في الجرد',
    );
    await tap(tester, find.byKey(const ValueKey('payout-reason-confirm')));
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/opening-balances/60/void');
    expect(jsonDecode(request.body), {'reason': 'خطأ في الجرد'});
    expect(find.text('ملغى — خطأ في الجرد'), findsOneWidget);
    expect(find.text('إلغاء الرصيد'), findsNothing);

    final list = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(
      find.text('عرض المزيد'),
      800,
      scrollable: list,
    );
    await tap(tester, find.text('عرض المزيد'));
    await tester.scrollUntilVisible(find.text('#1'), 800, scrollable: list);
    expect(find.text('الزبون أحمد'), findsOneWidget);
    expect(find.text('عليه 7.00 USD'), findsOneWidget);
  });

  testWidgets('the filled screen is readable in both themes', (tester) async {
    final (_, screen) = await open(
      list: (_) => [
        _opening(3),
        _opening(2, isCashbox: false, amount: '-7.00'),
        _opening(1, voidReason: 'خطأ'),
      ],
    );
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      ThemeChoice.mode.value = mode;
      await tester.pumpWidget(const SizedBox());
      await showScreen(tester, const SizedBox());
      await tester.pumpWidget(themedApp(screen));
      await tester.pumpAndSettle();
      await choose(tester, 'opening-employee', 'عامر');
      await choose(tester, 'opening-currency-cashbox', 'USD');
      expectReadable(auditTheme(), 'cashbox ${mode.name}');
      await tap(tester, find.text('حساب زبون'));
      expectReadable(auditTheme(), 'customer ${mode.name}');
    }
  });
}
