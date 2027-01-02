// The complete transfer cycle through the real screens, over HTTP, against a
// running backend that uses an isolated test database:
//
//   flutter test test/transfer_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by backend/tests/transfer_e2e_data.py seed>
//
// Afterwards run `transfer_e2e_data.py verify TAG` to check the accounting.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/incoming_transfer_screen.dart';
import 'package:mobile/outgoing_transfer_screen.dart';
import 'package:mobile/cashbox_balances_screen.dart';
import 'package:mobile/cashbox_statement_screen.dart';
import 'package:mobile/cashboxes_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/cashbox_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/services/valuation_rate_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_details_screen.dart';

import 'package:mobile/transfers_archive_screen.dart';
import 'package:mobile/valuation_rates_screen.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');

/// Delivers every request but can drop a response, as a lost connection does.
class _LossyClient extends http.BaseClient {
  final http.Client _inner = http.Client();
  final List<String> financialKeys = [];
  bool loseNextFinancialResponse = false;

  @override
  void close() => _inner.close();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final key = request.headers['Idempotency-Key'];
    final http.StreamedResponse response;
    try {
      response = await _inner.send(request);
    } catch (error) {
      printOnFailure('${request.method} ${request.url}: $error');
      rethrow;
    }
    if (key == null) return response;
    financialKeys.add(key);
    if (!loseNextFinancialResponse) return response;
    loseNextFinancialResponse = false;
    await response.stream.drain<void>();
    throw http.ClientException('connection lost after the server answered');
  }
}

class _Device {
  _Device(this.storage);

  final MemoryStorage storage;
  final client = _LossyClient();
  late ApiClient api;
  late TransferService transfers;

  /// A fresh process: static state is gone, only the storage remains.
  Future<void> startAndLogin(String username) async {
    AuthService.resetForTesting();
    FinExSession.clear();
    final auth = AuthService(storage: storage);
    final user = AuthService.validateUserProfile(
      await auth.login(username: username, password: _password),
    );
    FinExSession.setVerifiedSession(
      user: user['username'] as String,
      branch: '${user['branch_id']}',
      branchLabel: '${user['branch_id']}',
      manager: user['role'] == 'manager',
      grants: {
        for (final entry in user.entries)
          if (entry.key.startsWith('can_') && entry.value is bool)
            entry.key.substring(4): entry.value as bool,
      },
    );
    api = ApiClient(authService: auth, client: client);
    transfers = TransferService(
      apiClient: api,
      store: PendingOperationStore(storage: storage),
    );
  }
}

({
  Future<void> Function(bool Function() done, Object what) waitUntil,
  Future<void> Function(Finder finder) waitFor,
  Future<void> Function(Finder finder) tap,
  Future<void> Function(Widget screen) show,
})
_helpers(WidgetTester tester) {
  Future<void> waitUntil(bool Function() done, Object what) async {
    for (var i = 0; i < 200; i++) {
      if (done()) {
        await tester.pump(const Duration(milliseconds: 400));
        return;
      }
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 25)),
      );
      await tester.pump(const Duration(milliseconds: 25));
    }
    final texts = tester
        .widgetList<Text>(find.byType(Text))
        .map((widget) => widget.data)
        .join(' | ');
    fail('Not found: $what\nOn screen: $texts');
  }

  Future<void> waitFor(Finder finder) =>
      waitUntil(() => finder.evaluate().isNotEmpty, finder);

  Future<void> tap(Finder finder) async {
    await waitFor(finder);
    await tester.ensureVisible(finder.last);
    await tester.tap(finder.last);
    await tester.pump(const Duration(milliseconds: 400));
  }

  Future<void> show(Widget screen) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(MaterialApp(home: screen));
  }

  return (waitUntil: waitUntil, waitFor: waitFor, tap: tap, show: show);
}

