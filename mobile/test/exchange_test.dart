import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/currency_predictions_screen.dart';
import 'package:mobile/exchange_rates_screen.dart';
import 'package:mobile/exchange_records_screen.dart';
import 'package:mobile/exchange_screen.dart';
import 'package:mobile/prediction_mark.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/exchange_service.dart';
import 'package:mobile/services/pending_operation_store.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

const _codes = {'USD': 1, 'ILS': 2, 'JOD': 3, 'EUR': 4};

Map<String, dynamic> _options({String margin = '0.00'}) => {
  'currencies': [
    for (final MapEntry(:key, :value) in _codes.entries)
      {'currency_id': value, 'currency_code': key, 'available': true},
  ],
  'rates': [
    _rate(1, 'USD', 'ILS', '3.60000000', '3.70000000', margin),
    _rate(2, 'USD', 'JOD', '0.70800000', '0.71000000', margin),
  ],
  'approval_threshold_usd': '5000',
};

Map<String, dynamic> _rate(
  int id,
  String base,
  String quote,
  String buy,
  String sell,
  String margin,
) => {
  'rate_id': id,
  'base_currency_id': _codes[base],
  'quote_currency_id': _codes[quote],
  'buy_rate': buy,
  'sell_rate': sell,
  'margin_percent': margin,
  'updated_by': 1,
  'updated_at': '2026-12-22T10:00:00Z',
};

Map<String, dynamic> _record({String status = 'completed'}) => {
  'transaction_id': 55,
  'operation': 'buy',
  'category': 'quick',
  'status': status,
  'base_currency_code': 'USD',
  'quote_currency_code': 'ILS',
  'base_amount': '100.00',
  'quote_amount': '360.00',
  'rate': '3.60000000',
  'current_rate': '3.50000000',
  'customer_id': null,
  'customer_name': null,
  'employee_id': 7,
  'employee_name': 'Ali',
  'branch_name': 'الخليل',
  'notes': null,
  'review_notes': null,
  'reviewed_by_name': null,
  'created_at': '2026-12-22T10:00:00Z',
};

