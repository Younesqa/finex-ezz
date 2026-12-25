import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/customer_account_screen.dart';
import 'package:mobile/customer_voucher_screen.dart';
import 'package:mobile/finance_screen.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/pending_operation_store.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _entry(int id, {String purpose = 'customer_deposit'}) => {
  'entry_id': id,
  'purpose': purpose,
  'currency_code': 'USD',
  'is_deposit': purpose == 'customer_deposit',
  'amount': '40.00',
  'balance_after': purpose == 'customer_deposit' ? '40.00' : '-40.00',
  'description': 'بيان $id',
  'created_at': '2026-12-25T10:00:00Z',
  'performed_by': 'علي',
};

/// The server: one customer with [balance] USD, and what POST answers.
class _Desk {
  _Desk(this.api, this.storage);

  final RecordingApi api;
  final MemoryStorage storage;
  late final service = VoucherService(
    apiClient: api.client,
    store: PendingOperationStore(storage: storage, name: 'expense'),
  );
  late final customers = CustomerService(apiClient: api.client);

  static Future<_Desk> open({
    String balance = '0.00',
    http.Response Function()? post,
    List<Map<String, dynamic>> Function(Map<String, String> query)? entries,
  }) async {
    PendingOperationStore.resetForTesting();
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') return post!();
      return switch (request.url.path) {
        '/api/customers' => jsonReply([
          {'customer_id': 9, 'full_name_ar': 'أحمد', 'phone': '0590000000'},
        ]),
        '/api/expenses/options' => jsonReply({
          'categories': <Object>[],
          'balances': [
            {
              'currency_id': 1,
              'currency_code': 'USD',
              'balance': '500.00',
              'accounting_enabled': true,
            },
          ],
        }),
        '/api/customer-accounts/9' => jsonReply({
          'customer_id': 9,
          'customer_name': 'أحمد',
          'balances': [
            {'currency_id': 1, 'currency_code': 'USD', 'balance': balance},
            {'currency_id': 2, 'currency_code': 'ILS', 'balance': '0.00'},
          ],
          'entries': entries?.call(request.url.queryParameters) ?? <Object>[],
        }),
        _ => jsonReply({'detail': request.url.path}, 404),
      };
    });
    return _Desk(api, MemoryStorage());
  }

  Widget voucher({required bool isReceipt}) => CustomerVoucherScreen(
    isReceipt: isReceipt,
    service: service,
    customerService: customers,
  );

  Widget account() =>
      CustomerAccountScreen(service: service, customerService: customers);
}

http.Response _posted() => jsonReply({
  'entry_id': 31,
  'kind': 'customer_voucher',
  'created_at': '2026-12-25T10:00:00Z',
  'movements': [
    {'is_deposit': true, 'amount': '40.00', 'currency_code': 'USD'},
  ],
  'category_name': 'إيداع زبون',
  'description': 'أحمد',
  'transfer_reference': null,
  'performed_by': 'علي',
  'void_reason': null,
  'voids_entry_id': null,
}, 201);

