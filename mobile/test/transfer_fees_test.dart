import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/outgoing_transfer_screen.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_fees_screen.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _currency(
  int id,
  String code, [
  String? type,
  String? value,
]) => {
  'currency_id': id,
  'currency_code': code,
  'available': true,
  'fee_type': type,
  'fee_value': value,
};

final _type = find.byKey(const ValueKey('fee-type'));
final _value = find.byKey(const ValueKey('fee-value'));
final _save = find.byKey(const ValueKey('fee-save'));

void main() {
  tearDown(() {
    FinExSession.clear();
    BranchDirectory.records.value = [];
  });

  TransferService serviceOf(RecordingApi api) => TransferService(
    apiClient: api.client,
    store: PendingOperationStore(storage: MemoryStorage()),
    currentUser: () => 'ali',
  );

  test('a percentage is rounded half up to cents, like the backend', () {
    for (final (amount, value, fee) in [
      (100000, 150, 1500),
      (1000, 25, 3), // 0.025
      (49, 100, 0),
      (50, 100, 1),
      (99999999999999999, 10000, 99999999999999999),
    ]) {
      expect(TransferFeeType.percent.feeFor(amount, value), fee);
    }
    expect(TransferFeeType.fixed.feeFor(1, 1000), 1000);
  });

  testWidgets('the manager sets a percentage, a fixed fee and manual entry', (
    tester,
  ) async {
    var usd = _currency(3, 'USD');
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'PUT') {
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        final manual = body['fee_type'] == 'manual';
        usd = _currency(
          3,
          'USD',
          manual ? null : body['fee_type'] as String,
          body['fee_value'] as String?,
        );
      }
      return jsonReply([usd, _currency(1, 'ILS', 'fixed', '10.00')]);
    });
    await showScreen(tester, TransferFeesScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    expect(find.text('ثابتة: 10.00 ILS لكل حوالة'), findsOneWidget);
    expect(find.text('يدوية: يُدخلها الموظف'), findsOneWidget);

    Future<void> choose(String type) async {
      await tester.tap(find.byKey(const ValueKey('fee-USD')));
      await tester.pumpAndSettle();
      await tester.tap(_type);
      await tester.pumpAndSettle();
      await tester.tap(find.text(type).last);
      await tester.pumpAndSettle();
    }

    await choose('مئوية');
    for (final wrong in ['', '100.01', '1.555', '-1', 'x']) {
      await tester.enterText(_value, wrong);
      await tester.tap(_save);
      await tester.pumpAndSettle();
      expect(find.textContaining('أدخل نسبة'), findsOneWidget, reason: wrong);
    }
    expect(api.sent('PUT'), isEmpty);
    await tester.enterText(_value, '1.5');
    await tester.pump();
    expect(find.textContaining('هي 15.00 USD'), findsOneWidget);
    await tester.tap(_save);
    await tester.pumpAndSettle();
    expect(api.sent('PUT').single.url.path, endsWith('/transfers/fees'));
    expect(jsonDecode(api.sent('PUT').single.body), {
      'currency_id': 3,
      'fee_type': 'percent',
      'fee_value': '1.50',
    });
    expect(find.text('مئوية: 1.50% من مبلغ الحوالة'), findsOneWidget);

    await choose('ثابتة');
    await tester.enterText(_value, '7');
    await tester.tap(_save);
    await tester.pumpAndSettle();
    expect(find.text('ثابتة: 7.00 USD لكل حوالة'), findsOneWidget);

    await choose('يدوية');
    expect(_value, findsNothing);
    await tester.tap(_save);
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('PUT').last.body), {
      'currency_id': 3,
      'fee_type': 'manual',
    });
    expect(find.text('يدوية: يُدخلها الموظف'), findsOneWidget);
  });

  testWidgets('a refused change is shown and changes nothing', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'PUT'
          ? jsonReply({'detail': 'العملة أو قيمة العمولة غير صالحة.'}, 409)
          : jsonReply([_currency(3, 'USD', 'fixed', '5.00')]),
    );
    await showScreen(tester, TransferFeesScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('fee-USD')));
    await tester.pumpAndSettle();
    await tester.tap(_save);
    await tester.pumpAndSettle();
    expect(find.text('العملة أو قيمة العمولة غير صالحة.'), findsOneWidget);
    expect(find.text('ثابتة: 5.00 USD لكل حوالة'), findsOneWidget);
  });

  testWidgets('an employee is not offered the setting', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply([]));
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: false,
    );
    await showScreen(tester, TransferFeesScreen(service: serviceOf(api)));
    expect(find.textContaining('مدير الفرع فقط'), findsOneWidget);
    expect(api.requests, isEmpty);
  });

  testWidgets('issuing uses the fee of the chosen currency', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => jsonReply(
        request.url.path.endsWith('/currencies')
            ? [
                _currency(3, 'USD', 'percent', '1.50'),
                _currency(1, 'ILS', 'fixed', '10.00'),
                _currency(2, 'JOD'),
              ]
            : [],
      ),
    );
    await showScreen(
      tester,
      OutgoingTransferScreen(
        transferService: serviceOf(api),
        customerService: CustomerService(apiClient: api.client),
        branchService: BranchService(apiClient: api.client),
      ),
    );
    await tester.pumpAndSettle();
    final money = find.widgetWithText(TextFormField, '0.00');
    expect(money, findsOneWidget); // The amount; the fee is not entered.
    await tester.enterText(money, '1000');
    await tester.pumpAndSettle();
    expect(find.text('15.00'), findsOneWidget);
    expect(find.text('1015.00'), findsOneWidget);

    Future<void> pick(String code) async {
      await tester.tap(find.byKey(const ValueKey('currency-3')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(code).last);
      await tester.pumpAndSettle();
    }

    await pick('ILS');
    expect(find.text('1010.00'), findsOneWidget);
    expect(find.textContaining('ثابتة: 10.00 ILS'), findsOneWidget);

    await pick('JOD');
    expect(find.textContaining('فأدخلها يدوياً'), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextFormField, '0.00').last,
      '4',
    );
    await tester.pumpAndSettle();
    expect(find.text('1004.00'), findsOneWidget);
  });
}
