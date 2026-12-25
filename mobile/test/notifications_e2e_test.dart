// Notifications of real events on the real dashboard, over HTTP, against a
// running backend that uses an isolated test database:
//
//   flutter test test/notifications_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by payout_authorization_e2e_data.py seed>
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/approvals_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_config.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/notification_service.dart';
import 'package:mobile/services/payout_authorization_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');

class _Client extends http.BaseClient {
  final _inner = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    return _inner.send(request);
  }
}

void main() {
  testWidgets(
    'events reach the right user while the dashboard stays open',
    (tester) async {
      HttpOverrides.global = null;
      tester.view
        ..physicalSize = const Size(1000, 3200)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final client = _Client();

      Future<ApiClient> signIn(String name) async =>
          (await tester.runAsync(() async {
            AuthService.resetForTesting();
            FinExSession.clear();
            final auth = AuthService(storage: MemoryStorage());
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
            return ApiClient(authService: auth, client: client);
          }))!;

      /// A request of somebody else on a device of their own: the session of
      /// the app is static.
      Future<dynamic> elsewhere(
        String? name,
        String path, [
        Map<String, dynamic>? body,
      ]) => tester.runAsync(() async {
        Future<dynamic> send(String path, Object? body, String? token) async {
          final uri = Uri.parse('${ApiConfig.baseUrl}$path');
          final headers = {
            'Content-Type': 'application/json',
            'Authorization': ?(token == null ? null : 'Bearer $token'),
          };
          final response = body == null
              ? await client.get(uri, headers: headers)
              : await client.post(
                  uri,
                  headers: headers,
                  body: jsonEncode(body),
                );
          expect(response.statusCode, inInclusiveRange(200, 299));
          return jsonDecode(utf8.decode(response.bodyBytes));
        }

        if (name == null) return send(path, body, null);
        final session = await send('/auth/login', {
          'username': '$name-$_tag',
          'password': _password,
        }, null);
        return send(path, body, session['access_token'] as String);
      });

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

      /// A new dashboard of the signed-in user.
      Future<void> show(ApiClient api) async {
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(
          MaterialApp(
            home: ManagerDashboard(
              notificationService: NotificationService(apiClient: api),
              payoutAuthorizationService: PayoutAuthorizationService(
                apiClient: api,
              ),
            ),
          ),
        );
        await tester.pump(const Duration(milliseconds: 400));
      }

      Finder badge(String number) => find.descendant(
        of: find.byKey(const ValueKey('unread-notifications')),
        matching: find.text(number),
      );

      final issuer = await signIn('issuer');
      final reference = (await tester.runAsync(() async {
        final transfers = TransferService(
          apiClient: issuer,
          store: PendingOperationStore(storage: MemoryStorage()),
        );
        final usd = (await transfers.currencies()).singleWhere(
          (currency) => currency.code == 'USD',
        );
        final issued = await transfers.create(
          CreateTransferRequest(
            customerId: const int.fromEnvironment('E2E_CUSTOMER'),
            beneficiaryId: const int.fromEnvironment('E2E_BENEFICIARY'),
            currencyId: usd.id,
            receivingBranchId: const int.fromEnvironment('E2E_RECV'),
            amount: '100',
            fee: '2',
            summary: 'e2e',
          ),
        );
        await transfers.collect(
          issued.transfer,
          issued.transfer.cashboxIds.single,
        );
        return issued.transfer.reference;
      }))!;

      // Two events of others, while the manager's dashboard is open.
      final boss = await signIn('boss');
      await show(boss);
      expect(badge('1'), findsNothing);
      await elsewhere(null, '/auth/password-reset-requests', {
        'username': 'cashier-$_tag',
      });
      final request =
          (await elsewhere('clerk', '/api/payout-authorizations', {
                'transfer_reference': reference,
                'reason': 'المستفيد في مدينتنا',
              }))['authorization_id']
              as int;
      // Half a minute in small steps: a jump would time out running requests.
      for (var i = 0; i < 80 && badge('2').evaluate().isEmpty; i++) {
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 25)),
        );
        await tester.pump(const Duration(milliseconds: 500));
      }
      await waitFor(badge('2'));

      await tester.tap(find.byTooltip('الإشعارات'));
      await tester.pump(const Duration(milliseconds: 400));
      await waitFor(find.text('طلب إعادة تعيين كلمة مرور'));
      // Fixed texts: neither the employee nor the transfer is named.
      expect(find.textContaining('cashier-$_tag'), findsNothing);
      expect(find.textContaining('مدينتنا'), findsNothing);
      expect(find.textContaining(reference), findsNothing);
      expect(find.textContaining('secret-'), findsNothing);
      await tester.tap(find.text('طلب موافقة على صرف حوالة'));
      await tester.pump(const Duration(milliseconds: 400));
      await waitFor(find.byType(ApprovalsScreen));
      await waitFor(find.byKey(ValueKey('payout-request-$request')));
      Navigator.of(tester.element(find.byType(ApprovalsScreen))).pop();
      await tester.pump(const Duration(milliseconds: 400));
      await waitFor(badge('1'));

      await elsewhere('boss', '/api/payout-authorizations/$request/reject', {
        'reason': 'الوثيقة غير واضحة',
      });
      await show(await signIn('clerk'));
      await waitFor(badge('1'));
      await tester.tap(find.byTooltip('الإشعارات'));
      await tester.pump(const Duration(milliseconds: 400));
      await waitFor(find.text('رُفض طلب صرف الحوالة'));
      expect(find.textContaining('الوثيقة غير واضحة'), findsNothing);

      // Nothing for the other branch, the colleague or the sender.
      for (final other in ['stranger', 'thirdboss', 'cashier', 'issuer']) {
        final page = await elsewhere(other, '/api/notifications');
        expect(page['items'], isEmpty, reason: other);
        expect(page['unread_count'], 0, reason: other);
      }

      await tester.pumpWidget(const SizedBox());
      client.close();
      await tester.pump(const Duration(minutes: 1));
    },
    skip: _tag.isEmpty,
    timeout: const Timeout(Duration(minutes: 3)),
  );
}