void main() {
  tearDown(FinExSession.clear);

  Future<void> pickCustomer(WidgetTester tester) async {
    await tester.tap(find.text('اختيار الزبون'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('أحمد'));
    await tester.pumpAndSettle();
  }

  Future<void> fill(WidgetTester tester, {String amount = '40'}) async {
    await pickCustomer(tester);
    await tester.tap(find.byType(DropdownButtonFormField<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('USD').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField).first, amount);
  }

  Future<void> submit(WidgetTester tester, String button) async {
    await tester.tap(find.text(button));
    await tester.pumpAndSettle();
  }

  for (final (isReceipt, balance, purpose) in [
    (true, '0.00', 'customer_deposit'),
    (true, '70.00', 'customer_deposit'),
    (true, '-70.00', 'receivable_settlement'),
    (false, '70.00', 'customer_withdrawal'),
    (false, '0.00', 'credit_advance'),
    (false, '-70.00', 'credit_advance'),
  ]) {
    testWidgets('receipt: $isReceipt with $balance is $purpose', (
      tester,
    ) async {
      final desk = await _Desk.open(balance: balance, post: _posted);
      await showScreen(tester, desk.voucher(isReceipt: isReceipt));
      await fill(tester);
      expect(
        find.textContaining('العملية: ${customerPurposes[purpose]}'),
        findsOneWidget,
      );
      await submit(tester, isReceipt ? 'قبض من الزبون' : 'صرف للزبون');
      expect(desk.api.sent('POST'), isEmpty, reason: 'not confirmed yet');
      await submit(tester, 'تأكيد وترحيل');
      final request = desk.api.sent('POST').single;
      expect(request.url.path, '/api/customer-vouchers');
      expect(request.headers['Idempotency-Key'], hasLength(36));
      expect(jsonDecode(request.body), {
        'customer_id': 9,
        'purpose': purpose,
        'currency_id': 1,
        'amount': '40.00',
        'description': null,
      });
      expect(find.text('تم الترحيل. رقم السند #31'), findsOneWidget);
      expect(desk.storage.values, isNot(contains('expense.ali')));
    });
  }

  for (final (isReceipt, balance, amount, manager, message) in [
    (true, '-70.00', '70.01', true, 'أكبر من دين الزبون'),
    (false, '70.00', '70.01', true, 'أكبر من رصيد الزبون'),
    (false, '0.00', '500.01', true, 'رصيد صندوقك غير كافٍ'),
    (false, '0.00', '10', false, 'مدير الفرع فقط'),
    (true, '0.00', '0', true, 'أدخل مبلغاً أكبر من صفر'),
  ]) {
    testWidgets('refused before sending: $message', (tester) async {
      final desk = await _Desk.open(balance: balance, post: _posted);
      if (!manager) {
        FinExSession.setVerifiedSession(
          user: 'ali',
          branch: '1',
          branchLabel: 'الخليل',
        );
      }
      await showScreen(tester, desk.voucher(isReceipt: isReceipt));
      await fill(tester, amount: amount);
      await submit(tester, isReceipt ? 'قبض من الزبون' : 'صرف للزبون');
      expect(find.textContaining(message), findsOneWidget);
      expect(find.text('تأكيد وترحيل'), findsNothing);
      expect(desk.api.sent('POST'), isEmpty);
    });
  }

  testWidgets('a lost answer is repeated with the same key', (tester) async {
    var lost = true;
    final desk = await _Desk.open(
      post: () => lost ? jsonReply({'detail': 'x'}, 500) : _posted(),
    );
    await showScreen(tester, desk.voucher(isReceipt: true));
    await fill(tester);
    await submit(tester, 'قبض من الزبون');
    await submit(tester, 'تأكيد وترحيل');
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    await submit(tester, 'قبض من الزبون');
    expect(find.text('تأكيد وترحيل'), findsNothing);
    lost = false;
    await submit(tester, 'إعادة المحاولة (لا تكرر الدفع)');
    final [first, second] = desk.api.sent('POST');
    expect(second.url, first.url);
    expect(second.body, first.body);
    expect(second.headers['Idempotency-Key'], first.headers['Idempotency-Key']);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
  });

  testWidgets('a refusal is shown and the form stays filled', (tester) async {
    final desk = await _Desk.open(
      post: () => jsonReply({'detail': 'لا يوجد زبون نشط'}, 404),
    );
    await showScreen(tester, desk.voucher(isReceipt: true));
    await fill(tester);
    await submit(tester, 'قبض من الزبون');
    await submit(tester, 'تأكيد وترحيل');
    expect(find.text('لا يوجد زبون نشط'), findsOneWidget);
    expect(find.text('40'), findsOneWidget);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
  });

  testWidgets('the account shows balances and pages, and filters', (
    tester,
  ) async {
    final desk = await _Desk.open(
      balance: '-40.00',
      entries: (query) => query['currency_code'] == 'ILS'
          ? []
          : query['skip'] == '50'
          ? [_entry(1)]
          : [
              _entry(60, purpose: 'credit_advance'),
              for (var id = 59; id > 10; id--) _entry(id),
            ],
    );
    await showScreen(tester, desk.account());
    expect(desk.api.requests, isEmpty);
    await pickCustomer(tester);
    expect(find.text('عليه 40.00 USD'), findsOneWidget);
    expect(find.text('0.00 ILS'), findsOneWidget);
    expect(find.text('صرف: 40.00 USD'), findsOneWidget);
    expect(find.text('الرصيد بعدها: عليه 40.00 USD'), findsOneWidget);
    final list = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(
      find.text('عرض المزيد'),
      800,
      scrollable: list,
    );
    await submit(tester, 'عرض المزيد');
    await tester.scrollUntilVisible(find.text('#1'), 800, scrollable: list);
    expect(find.text('عرض المزيد'), findsNothing);

    await tester.scrollUntilVisible(
      find.byType(DropdownButtonFormField<String?>),
      -1500,
      scrollable: list,
    );
    await tester.tap(find.byType(DropdownButtonFormField<String?>));
    await tester.pumpAndSettle();
    await submit(tester, 'ILS');
    expect(desk.api.requests.last.url.queryParameters, {
      'currency_code': 'ILS',
      'skip': '0',
      'limit': '50',
    });
    expect(find.text('لا توجد سندات لهذا الزبون بهذه الشروط.'), findsOneWidget);
  });

  testWidgets('the menu opens the three screens', (tester) async {
    final desk = await _Desk.open();
    for (final (title, type) in [
      ('سند قبض من زبون', CustomerVoucherScreen),
      ('سند صرف لزبون', CustomerVoucherScreen),
      ('كشف حساب زبون', CustomerAccountScreen),
    ]) {
      await tester.pumpWidget(const SizedBox());
      await showScreen(tester, FinanceScreen(service: desk.service));
      await tester.tap(find.text(title));
      await tester.pumpAndSettle();
      expect(find.byType(type), findsOneWidget);
    }
  });

  testWidgets('the filled screens are readable in both themes', (tester) async {
    final desk = await _Desk.open(
      balance: '-40.00',
      entries: (_) => [_entry(2, purpose: 'credit_advance'), _entry(1)],
    );
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      for (final (screen, isForm) in [
        (desk.voucher(isReceipt: true), true),
        (desk.account(), false),
      ]) {
        ThemeChoice.mode.value = mode;
        await tester.pumpWidget(const SizedBox());
        await showScreen(tester, const SizedBox());
        await tester.pumpWidget(themedApp(screen));
        await tester.pumpAndSettle();
        await (isForm ? fill(tester) : pickCustomer(tester));
        await tester.pumpAndSettle();
        expect(find.textContaining('عليه 40.00 USD'), findsWidgets);
        expectReadable(auditTheme(), '$isForm ${mode.name}');
      }
    }
  });
}
