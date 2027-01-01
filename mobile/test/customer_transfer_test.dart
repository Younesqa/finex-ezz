import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/customer_account_screen.dart';
import 'package:mobile/customer_transfer_screen.dart';
import 'package:mobile/finance_screen.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/pending_operation_store.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/vouchers_screen.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _voucher({String? voidReason}) => {
  'entry_id': 77,
  'kind': 'customer_transfer',
  'created_at': '2027-01-02T10:00:00Z',
  'movements': <Object>[],
  'category_name': null,
  'description': 'من أحمد إلى سعيد — 40.00 USD',
  'transfer_reference': null,
  'performed_by': 'علي',
  'void_reason': voidReason,
  'voids_entry_id': null,
};

http.Response _posted() => jsonReply(_voucher(), 201);

void main() {
  tearDown(FinExSession.clear);

  late RecordingApi api;
  late MemoryStorage storage;
  late VoucherService service;
  late CustomerService customers;

  /// The server: أحمد has [ahmad] USD and سعيد [saeed]; what POST answers.
  Future<Widget> open({
    String ahmad = '100.00',
    String saeed = '-30.00',
    http.Response Function()? post,
  }) async {
    PendingOperationStore.resetForTesting();
    Map<String, dynamic> account(String usd) => {
      'customer_id': 1,
      'customer_name': '',
      'balances': [
        {'currency_id': 1, 'currency_code': 'USD', 'balance': usd},
        {'currency_id': 2, 'currency_code': 'ILS', 'balance': '0.00'},
      ],
      'entries': [
        {
          'entry_id': 77,
          'purpose': 'transfer_out',
          'currency_code': 'USD',
          'is_deposit': false,
          'amount': '40.00',
          'balance_after': '60.00',
          'description': 'إلى سعيد',
          'created_at': '2027-01-02T10:00:00Z',
          'performed_by': 'علي',
        },
      ],
    };
    api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') return post!();
      return switch (request.url.path) {
        '/api/customers' => jsonReply([
          {'customer_id': 9, 'full_name_ar': 'أحمد', 'phone': '0590000000'},
          {'customer_id': 8, 'full_name_ar': 'سعيد', 'phone': '0590000001'},
        ]),
        '/api/customer-accounts/9' => jsonReply(account(ahmad)),
        '/api/customer-accounts/8' => jsonReply(account(saeed)),
        '/api/vouchers' => jsonReply([_voucher()]),
        _ => jsonReply({'detail': request.url.path}, 404),
      };
    });
    storage = MemoryStorage();
    service = VoucherService(
      apiClient: api.client,
      store: PendingOperationStore(storage: storage, name: 'expense'),
    );
    customers = CustomerService(apiClient: api.client);
    return CustomerTransferScreen(service: service, customerService: customers);
  }

  Future<void> tap(WidgetTester tester, String text) async {
    await tester.tap(find.text(text).last);
    await tester.pumpAndSettle();
  }

  Future<void> fill(WidgetTester tester, {String amount = '40'}) async {
    await tap(tester, 'اختيار الزبون المحوِّل');
    await tap(tester, 'أحمد');
    await tap(tester, 'اختيار الزبون المستلم');
    await tap(tester, 'سعيد');
    await tester.enterText(find.byType(TextFormField).first, amount);
  }

  testWidgets('shows both balances afterwards and sends once', (tester) async {
    await showScreen(tester, await open(post: _posted));
    await fill(tester);
    // The only currency that the customer has is already chosen.
    expect(find.text('USD — المتاح 100.00'), findsOneWidget);
    expect(find.text('عليه 30.00 USD'), findsOneWidget);
    await tap(tester, 'ترحيل سند القيد');
    expect(find.textContaining('أحمد: له 60.00 USD'), findsOneWidget);
    expect(find.textContaining('سعيد: له 10.00 USD'), findsOneWidget);
    expect(api.sent('POST'), isEmpty, reason: 'not confirmed yet');
    await tap(tester, 'تأكيد وترحيل');
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/customer-transfers');
    expect(request.headers['Idempotency-Key'], hasLength(36));
    expect(jsonDecode(request.body), {
      'from_customer_id': 9,
      'to_customer_id': 8,
      'currency_id': 1,
      'amount': '40.00',
      'description': null,
    });
    expect(find.text('تم الترحيل. رقم السند #77'), findsOneWidget);
    expect(storage.values, isNot(contains('expense.ali')));
  });

  testWidgets('refused before sending', (tester) async {
    await showScreen(tester, await open(post: _posted));
    await fill(tester, amount: '100.01');
    await tap(tester, 'ترحيل سند القيد');
    expect(find.text('أكبر من رصيد أحمد'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).first, '0');
    await tap(tester, 'ترحيل سند القيد');
    expect(find.textContaining('أدخل مبلغاً أكبر من صفر'), findsOneWidget);
    await tester.tap(find.textContaining('الزبون المستلم: سعيد'));
    await tester.pumpAndSettle();
    await tap(tester, 'أحمد');
    expect(find.text('اختر زبونين مختلفين.'), findsOneWidget);
    expect(find.textContaining('الزبون المستلم: سعيد'), findsOneWidget);
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('who has nothing cannot give', (tester) async {
    await showScreen(tester, await open(ahmad: '-5.00'));
    await tap(tester, 'اختيار الزبون المحوِّل');
    await tap(tester, 'أحمد');
    expect(find.text('لا رصيد للزبون المحوِّل بأي عملة.'), findsOneWidget);
    expect(find.text('ترحيل سند القيد'), findsNothing);
  });

  testWidgets('a lost answer is repeated with the same key', (tester) async {
    var lost = true;
    await showScreen(
      tester,
      await open(
        post: () => lost ? jsonReply({'detail': 'x'}, 500) : _posted(),
      ),
    );
    await fill(tester);
    await tap(tester, 'ترحيل سند القيد');
    await tap(tester, 'تأكيد وترحيل');
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    lost = false;
    await tap(tester, 'إعادة المحاولة (لا تكرر الدفع)');
    final [first, second] = api.sent('POST');
    expect(second.url, first.url);
    expect(second.body, first.body);
    expect(second.headers['Idempotency-Key'], first.headers['Idempotency-Key']);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
  });

  testWidgets('a manager voids it from the list', (tester) async {
    await open(post: () => jsonReply(_voucher(voidReason: 'زبون خطأ')));
    await showScreen(tester, VouchersScreen(service: service));
    expect(find.text('من أحمد إلى سعيد — 40.00 USD'), findsOneWidget);
    await tap(tester, 'إلغاء السند');
    expect(
      find.textContaining('يعود المبلغ إلى حساب الزبون المحوِّل'),
      findsOneWidget,
    );
    await tester.enterText(find.byType(TextField).last, 'زبون خطأ');
    await tester.pumpAndSettle();
    await tap(tester, 'إلغاء السند');
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/customer-transfers/77/void');
    expect(jsonDecode(request.body), {'reason': 'زبون خطأ'});
  });

  testWidgets('the account names it and calls it no cash', (tester) async {
    await open();
    await showScreen(
      tester,
      CustomerAccountScreen(service: service, customerService: customers),
    );
    await tap(tester, 'اختيار الزبون');
    await tap(tester, 'أحمد');
    expect(find.text('سند قيد: تحويل إلى زبون'), findsOneWidget);
    expect(find.text('عليه: 40.00 USD'), findsOneWidget);
    expect(find.text('إلى سعيد'), findsOneWidget);
  });

  testWidgets('managers and employees find it in the menu', (tester) async {
    await open();
    await showScreen(tester, FinanceScreen(service: service));
    await tap(tester, 'سند قيد بين زبونين');
    expect(find.byType(CustomerTransferScreen), findsOneWidget);
    // An employee.
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
    );
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, FinanceScreen(key: UniqueKey(), service: service));
    expect(find.text('الأرصدة الافتتاحية'), findsNothing);
    await tap(tester, 'سند قيد بين زبونين');
    expect(find.byType(CustomerTransferScreen), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, VouchersScreen(service: service));
    expect(find.text('من أحمد إلى سعيد — 40.00 USD'), findsOneWidget);
    expect(find.text('إلغاء السند'), findsNothing);
  });

  testWidgets('the filled screen is readable in both themes', (tester) async {
    final screen = await open();
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      ThemeChoice.mode.value = mode;
      await tester.pumpWidget(const SizedBox());
      await showScreen(tester, const SizedBox());
      await tester.pumpWidget(themedApp(screen));
      await tester.pumpAndSettle();
      await fill(tester);
      await tester.pumpAndSettle();
      expectReadable(auditTheme(), mode.name);
    }
  });
}
