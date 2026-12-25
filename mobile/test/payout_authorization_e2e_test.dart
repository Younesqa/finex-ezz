// Payouts at another branch through the real screens, over HTTP, against a
// running backend that uses an isolated test database:
//
//   flutter test test/payout_authorization_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     --dart-define=E2E_PYTHON=<python of the backend> \
//     <options printed by payout_authorization_e2e_data.py seed>
//
// FINEX_TEST_DB_URL must be set for the script that ends an approval.
// Afterwards run `payout_authorization_e2e_data.py verify TAG`.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/approvals_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_config.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/payout_authorization_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_details_screen.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');
const _python = String.fromEnvironment('E2E_PYTHON');

/// Can lose the answer of one payout, as a lost connection does.
class _Client extends http.BaseClient {
  final _inner = http.Client();
  bool loseNextPayout = false;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    final response = await _inner.send(request);
    if (!loseNextPayout || !request.url.path.endsWith('/payout')) {
      return response;
    }
    loseNextPayout = false;
    await response.stream.drain<void>();
    throw http.ClientException('connection lost after the server answered');
  }
}

void main() {
  testWidgets(
    'request, decision, expiry and single use',
    (tester) async {
      HttpOverrides.global = null;
      tester.view
        ..physicalSize = const Size(1000, 3200)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final client = _Client();
      late ApiClient api;
      late PayoutAuthorizationService authorizations;
      late TransferService transfers;

      Future<void> signIn(String name) => tester.runAsync(() async {
        AuthService.resetForTesting();
        PendingOperationStore.resetForTesting();
        FinExSession.clear();
        final storage = MemoryStorage();
        final auth = AuthService(storage: storage);
        final user = AuthService.validateUserProfile(
          await auth.login(username: '$name-$_tag', password: _password),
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
        authorizations = PayoutAuthorizationService(apiClient: api);
        transfers = TransferService(
          apiClient: api,
          store: PendingOperationStore(storage: storage),
        );
      });

      /// Pumps until the answer: the services share static futures with the
      /// screens, which never complete inside runAsync.
      Future<T> call<T>(Future<T> Function() request) async {
        T? result;
        Object? failure;
        var done = false;
        request().then<void>(
          (value) {
            result = value;
            done = true;
          },
          onError: (Object error) {
            failure = error;
            done = true;
          },
        );
        for (var i = 0; i < 400 && !done; i++) {
          await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 25)),
          );
          await tester.pump(const Duration(milliseconds: 25));
        }
        if (!done) fail('No answer');
        if (failure != null) throw failure!;
        return result as T;
      }

      /// The message of the refusal, which must come.
      Future<String> refusal(Future<Object?> Function() request) async {
        try {
          await call<Object?>(request);
        } on PayoutAuthorizationException catch (error) {
          return error.message;
        } on TransferException catch (error) {
          return error.message;
        }
        fail('The backend did not refuse');
      }

      Future<void> waitFor(Finder finder) async {
        for (var i = 0; i < 300; i++) {
          if (finder.evaluate().isNotEmpty) {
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
        fail('Not found: $finder\nOn screen: $texts');
      }

      Future<void> tap(Finder finder) async {
        await waitFor(finder);
        await tester.ensureVisible(finder.last);
        await tester.tap(finder.last);
        await tester.pump(const Duration(milliseconds: 400));
        await tester.pump(const Duration(milliseconds: 400));
      }

      Future<void> show(Widget screen) async {
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(MaterialApp(home: screen));
      }

      Future<void> showTransfer(String reference) async {
        final transfer = await call(() => transfers.findByReference(reference));
        await show(
          TransferDetailsScreen(
            transfer: transfer,
            service: transfers,
            authorizationService: authorizations,
          ),
        );
      }

      Future<void> showApprovals() => show(
        ApprovalsScreen(service: authorizations, transferService: transfers),
      );

      Future<void> giveReason(String reason) async {
        await tester.enterText(
          find.byKey(const ValueKey('payout-reason')),
          reason,
        );
        await tap(find.byKey(const ValueKey('payout-reason-confirm')));
      }

      final request = find.byKey(const ValueKey('request-authorization'));
      final payout = find.byKey(const ValueKey('payout-button'));

      Future<void> ask(String reference) async {
        await showTransfer(reference);
        await tap(request);
        await giveReason('المستفيد موجود في مدينتنا');
        await waitFor(find.textContaining('بانتظار الموافقة'));
        expect(payout, findsNothing);
      }

      Future<void> decide(String button, String reason) async {
        await signIn('boss');
        await showApprovals();
        await tap(find.text(button));
        await giveReason(reason);
        await waitFor(find.textContaining('الطلب #'));
      }

      Future<void> pay() async {
        await tap(find.byKey(const ValueKey('identity-checked')));
        await tap(payout);
        await tap(find.text('تأكيد'));
      }

      // Three collected transfers for the receiving branch.
      await signIn('issuer');
      final issued = <TransferView>[];
      final usd = (await call(transfers.currencies))
          .singleWhere((currency) => currency.code == 'USD');
      for (var i = 0; i < 3; i++) {
        final created = await call(
          () => transfers.create(
            CreateTransferRequest(
              customerId: const int.fromEnvironment('E2E_CUSTOMER'),
              beneficiaryId: const int.fromEnvironment('E2E_BENEFICIARY'),
              currencyId: usd.id,
              receivingBranchId: const int.fromEnvironment('E2E_RECV'),
              amount: '100',
              fee: '2',
              summary: 'e2e',
            ),
          ),
        );
        final view = created.transfer;
        await call(() => transfers.collect(view, view.cashboxIds.single));
        issued.add(view);
      }
      final [first, second, third] = [for (final t in issued) t.reference];

      // No payout without approval, whatever the screens allow.
      await signIn('clerk');
      var mine = await call(() => transfers.findByReference(first));
      expect(mine.senderName, isNull);
      expect(mine.beneficiaryName, isNull);
      await refusal(() => transfers.payout(mine, mine.cashboxIds.single));

      // Asked, but no name appears on the screen.
      await ask(first);
      expect(find.textContaining('secret-'), findsNothing);
      final asked = (await call(authorizations.list)).single;
      await refusal(() => transfers.payout(mine, mine.cashboxIds.single));
      expect(
        await refusal(() => authorizations.request(first, 'مرة أخرى')),
        contains('يوجد طلب معلّق'),
      );
      // Neither the clerk nor the manager of the asking branch decides, and
      // the backend knows no cancellation.
      await refusal(() => authorizations.approve(asked.id));
      final cancel = await call(
        () => api.post(
          Uri.parse(
            '${ApiConfig.payoutAuthorizationsEndpoint}/${asked.id}/cancel',
          ),
        ),
      );
      expect(cancel.statusCode, 404);
      await signIn('thirdboss');
      expect((await call(authorizations.list)).single.id, asked.id);
      await refusal(() => authorizations.approve(asked.id));

      // Who has nothing to do with it sees nothing.
      await signIn('nobody');
      await refusal(authorizations.list);
      await refusal(() => authorizations.request(second, 'سبب كاف'));
      await signIn('stranger');
      expect(await call(authorizations.list), isEmpty);
      expect(
        await refusal(() => authorizations.approve(asked.id)),
        contains('غير موجود'),
      );
      await signIn('cashier');
      expect(await call(authorizations.list), isEmpty);
      await refusal(() => authorizations.approve(asked.id));

      // The manager's dashboard counts it; the manager rejects it.
      await signIn('boss');
      await show(ManagerDashboard(payoutAuthorizationService: authorizations));
      await waitFor(
        find.descendant(of: find.byType(Badge), matching: find.text('1')),
      );
      await decide('رفض', 'الوثيقة غير واضحة');
      await signIn('clerk');
      await showTransfer(first);
      await waitFor(find.textContaining('مرفوض'));
      expect(find.textContaining('الوثيقة غير واضحة'), findsOneWidget);
      expect(payout, findsNothing);

      // Asked again, approved, and paid although the first answer is lost.
      await ask(first);
      await decide('موافقة', '');
      await signIn('clerk');
      await showApprovals();
      await waitFor(find.textContaining('موافقة سارية'));
      await tap(find.text('متابعة صرف الحوالة'));
      await waitFor(payout);
      client.loseNextPayout = true;
      await pay();
      await waitFor(find.text('عملية غير مؤكدة النتيجة'));
      await tap(find.text('إعادة المحاولة'));
      await waitFor(find.textContaining('أكد الخادم صرف الحوالة'));
      expect(find.text('مصروفة للمستفيد'), findsOneWidget);
      expect(payout, findsNothing);

      // The approval is used up.
      await refusal(() => transfers.payout(mine, mine.cashboxIds.single));
      mine = await call(() => transfers.findByReference(first));
      expect(
        (await call(() => authorizations.latestFor(mine)))!.status,
        'used',
      );
      expect(
        await refusal(() => authorizations.request(first, 'مرة أخرى')),
        contains('غير جاهزة للصرف'),
      );

      // An approval that ends while the payout screen is open.
      await ask(second);
      await decide('موافقة', 'تحققنا من الطلب');
      await signIn('clerk');
      await showTransfer(second);
      await waitFor(payout);
      final open = (await call(() => authorizations.list(status: 'approved')))
          .single;
      final ended = await call(
        () => Process.run(_python, [
          '../mobile/test/payout_authorization_e2e_data.py',
          'expire',
          '${open.id}',
        ], workingDirectory: '../backend'),
      );
      expect(ended.exitCode, 0, reason: '${ended.stderr}');
      await pay();
      await waitFor(request);
      expect(find.textContaining('انتهت صلاحية الموافقة على الصرف'), findsOne);
      expect(find.textContaining(': انتهت صلاحية الموافقة'), findsOne);
      expect(payout, findsNothing);
      await signIn('boss');
      await refusal(() => authorizations.approve(open.id));

      // A new approval works; the third transfer stays with its request.
      await signIn('clerk');
      await ask(second);
      await decide('موافقة', '');
      await signIn('clerk');
      await showTransfer(second);
      await waitFor(payout);
      await pay();
      await waitFor(find.textContaining('أكد الخادم صرف الحوالة'));
      await ask(third);

      await tester.pumpWidget(const SizedBox());
      client.close();
      await tester.pump(const Duration(minutes: 1));
    },
    skip: _tag.isEmpty,
    timeout: const Timeout(Duration(minutes: 3)),
  );
}
