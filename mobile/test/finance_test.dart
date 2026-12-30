import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/expense_screen.dart';
import 'package:mobile/finance_screen.dart';
import 'package:mobile/financial_statement_screen.dart';
import 'package:mobile/services/financial_report_service.dart';
import 'package:mobile/services/pending_operation_store.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/vouchers_screen.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _options({String usd = '500.00'}) => {
  'categories': [
    {'category_code': 'rent', 'category_name': 'إيجار المكتب', 'is_tax': false},
    {'category_code': 'water', 'category_name': 'مياه', 'is_tax': false},
    {'category_code': 'vat', 'category_name': 'ضريبة القيمة', 'is_tax': true},
  ],
  'balances': [
    for (final (id, code, balance, enabled) in [
      (1, 'USD', usd, true),
      (4, 'EUR', '9.00', false),
    ])
      {
        'currency_id': id,
        'currency_code': code,
        'balance': balance,
        'accounting_enabled': enabled,
      },
  ],
};

Map<String, dynamic> _voucher(
  int id, {
  String kind = 'expense',
  String? voidReason,
  int? voids,
}) => {
  'void_reason': voidReason,
  'voids_entry_id': voids,
  'entry_id': id,
  'kind': kind,
  'created_at': '2026-12-25T10:00:00Z',
  'movements': [
    if (kind == 'exchange')
      {'is_deposit': true, 'amount': '100.00', 'currency_code': 'USD'},
    {'is_deposit': false, 'amount': '250.00', 'currency_code': 'ILS'},
  ],
  'category_name': kind == 'expense' ? 'إيجار المكتب' : null,
  'description': null,
  'transfer_reference': null,
  'performed_by': 'علي',
};

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, VoucherService, MemoryStorage)> connect(
    http.Response Function(http.Request request) answer,
  ) async {
    PendingOperationStore.resetForTesting();
    final api = await RecordingApi.signIn(
      (request) => request.url.path == '/api/expenses/options'
          ? jsonReply(_options())
          : answer(request),
    );
    final storage = MemoryStorage();
    return (
      api,
      VoucherService(
        apiClient: api.client,
        store: PendingOperationStore(storage: storage, name: 'expense'),
      ),
      storage,
    );
  }

  Future<void> choose(WidgetTester tester, String label, String item) async {
    await tester.tap(
      find.ancestor(
        of: find.text(label),
        matching: find.byWidgetPredicate((w) => w is DropdownButtonFormField),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text(item).last);
    await tester.pumpAndSettle();
  }

  Future<void> fill(WidgetTester tester, {String amount = '250'}) async {
    await choose(tester, 'نوع المصروف', 'إيجار المكتب');
    await choose(tester, 'العملة', 'USD');
    await tester.enterText(find.byType(TextFormField).first, amount);
  }

  Future<void> submit(WidgetTester tester) async {
    await tester.tap(find.text('دفع من صندوقي'));
    await tester.pumpAndSettle();
  }

  Future<void> confirm(WidgetTester tester) async {
    await submit(tester);
    await tester.tap(find.text('تأكيد ودفع'));
    await tester.pumpAndSettle();
  }

  testWidgets('an expense is confirmed, sent once and empties the form', (
    tester,
  ) async {
    final (api, service, storage) = await connect(
      (_) => jsonReply(_voucher(12), 201),
    );
    await showScreen(tester, ExpenseScreen(service: service));
    await fill(tester);
    await tester.enterText(find.byType(TextFormField).last, ' آذار ');
    expect(find.text('المتاح في صندوقك: 500.00 USD'), findsOneWidget);

    await submit(tester);
    expect(find.textContaining('إيجار المكتب: 250.00 USD'), findsOneWidget);
    await tester.tap(find.text('رجوع'));
    await tester.pumpAndSettle();
    expect(api.sent('POST'), isEmpty);

    await confirm(tester);
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/expenses');
    expect(request.headers['Idempotency-Key'], hasLength(36));
    expect(jsonDecode(request.body), {
      'category_code': 'rent',
      'currency_id': 1,
      'amount': '250.00',
      'description': 'آذار',
    });
    expect(find.text('تم الدفع. رقم السند #12'), findsOneWidget);
    expect(find.text('250'), findsNothing);
    expect(storage.values, isNot(contains('expense.ali')));
  });

  testWidgets('what cannot be paid is not sent', (tester) async {
    final (api, service, _) = await connect((_) => jsonReply({}, 500));
    await showScreen(tester, ExpenseScreen(service: service));
    await submit(tester);
    expect(find.text('اختر النوع'), findsOneWidget);
    expect(find.text('اختر العملة'), findsOneWidget);
    await fill(tester, amount: '500.01');
    await submit(tester);
    expect(find.text('رصيد صندوقك غير كافٍ'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).first, '0');
    await submit(tester);
    expect(find.textContaining('أدخل مبلغاً أكبر من صفر'), findsOneWidget);
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('taxes have their own kinds only', (tester) async {
    final (_, service, _) = await connect((_) => jsonReply({}, 500));
    await showScreen(tester, ExpenseScreen(isTax: true, service: service));
    await choose(tester, 'نوع الضريبة', 'ضريبة القيمة');
    expect(find.text('إيجار المكتب'), findsNothing);
  });

  testWidgets('a refusal is shown and the form stays filled', (tester) async {
    final (api, service, storage) = await connect(
      (_) => jsonReply({'detail': 'رصيد صندوقك غير كافٍ. المتاح: 1 USD'}, 409),
    );
    await showScreen(tester, ExpenseScreen(service: service));
    await fill(tester);
    await confirm(tester);
    expect(find.textContaining('المتاح: 1 USD'), findsOneWidget);
    expect(find.text('250'), findsOneWidget);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
    expect(storage.values, isNot(contains('expense.ali')));
    await confirm(tester);
    final keys = {
      for (final request in api.sent('POST'))
        request.headers['Idempotency-Key'],
    };
    expect(keys, hasLength(2), reason: 'a new payment has a key of its own');
  });

  testWidgets('a lost answer is repeated with the same key', (tester) async {
    var lost = true;
    final (api, service, storage) = await connect((_) {
      if (lost) return jsonReply({'detail': 'x'}, 500);
      return jsonReply(_voucher(12));
    });
    await showScreen(tester, ExpenseScreen(service: service));
    await fill(tester);
    await confirm(tester);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    // Nothing else may be paid until it is settled.
    await submit(tester);
    expect(find.text('تأكيد ودفع'), findsNothing);
    expect(storage.values, contains('expense.ali'));

    lost = false;
    await tester.tap(find.text('إعادة المحاولة (لا تكرر الدفع)'));
    await tester.pumpAndSettle();
    final [first, second] = api.sent('POST');
    expect(second.headers['Idempotency-Key'], first.headers['Idempotency-Key']);
    expect(second.body, first.body);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
    expect(storage.values, isNot(contains('expense.ali')));
  });

  testWidgets('the list shows, filters and finds vouchers', (tester) async {
    final (api, service, _) = await connect((request) {
      final query = request.url.queryParameters;
      if (query['entry_id'] == '99') return jsonReply([]);
      if (query['skip'] == '50') return jsonReply([_voucher(1)]);
      return jsonReply([
        _voucher(60, kind: 'exchange'),
        for (var id = 59; id > 10; id--) _voucher(id),
      ]);
    });
    await showScreen(tester, VouchersScreen(service: service));
    expect(find.text('كل السندات المرحّلة في فرعك.'), findsOneWidget);
    expect(find.text('#60'), findsOneWidget);
    expect(find.text('شراء / بيع عملات'), findsOneWidget);
    expect(find.text('قبض: 100.00 USD'), findsOneWidget);
    expect(find.text('دفع: 250.00 ILS'), findsWidgets);

    await tester.scrollUntilVisible(
      find.text('عرض المزيد'),
      800,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(find.text('عرض المزيد'));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('#1'),
      800,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('عرض المزيد'), findsNothing);

    await tester.scrollUntilVisible(
      find.text('نوع السند'),
      -1500,
      scrollable: find.byType(Scrollable).first,
    );
    await choose(tester, 'نوع السند', 'دفع ضرائب');
    expect(api.requests.last.url.queryParameters, {
      'kind': 'tax',
      'skip': '0',
      'limit': '50',
    });
    await tester.enterText(find.byType(TextField), '99');
    await tester.tap(find.byTooltip('بحث'));
    await tester.pumpAndSettle();
    expect(find.text('لا توجد سندات بهذه الشروط.'), findsOneWidget);
  });

  testWidgets('a manager voids an expense once, with a reason', (tester) async {
    var voided = false;
    final (api, service, _) = await connect((request) {
      if (request.method == 'POST') {
        voided = true;
        return jsonReply(_voucher(5, voidReason: 'خطأ في المبلغ'));
      }
      return jsonReply([
        if (voided) _voucher(6, kind: 'expense_void', voids: 5),
        _voucher(5, voidReason: voided ? 'خطأ في المبلغ' : null),
        _voucher(4, kind: 'capital'),
      ]);
    });
    await showScreen(tester, VouchersScreen(service: service));
    await tester.tap(find.text('إلغاء السند'));
    await tester.pumpAndSettle();
    expect(find.textContaining('إيجار المكتب: 250.00 ILS'), findsOneWidget);
    final confirm = find.byKey(const ValueKey('payout-reason-confirm'));
    await tester.tap(confirm);
    await tester.pumpAndSettle();
    expect(api.sent('POST'), isEmpty, reason: 'the reason is missing');
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      ' خطأ في المبلغ ',
    );
    await tester.tap(confirm);
    await tester.pumpAndSettle();
    final request = api.sent('POST').single;
    expect(request.url.path, '/api/expenses/5/void');
    expect(jsonDecode(request.body), {'reason': 'خطأ في المبلغ'});
    expect(find.text('ملغى — خطأ في المبلغ'), findsOneWidget);
    expect(find.textContaining('السند الملغى #5'), findsOneWidget);
    expect(find.text('إلغاء السند'), findsNothing);
  });

  testWidgets('a refused voiding is shown, and employees cannot ask', (
    tester,
  ) async {
    final (_, service, _) = await connect(
      (request) => request.method == 'POST'
          ? jsonReply({'detail': 'أُلغي هذا السند من قبل.'}, 409)
          : jsonReply([_voucher(5)]),
    );
    await showScreen(tester, VouchersScreen(service: service));
    await tester.tap(find.text('إلغاء السند'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      'سبب آخر',
    );
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
    expect(find.text('أُلغي هذا السند من قبل.'), findsOneWidget);

    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
    );
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, VouchersScreen(service: service));
    expect(find.text('#5'), findsOneWidget);
    expect(find.text('إلغاء السند'), findsNothing);
  });

  testWidgets('the filled screens are readable in both themes', (tester) async {
    final (_, service, _) = await connect(
      (_) => jsonReply([
        _voucher(2, kind: 'exchange'),
        _voucher(1),
        _voucher(0, voidReason: 'خطأ'),
      ]),
    );
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final (screen, text) in [
      (ExpenseScreen(service: service), 'دفع من صندوقي'),
      (VouchersScreen(service: service), '#2'),
    ]) {
      for (final mode in [ThemeMode.light, ThemeMode.dark]) {
        ThemeChoice.mode.value = mode;
        await tester.pumpWidget(const SizedBox());
        await showScreen(tester, screen);
        await tester.pumpWidget(themedApp(screen));
        await tester.pumpAndSettle();
        expect(find.text(text), findsOneWidget);
        expectReadable(auditTheme(), '$text ${mode.name}');
      }
    }
  });

  testWidgets('the menu opens what works and nothing else', (tester) async {
    final (_, service, _) = await connect((_) => jsonReply([]));
    Future<void> menu() =>
        showScreen(tester, FinanceScreen(key: UniqueKey(), service: service));
    await menu();
    expect(find.textContaining('Backend'), findsNothing);
    expect(find.text('الأرباح والخسائر اليومية'), findsOneWidget);
    await tester.tap(find.text('سند قيد يدوي'));
    await tester.pumpAndSettle();
    expect(find.byType(FinanceScreen), findsOneWidget);
    expect(find.text('الأرصدة الافتتاحية'), findsOneWidget);
    await tester.tap(find.text('قائمة السندات'));
    await tester.pumpAndSettle();
    expect(find.byType(VouchersScreen), findsOneWidget);

    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
    );
    await tester.pumpWidget(const SizedBox());
    await menu();
    expect(find.text('الأرباح والخسائر اليومية'), findsNothing);
    expect(find.text('الأرصدة الافتتاحية'), findsNothing);
    expect(find.text('دفع مصاريف من الصندوق'), findsOneWidget);
  });

  testWidgets('the daily statement starts with today', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply({}, 500));
    await showScreen(
      tester,
      FinancialStatementScreen.income(
        today: true,
        service: FinancialReportService(apiClient: api.client),
      ),
    );
    final now = DateTime.now();
    expect(
      DateTime.parse(api.requests.single.url.queryParameters['created_from']!),
      DateTime(now.year, now.month, now.day).toUtc(),
    );
  });
}