void main() {
  testWidgets(
    'issue, collect and pay out with lost responses',
    (tester) async {
      HttpOverrides.global = null;
      tester.view
        ..physicalSize = const Size(1000, 2400)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      final (:waitUntil, :waitFor, :tap, :show) = _helpers(tester);
      final sender = _Device(MemoryStorage());
      Widget issueScreen() => OutgoingTransferScreen(
        transferService: sender.transfers,
        customerService: CustomerService(apiClient: sender.api),
        branchService: BranchService(apiClient: sender.api),
      );
      Finder field(String hint) => find.widgetWithText(TextFormField, hint);

      // 1. The employee fills in the real form and issues the transfer.
      await tester.runAsync(() => sender.startAndLogin('send-$_tag'));
      await show(issueScreen());
      await tap(field('اختيار زبون من قاعدة البيانات'));
      await tap(find.text('cust-$_tag'));
      await tap(field('اختيار مستفيد مسجل لهذا الزبون'));
      await tap(find.text('إضافة مستفيد جديد'));
      for (final (label, value) in [
        ('اسم المستفيد', 'مستفيد $_tag'),
        ('المدينة', 'رام الله'),
        ('رقم المحمول (اختياري)', '0591111111'),
      ]) {
        final input = find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(TextField, label),
        );
        await waitFor(input);
        await tester.enterText(input, value);
      }
      await tap(find.text('حفظ'));
      await waitFor(
        find.descendant(
          of: find.byType(Form),
          matching: find.text('مستفيد $_tag'),
        ),
      );
      await tap(find.byType(DropdownButton<int>).at(0));
      await tester.scrollUntilVisible(
        find.text('recv-$_tag'),
        1000,
        scrollable: find.byType(Scrollable).last,
        maxScrolls: 200,
      );
      await tap(find.text('recv-$_tag'));
      await tester.enterText(field('0.00').first, '100');
      await tester.enterText(field('0.00').last, '2.5');
      await tester.pump();

      // 2-3. The backend creates it, but the response is lost.
      sender.client.loseNextFinancialResponse = true;
      await tap(find.byKey(const ValueKey('issue-button')));
      await tap(find.text('تأكيد الإصدار'));
      await waitFor(find.text('عملية غير مؤكدة النتيجة'));
      expect(find.byType(TransferDetailsScreen), findsNothing);
      expect(
        tester
            .widget<ElevatedButton>(find.byKey(const ValueKey('issue-button')))
            .onPressed,
        isNull,
      );

      // 4. After an application restart the same operation is retried.
      await tester.runAsync(() => sender.startAndLogin('send-$_tag'));
      await show(issueScreen());
      await tap(find.text('إعادة المحاولة'));
      await waitFor(find.byKey(const ValueKey('transfer-qr')));
      expect(sender.client.financialKeys, hasLength(2));
      expect(sender.client.financialKeys.toSet(), hasLength(1));
      final issued = tester.widget<TransferDetailsScreen>(
        find.byType(TransferDetailsScreen),
      );
      final reference = issued.transfer.reference;
      expect(reference, startsWith('FX-'));
      expect(find.text(reference), findsOneWidget);
      expect(find.text('بانتظار التحصيل من المرسل'), findsOneWidget);
      expect(find.text('102.50 USD'), findsOneWidget);

      // 6. The same employee collects the money. A double tap sends once.
      await waitFor(find.byKey(const ValueKey('collect-button')));
      final collect = find.byKey(const ValueKey('collect-button'));
      await tester.tap(collect);
      await tester.tap(collect, warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 400));
      await tap(find.text('تأكيد'));
      await waitFor(find.textContaining('أكد الخادم تحصيل الحوالة'));
      expect(find.text('محصّلة وبانتظار الصرف'), findsOneWidget);
      expect(sender.client.financialKeys, hasLength(3));

      // The money is in the collecting employee's own cashbox, USD only.
      final senderCashbox = CashboxService(apiClient: sender.api);
      await show(CashboxBalancesScreen(service: senderCashbox));
      await waitFor(find.text('1102.50 USD'));
      for (final code in ['ILS', 'JOD', 'EUR']) {
        expect(find.text('0.00 $code'), findsOneWidget);
      }
      await tap(find.text('كشف حركة صندوقي'));
      await waitFor(find.text('قبض 102.50 USD'));
      expect(find.textContaining('الحوالة: $reference'), findsOneWidget);
      expect(find.text('الحركات (1)'), findsOneWidget);

      // 5. The receiving employee, who may only pay out, finds the transfer.
      final receiver = _Device(MemoryStorage());
      await tester.runAsync(() => receiver.startAndLogin('recv-$_tag'));
      final byQr = await tester.runAsync(
        () => receiver.transfers.findByQr(issued.qrToken!),
      );
      expect(
        byQr!.reference,
        reference,
        reason: 'the shown QR is the original',
      );
      await show(IncomingTransferScreen(transferService: receiver.transfers));
      await tester.enterText(find.byType(TextField), reference.toUpperCase());
      await tap(find.text('بحث وتحقق'));
      final payout = find.byKey(const ValueKey('payout-button'));
      await waitFor(payout);
      expect(tester.widget<ElevatedButton>(payout).onPressed, isNull);

      // 7-8. Payout succeeds on the server, but the response is lost.
      await tap(find.byKey(const ValueKey('identity-checked')));
      receiver.client.loseNextFinancialResponse = true;
      await tap(payout);
      await tap(find.text('تأكيد'));
      await waitFor(find.text('عملية غير مؤكدة النتيجة'));
      expect(find.textContaining('أكد الخادم صرف الحوالة'), findsNothing);
      expect(tester.widget<ElevatedButton>(payout).onPressed, isNull);

      await tap(find.text('إعادة المحاولة'));
      await waitFor(find.textContaining('أكد الخادم صرف الحوالة'));
      expect(find.text('مصروفة للمستفيد'), findsOneWidget);
      expect(payout, findsNothing);
      expect(receiver.client.financialKeys, hasLength(2));
      expect(receiver.client.financialKeys.toSet(), hasLength(1));

      await show(
        CashboxStatementScreen(
          service: CashboxService(apiClient: receiver.api),
        ),
      );
      await waitFor(find.text('صرف 100.00 USD'));
      expect(find.text('الحركات (1)'), findsOneWidget);

      // Another payout with a new key, as from a stale screen, is refused.
      String? refusal;
      receiver.transfers
          .payout(byQr, byQr.cashboxIds.single)
          .then((_) => refusal = 'paid twice')
          .catchError((Object error) => refusal = '$error');
      await waitUntil(() => refusal != null, 'an answer to the second payout');
      expect(refusal, contains('الحوالة غير جاهزة للصرف'));
      List<PendingOperation>? leftovers;
      receiver.transfers.pending().then((value) => leftovers = value);
      await waitUntil(() => leftovers != null, 'the pending operations');
      expect(leftovers, isEmpty);
      await tester.pumpWidget(const SizedBox());
      sender.client.close();
      receiver.client.close();
      // Lets the idle-connection timers of the HTTP clients run out.
      await tester.pump(const Duration(minutes: 1));
    },
    skip: _tag.isEmpty,
    timeout: const Timeout(Duration(minutes: 2)),
  );

  testWidgets(
    'a currency works only after its official rate is registered',
    (tester) async {
      HttpOverrides.global = null;
      tester.view
        ..physicalSize = const Size(1000, 2800)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final (:waitUntil, :waitFor, :tap, :show) = _helpers(tester);
      // Static futures of the first test belong to its finished zone.
      AuthService.resetForTesting();
      PendingOperationStore.resetForTesting();
      final manager = _Device(MemoryStorage());
      await tester.runAsync(() => manager.startAndLogin('mgr-$_tag'));

      Future<T> call<T>(Future<T> future) async {
        T? result;
        Object? failure;
        future.then<void>(
          (value) => result = value,
          onError: (Object error) => failure = error,
        );
        await waitUntil(() => result != null || failure != null, 'an answer');
        if (failure != null) throw failure!;
        return result as T;
      }

      final ils = (await call(manager.transfers.currencies()))
          .singleWhere((currency) => currency.code == 'ILS');
      expect(ils.available, isFalse);
      Future<TransferOutcome> issue() => call(
        manager.transfers.create(
          CreateTransferRequest(
            customerId: const int.fromEnvironment('E2E_CUSTOMER'),
            beneficiaryId: const int.fromEnvironment('E2E_BENEFICIARY'),
            currencyId: ils.id,
            receivingBranchId: const int.fromEnvironment('E2E_BRANCH'),
            amount: '100',
            fee: '2.5',
            summary: 'ILS',
          ),
        ),
      );
      await expectLater(
        issue(),
        throwsA(
          isA<TransferRejected>().having(
            (error) => error.message,
            'message',
            contains('غير مفعّلة محاسبياً'),
          ),
        ),
      );
      final cashbox = CashboxService(apiClient: manager.api);
      await show(CashboxBalancesScreen(service: cashbox));
      await waitFor(find.text('0.00 ILS'));
      expect(find.textContaining('غير مفعّلة محاسبياً'), findsNWidgets(3));

      await show(
        ValuationRatesScreen(
          service: ValuationRateService(apiClient: manager.api),
        ),
      );
      await tap(find.byKey(const ValueKey('valuation-currency')));
      await tap(find.text('ILS'));
      await tester.enterText(
        find.byKey(const ValueKey('valuation-rate')),
        '0.27',
      );
      await tester.enterText(
        find.byKey(const ValueKey('valuation-source')),
        'E2E test only',
      );
      await tap(find.byKey(const ValueKey('valuation-add')));
      await tap(find.text('تأكيد'));
      await waitFor(find.text('1 ILS = 0.27 USD'));

      final transfer = (await issue()).transfer;
      await call(
        manager.transfers.collect(transfer, transfer.cashboxIds.single),
      );
      await show(CashboxBalancesScreen(service: cashbox));
      await waitFor(find.text('102.50 ILS'));
      expect(find.text('0.00 USD'), findsOneWidget);
      expect(find.textContaining('غير مفعّلة محاسبياً'), findsNWidgets(2));

      // Cancelled from the archive: the money leaves the cashbox again.
      await show(TransfersArchiveScreen(transferService: manager.transfers));
      await tap(find.textContaining('محصّلة وبانتظار الصرف'));
      await tap(find.byKey(const ValueKey('cancel-transfer')));
      await tester.enterText(
        find.byKey(const ValueKey('payout-reason')),
        'طلب الزبون الإلغاء',
      );
      await tap(find.byKey(const ValueKey('payout-reason-confirm')));
      await waitFor(find.text('سبب الإلغاء: طلب الزبون الإلغاء'));
      expect(find.text('ملغاة'), findsOneWidget);
      expect(find.byKey(const ValueKey('transfer-qr')), findsNothing);
      await show(CashboxBalancesScreen(service: cashbox));
      await waitFor(find.text('0.00 ILS'));
      expect(find.text('102.50 ILS'), findsNothing);

      // Other branches stay out of the manager's list.
      await show(CashboxesScreen(service: cashbox));
      await waitFor(find.textContaining('mgr-$_tag'));
      expect(find.textContaining('send-'), findsNothing);
      expect(find.textContaining('recv-'), findsNothing);

      await tester.pumpWidget(const SizedBox());
      manager.client.close();
      await tester.pump(const Duration(minutes: 1));
    },
    skip: _tag.isEmpty,
    timeout: const Timeout(Duration(minutes: 1)),
  );
}
