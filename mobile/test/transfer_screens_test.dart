import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_details_screen.dart';

import 'transfer_test_support.dart';

const _issuer = {'issue_transfers': true};
const _cashier = {'payout_transfers': true};
final _collect = find.byKey(const ValueKey('collect-button'));
final _payout = find.byKey(const ValueKey('payout-button'));

void main() {
  late FakeTransferBackend backend;
  late TransferService service;

  // Called inside each test: static futures made in setUp would belong to
  // another zone and never complete under the fake clock.
  Future<void> signIn(String branch, Map<String, bool> grants) async {
    AuthService.resetForTesting();
    PendingOperationStore.resetForTesting();
    backend = FakeTransferBackend();
    service = await signedInService(MemoryStorage(), backend);
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: branch,
      branchLabel: branch,
      grants: grants,
    );
  }

  Future<void> show(
    WidgetTester tester,
    String status, {
    String? qrToken,
    bool canCancel = false,
  }) async {
    tester.view
      ..physicalSize = const Size(900, 2000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        home: TransferDetailsScreen(
          transfer: TransferView.fromJson({
            ...transferJson(status: status),
            'qr_token': qrToken,
            'can_cancel': canCancel,
          }),
          service: service,
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  Future<void> confirm(WidgetTester tester, Finder button) async {
    await tester.tap(button);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(find.text('تأكيد'));
    await tester.pump();
  }

  bool enabled(WidgetTester tester, Finder button) =>
      tester.widget<ElevatedButton>(button).onPressed != null;

  testWidgets('shows progress and success only after the backend confirms', (
    tester,
  ) async {
    await signIn('1', _issuer);
    await show(tester, 'pending');
    final gate = Completer<void>();
    backend.onResponse = () => gate.future;

    await confirm(tester, _collect);
    await tester.pump(const Duration(milliseconds: 400));
    expect(enabled(tester, _collect), isFalse);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.textContaining('أكد الخادم'), findsNothing);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);

    gate.complete();
    await tester.pumpAndSettle();
    expect(find.textContaining('أكد الخادم تحصيل الحوالة'), findsOneWidget);
    expect(find.textContaining('501'), findsOneWidget);
    expect(_collect, findsNothing);
    expect(backend.requests, hasLength(1));
  });

  testWidgets('an unknown payout blocks the button and retries safely', (
    tester,
  ) async {
    await signIn('4', _cashier);
    await show(tester, 'approved');
    expect(enabled(tester, _payout), isFalse, reason: 'identity not checked');
    await tester.tap(find.byKey(const ValueKey('identity-checked')));
    await tester.pump();

    backend.loseResponses = 1;
    await confirm(tester, _payout);
    await tester.pumpAndSettle();
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    expect(find.textContaining('أكد الخادم'), findsNothing);
    expect(enabled(tester, _payout), isFalse);

    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(find.textContaining('أكد الخادم صرف الحوالة'), findsOneWidget);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);
    expect(backend.keys.toSet(), hasLength(1));
    expect(backend.executed, 1);
  });

  testWidgets('a refused payout shows the reason and can be tried again', (
    tester,
  ) async {
    await signIn('4', _cashier);
    await show(tester, 'approved');
    await tester.tap(find.byKey(const ValueKey('identity-checked')));
    await tester.pump();
    backend.reply = http.Response(
      '{"detail": "Insufficient payout cashbox balance"}',
      400,
    );
    await confirm(tester, _payout);
    await tester.pumpAndSettle();
    expect(find.text('رصيد الصندوق لا يكفي لصرف الحوالة.'), findsOneWidget);
    expect(enabled(tester, _payout), isTrue);
  });

  testWidgets('a payout waits for the paying branch to register a rate', (
    tester,
  ) async {
    await signIn('4', _cashier);
    await show(tester, 'approved');
    await tester.tap(find.byKey(const ValueKey('identity-checked')));
    await tester.pump();
    backend.reply = http.Response(
      '{"detail": "The paying branch has no official valuation rate for currency ILS"}',
      400,
    );
    await confirm(tester, _payout);
    await tester.pumpAndSettle();
    expect(
      find.textContaining(
        'يحتاج فرع الصرف إلى تسجيل سعر تقييم رسمي سارٍ لعملة ILS',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('أكد الخادم صرف الحوالة'), findsNothing);
    expect(enabled(tester, _payout), isTrue, reason: 'it can be paid later');

    // Once the branch has a rate, the same screen pays it.
    backend.reply = null;
    await confirm(tester, _payout);
    await tester.pumpAndSettle();
    expect(find.textContaining('أكد الخادم صرف الحوالة'), findsOneWidget);
    expect(
      backend.keys.toSet(),
      hasLength(2),
      reason: 'a refusal ends its key',
    );
  });

  testWidgets('a refused key is explained and closed only by a decision', (
    tester,
  ) async {
    await signIn('1', _issuer);
    await show(tester, 'pending');
    backend.reply = http.Response(
      '{"detail": "x"}',
      409,
      headers: {'idempotency-status': 'conflict'},
    );
    await confirm(tester, _collect);
    await tester.pumpAndSettle();
    expect(find.textContaining('رفض الخادم مفتاح العملية'), findsOneWidget);
    expect(find.text('إعادة المحاولة'), findsNothing);
    expect(enabled(tester, _collect), isFalse);

    await tester.tap(find.text('إغلاق بعد المراجعة'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('راجعتها، أغلق العملية'));
    await tester.pumpAndSettle();
    expect(enabled(tester, _collect), isTrue);
  });

  testWidgets('actions follow the permission, branch and status', (
    tester,
  ) async {
    for (final (branch, grants, status, collect, payout) in [
      ('1', _issuer, 'pending', true, false),
      ('4', _issuer, 'pending', false, false),
      ('1', _cashier, 'pending', false, false),
      ('4', _cashier, 'approved', false, true),
      ('4', _issuer, 'approved', false, false),
      ('4', _cashier, 'completed', false, false),
    ]) {
      await signIn(branch, grants);
      await tester.pumpWidget(const SizedBox());
      await show(tester, status);
      final reason = '$branch $grants $status';
      expect(_collect, collect ? findsOneWidget : findsNothing, reason: reason);
      expect(_payout, payout ? findsOneWidget : findsNothing, reason: reason);
    }
  });

  testWidgets('a transfer of the records keeps its QR code', (tester) async {
    await signIn('1', _issuer);
    final qr = find.byKey(const ValueKey('transfer-qr'));
    for (final (status, token, shown) in [
      ('pending', 't', true),
      ('approved', 't', true),
      ('completed', 't', true),
      ('rejected', 't', false),
      ('cancelled', 't', false),
      // The server cannot read it any more.
      ('approved', null, false),
    ]) {
      await tester.pumpWidget(const SizedBox());
      await show(tester, status, qrToken: token);
      expect(qr, shown ? findsOneWidget : findsNothing, reason: '$status $token');
    }
  });

  final cancel = find.byKey(const ValueKey('cancel-transfer'));

  Future<void> giveReason(WidgetTester tester, String reason) async {
    await tester.tap(cancel);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('payout-reason')), reason);
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
  }

  testWidgets('a collected transfer is cancelled with a reason', (
    tester,
  ) async {
    await signIn('1', _issuer);
    await show(tester, 'approved', qrToken: 't', canCancel: true);
    backend.reply = jsonReply({
      ...transferJson(status: 'cancelled'),
      'qr_token': 't',
      'cancel_reason': 'طلب الزبون',
    });
    await giveReason(tester, 'لا');
    expect(backend.requests, isEmpty, reason: 'the reason is too short');
    expect(find.textContaining('102.50 USD (المبلغ مع العمولة)'), findsOneWidget);
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      'طلب الزبون',
    );
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
    final sent = backend.requests.single;
    expect(sent.url.path, '/transfers/1/cancellation');
    expect(sent.body, '{"reason":"طلب الزبون"}');
    expect(find.text('ملغاة'), findsOneWidget);
    expect(find.text('سبب الإلغاء: طلب الزبون'), findsOneWidget);
    expect(cancel, findsNothing);
    expect(find.byKey(const ValueKey('transfer-qr')), findsNothing);
  });

  testWidgets('only what the server allows can be cancelled', (tester) async {
    await signIn('1', _issuer);
    await show(tester, 'approved');
    expect(cancel, findsNothing);
  });

  testWidgets('a refused cancellation says why and shows the new state', (
    tester,
  ) async {
    await signIn('1', _issuer);
    await show(tester, 'approved', canCancel: true);
    backend.onRequest = (request) async {
      backend.reply = request.method == 'POST'
          ? jsonReply({'detail': 'صُرفت الحوالة للمستفيد، فلا يمكن إلغاؤها.'}, 409)
          : jsonReply(transferJson(status: 'completed'));
      return null;
    };
    await giveReason(tester, 'طلب الزبون');
    expect(find.textContaining('فلا يمكن إلغاؤها'), findsOneWidget);
    expect(find.text('مصروفة للمستفيد'), findsOneWidget);
    expect(cancel, findsNothing);
  });

  testWidgets('a cancellation whose answer was lost is found again', (
    tester,
  ) async {
    await signIn('1', _issuer);
    await show(tester, 'pending', canCancel: true);
    backend.onRequest = (request) async {
      if (request.method == 'POST') throw http.ClientException('lost');
      backend.reply = jsonReply(transferJson(status: 'cancelled'));
      return null;
    };
    await giveReason(tester, 'طلب الزبون');
    expect(find.text('ملغاة'), findsOneWidget);
    expect(find.textContaining('انقطع'), findsNothing);
    expect(_collect, findsNothing);
  });
}