void main() {
  tearDown(FinExSession.clear);

  /// Exchanges are answered by [post]; everything else by the fixed replies.
  Future<(RecordingApi, ExchangeService, MemoryStorage)> connect(
    http.Response Function(http.Request request) post, {
    String margin = '0.00',
  }) async {
    // Here, so that its future belongs to the fake clock of the test.
    PendingOperationStore.resetForTesting();
    final api = await RecordingApi.signIn((request) {
      if (request.method != 'GET') return post(request);
      final path = request.url.path;
      if (path == '/exchanges/options') return jsonReply(_options(margin: margin));
      if (path == '/api/customers') {
        return jsonReply([
          {'customer_id': 9, 'full_name_ar': 'أحمد', 'phone': '0590000000'},
        ]);
      }
      if (path.endsWith('/history')) return jsonReply([]);
      return jsonReply([_record(status: 'pending')]);
    });
    final storage = MemoryStorage();
    final service = ExchangeService(
      apiClient: api.client,
      store: PendingOperationStore(storage: storage, name: 'exchange'),
    );
    return (api, service, storage);
  }

  Future<void> open(
    WidgetTester tester,
    RecordingApi api,
    ExchangeService service,
  ) => showScreen(
    tester,
    ExchangeScreen(
      service: service,
      customerService: CustomerService(apiClient: api.client),
    ),
  );

  Finder field(String label) => find.byKey(ValueKey('exchange-$label'));
  String textOf(WidgetTester tester, String label) =>
      tester.widget<TextField>(field(label)).controller!.text;

  Future<void> confirm(WidgetTester tester) async {
    await tester.tap(find.text('تنفيذ'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد وتنفيذ'));
    await tester.pumpAndSettle();
  }

  test('amounts are exact and rounded as PostgreSQL rounds them', () {
    BigInt cents(String text) => parseDecimal(text, 2)!;
    BigInt rate(String text) => parseDecimal(text, 8)!;
    expect(formatDecimal(quoteFor(cents('1.05'), rate('0.1')), 2), '0.11');
    expect(formatDecimal(quoteFor(cents('100'), rate('3.605')), 2), '360.50');
    expect(formatDecimal(baseFor(cents('100'), rate('0.71')), 2), '140.85');
    expect(formatDecimal(rateFor(cents('3'), cents('10')), 8), '3.33333333');
    expect(trimDecimal('3.60000000'), '3.60');
    expect(trimDecimal('0.00', keep: 0), '0');
    expect(trimDecimal('5000', keep: 0), '5000');
    for (final bad in ['', '.', '0', '0.00', '1.234', '-1', '1e5', 'NaN']) {
      expect(parseDecimal(bad, 2), isNull, reason: bad);
    }
  });

  testWidgets('buying sends exact amounts at the official rate', (tester) async {
    final (api, service, storage) = await connect(
      (_) => jsonReply(_record(), 201),
    );
    await open(tester, api, service);
    expect(textOf(tester, 'سعر الصرف'), '3.60');
    await tester.enterText(field('المبلغ'), '100');
    await tester.pump();
    expect(textOf(tester, 'الناتج النهائي'), '360.00');

    await tester.tap(find.text('تنفيذ'));
    await tester.pumpAndSettle();
    expect(find.textContaining('تستلم من الزبون: 100.00 USD'), findsOneWidget);
    expect(find.textContaining('تدفع للزبون: 360.00 ILS'), findsOneWidget);
    expect(api.sent('POST'), isEmpty);
    await tester.tap(find.text('تأكيد وتنفيذ'));
    await tester.pumpAndSettle();

    final sent = api.sent('POST').single;
    expect(jsonDecode(sent.body), {
      'operation': 'buy',
      'category': 'quick',
      'base_currency_id': 1,
      'quote_currency_id': 2,
      'base_amount': '100.00',
      'quote_amount': '360.00',
      'rate': '3.60',
      'customer_id': null,
      'notes': null,
    });
    expect(sent.headers['Idempotency-Key'], hasLength(36));
    expect(find.textContaining('العملية #55: منفذة'), findsOneWidget);
    expect(textOf(tester, 'المبلغ'), isEmpty);
    expect(storage.values, isEmpty);
  });

  testWidgets('selling USD for JOD starts from the JOD', (tester) async {
    final (api, service, _) = await connect((_) => jsonReply(_record(), 201));
    await open(tester, api, service);
    await tester.tap(find.text('بيع'));
    await tester.tap(find.text('USD/JOD'));
    await tester.pump();
    await tester.enterText(field('المبلغ'), '100');
    await tester.pump();
    expect(textOf(tester, 'الناتج النهائي'), '140.85');
    await confirm(tester);
    expect(
      api.lastBody,
      allOf(
        containsPair('operation', 'sell'),
        containsPair('base_amount', '140.85'),
        containsPair('quote_amount', '100.00'),
        containsPair('rate', '0.71'),
      ),
    );
  });

  testWidgets('an agreed result sets the rate, and the margin is shown', (
    tester,
  ) async {
    final (api, service, _) = await connect(
      (_) => jsonReply(_record(), 201),
      margin: '1.50',
    );
    await open(tester, api, service);
    expect(find.textContaining('بنسبة 1.5%'), findsOneWidget);
    await tester.enterText(field('المبلغ'), '300');
    await tester.pump();
    await tester.enterText(field('الناتج النهائي'), '1085');
    await tester.pump();
    expect(textOf(tester, 'سعر الصرف'), '3.61666667');
    await confirm(tester);
    expect(
      jsonDecode(api.sent('POST').single.body),
      containsPair('quote_amount', '1085.00'),
    );
  });

  testWidgets('a pair without a rate cannot be traded', (tester) async {
    final (api, service, _) = await connect((_) => jsonReply(_record(), 201));
    await open(tester, api, service);
    await tester.tap(find.text('EUR/ILS'));
    await tester.pump();
    expect(find.textContaining('لا يوجد سعر معتمد'), findsOneWidget);
    await tester.enterText(field('المبلغ'), '100');
    await tester.tap(find.text('تنفيذ'));
    await tester.pumpAndSettle();
    expect(find.text('تأكيد وتنفيذ'), findsNothing);
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('a cash exchange needs a registered customer', (tester) async {
    final (api, service, _) = await connect(
      (_) => jsonReply(_record(status: 'pending'), 201),
    );
    await open(tester, api, service);
    await tester.tap(find.text('تعاملات نقدية'));
    await tester.enterText(field('المبلغ'), '6000');
    await tester.tap(find.text('تنفيذ'));
    await tester.pumpAndSettle();
    expect(find.textContaining('اختر الزبون المسجل'), findsOneWidget);

    await tester.tap(find.text('اضغط لاختيار زبون مسجل'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('أحمد'));
    await tester.pumpAndSettle();
    await confirm(tester);
    expect(api.lastBody, containsPair('customer_id', 9));
    expect(api.lastBody, containsPair('category', 'cash'));
    // Nothing was paid yet, and the employee is told so.
    expect(find.text('بانتظار موافقة المدير'), findsOneWidget);
    expect(find.textContaining('لا تسلّم أي مبلغ'), findsOneWidget);
  });

  testWidgets('a refusal is shown, keeps the form and frees the next key', (
    tester,
  ) async {
    final (api, service, storage) = await connect(
      (_) => jsonReply({'detail': 'رصيد الصندوق لا يكفي'}, 409),
    );
    await open(tester, api, service);
    await tester.enterText(field('المبلغ'), '100');
    await confirm(tester);
    expect(find.textContaining('رصيد الصندوق لا يكفي'), findsOneWidget);
    expect(textOf(tester, 'المبلغ'), '100');
    expect(storage.values, isEmpty);
  });

  testWidgets('a lost answer blocks new exchanges until the same key is retried', (
    tester,
  ) async {
    var lost = true;
    final (api, service, storage) = await connect((_) {
      if (lost) throw http.ClientException('connection lost');
      return jsonReply(_record(), 201);
    });
    await open(tester, api, service);
    await tester.enterText(field('المبلغ'), '100');
    await confirm(tester);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    expect(storage.values, hasLength(1));
    await tester.tap(find.text('تنفيذ'));
    await tester.pumpAndSettle();
    expect(find.text('تأكيد وتنفيذ'), findsNothing);

    lost = false;
    await tester.tap(find.textContaining('إعادة المحاولة'));
    await tester.pumpAndSettle();
    final sent = api.sent('POST');
    expect(sent, hasLength(2));
    expect(sent[0].headers['Idempotency-Key'], sent[1].headers['Idempotency-Key']);
    expect(sent[0].body, sent[1].body);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
    expect(storage.values, isEmpty);
  });

  test('two exchanges are never sent at once', () async {
    final (api, service, _) = await connect((_) => jsonReply(_record(), 201));
    final first = service.create({'a': 1}, summary: 'x');
    await expectLater(
      service.create({'a': 2}, summary: 'y'),
      throwsA(isA<TransferException>()),
    );
    expect((await first).id, 55);
    expect(api.sent('POST'), hasLength(1));
  });

  testWidgets('a manager approves a pending exchange', (tester) async {
    final (api, service, _) = await connect((_) => jsonReply(_record()));
    await showScreen(
      tester,
      ExchangeRecordsScreen(pendingOnly: true, service: service),
    );
    expect(api.requests.last.url.queryParameters['status'], 'pending');
    expect(find.textContaining('السعر المعتمد الآن: 3.50'), findsOneWidget);
    expect(find.text('إلغاء الطلب'), findsNothing);
    await tester.tap(find.text('موافقة'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
    final sent = api.sent('POST').single;
    expect(sent.url.path, '/exchanges/55/decision');
    expect(jsonDecode(sent.body)['decision'], 'approve');
  });

  testWidgets('an employee may only cancel a pending exchange', (tester) async {
    final (_, service, _) = await connect((_) => jsonReply(_record()));
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: false,
    );
    await showScreen(tester, ExchangeRecordsScreen(service: service));
    expect(find.text('إلغاء الطلب'), findsOneWidget);
    expect(find.text('موافقة'), findsNothing);
    expect(find.text('رفض'), findsNothing);
  });

  testWidgets('a completed exchange is taken back with a reason', (
    tester,
  ) async {
    var state = <String, dynamic>{..._record(), 'can_cancel': true};
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'GET') return jsonReply([state]);
      state = {
        ..._record(status: 'cancelled'),
        'cancel_reason': 'خطأ في المبلغ',
      };
      return jsonReply(state);
    });
    final service = ExchangeService(
      apiClient: api.client,
      store: PendingOperationStore(storage: MemoryStorage(), name: 'exchange'),
    );
    await showScreen(tester, ExchangeRecordsScreen(service: service));
    await tester.tap(find.text('إلغاء العملية'));
    await tester.pumpAndSettle();
    expect(
      find.textContaining('يعود 360.00 ILS إلى صندوق Ali، ويخرج منه 100.00 USD'),
      findsOneWidget,
    );
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      'خطأ في المبلغ',
    );
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
    final sent = api.sent('POST').single;
    expect(sent.url.path, '/exchanges/55/cancellation');
    expect(jsonDecode(sent.body), {'reason': 'خطأ في المبلغ'});
    expect(find.textContaining('سبب الإلغاء: خطأ في المبلغ'), findsOneWidget);
    expect(find.text('إلغاء العملية'), findsNothing);
    expect(find.text('طباعة السند'), findsNothing);
  });

  testWidgets('a manager saves rates and the margin on the server', (
    tester,
  ) async {
    final (api, service, _) = await connect((_) => jsonReply({}, 201));
    await showScreen(tester, ExchangeRatesScreen(service: service));
    expect(find.text('3.60'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.edit_outlined).first);
    await tester.pumpAndSettle();
    final inputs = find.byType(TextFormField);
    await tester.enterText(inputs.at(0), '3.65');
    await tester.enterText(inputs.at(1), '3.5');
    await tester.enterText(inputs.at(2), '6');
    await tester.tap(find.text('حفظ السعر'));
    await tester.pumpAndSettle();
    expect(find.text('سعر البيع أقل من سعر الشراء'), findsOneWidget);
    expect(find.text('أقصى هامش مسموح 5%'), findsOneWidget);
    await tester.enterText(inputs.at(1), '3.75');
    await tester.enterText(inputs.at(2), '1');
    await tester.tap(find.text('حفظ السعر'));
    await tester.pumpAndSettle();
    expect(api.sent('PATCH').single.url.path, '/exchange-rates/1');
    expect(jsonDecode(api.sent('PATCH').single.body), {
      'buy_rate': '3.65',
      'sell_rate': '3.75',
      'margin_percent': '1',
    });

    // The second pair has no rate yet.
    await tester.tap(find.byIcon(Icons.edit_outlined).at(1));
    await tester.pumpAndSettle();
    await tester.enterText(inputs.at(0), '4');
    await tester.enterText(inputs.at(1), '4.1');
    await tester.tap(find.text('حفظ السعر'));
    await tester.pumpAndSettle();
    expect(api.sent('POST').single.url.path, '/exchange-rates');
    expect(
      jsonDecode(api.sent('POST').single.body),
      allOf(
        containsPair('base_currency_id', _codes['EUR']),
        containsPair('quote_currency_id', _codes['ILS']),
        containsPair('margin_percent', '0'),
      ),
    );
  });

  for (final manager in [true, false]) {
    testWidgets('${manager ? 'a manager' : 'an employee'} reads the rates from '
        'right to left, with marks as predictions', (tester) async {
      final (_, service, _) = await connect((_) => jsonReply({}));
      FinExSession.setVerifiedSession(
        user: 'ali',
        branch: '1',
        branchLabel: 'الخليل',
        manager: manager,
      );
      addTearDown(() => CurrencyPredictionsStore.updateFromBackend([]));
      await showScreen(tester, ExchangeRatesScreen(service: service));
      CurrencyPredictionsStore.updateFromBackend([
        for (final (pair, direction) in [
          ('USD/ILS', 'up'),
          ('EUR/ILS', 'down'),
          ('JOD/ILS', 'stable'),
        ])
          CurrencyPrediction(pair: pair, direction: direction, days: 1),
      ]);
      await tester.pumpAndSettle();

      double x(Finder finder) => tester.getCenter(finder).dx;
      final marks = find.byType(PredictionMark);
      final heading = [
        for (final label in ['أسعار العملات', 'شراء', 'بيع', 'التوقع'])
          x(find.text(label)),
      ];
      expect(heading, [...heading]..sort((a, b) => b.compareTo(a)));
      // Every column is below its heading, with the edit button or without it.
      expect(
        find.byIcon(Icons.edit_outlined),
        manager ? findsWidgets : findsNothing,
      );
      final row = [
        for (final cell in [
          find.text('USD/ILS'),
          find.text('3.60'),
          find.text('3.70'),
          marks.first,
        ])
          x(cell),
      ];
      for (var i = 0; i < row.length; i++) {
        expect(row[i], moreOrLessEquals(heading[i], epsilon: 1));
      }

      expect(
        tester.widgetList<PredictionMark>(marks).map((mark) => mark.direction),
        ['up', 'down', 'stable'],
      );
      for (final word in ['ارتفاع', 'انخفاض', 'استقرار']) {
        expect(find.text(word), findsNothing);
      }
    });
  }
}
