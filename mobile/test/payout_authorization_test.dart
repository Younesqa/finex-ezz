import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/approvals_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/payout_authorization_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_details_screen.dart';

import 'transfer_test_support.dart';

const _cashier = {'payout_transfers': true};
final _payout = find.byKey(const ValueKey('payout-button'));
final _request = find.byKey(const ValueKey('request-authorization'));

Map<String, dynamic> _json(
  int id, {
  int transaction = 1,
  int receiving = 4,
  int payout = 2,
  String status = 'pending',
  String requestedAt = '2026-12-22T10:00:00Z',
}) {
  final decided = status != 'pending';
  return {
    'authorization_id': id,
    'transaction_id': transaction,
    'transfer_reference': 'FX-$transaction',
    'receiving_branch_id': receiving,
    'receiving_branch_name': 'الفرع $receiving',
    'payout_branch_id': payout,
    'payout_branch_name': 'الفرع $payout',
    'status': status,
    'reason': 'سبب الطلب $id',
    'requested_by_user_id': 7,
    'requested_by_name': 'علي',
    'requested_at': requestedAt,
    'decided_by_user_id': decided ? 8 : null,
    'decided_by_name': decided ? 'مدير الاستلام' : null,
    'decided_at': decided ? '2026-12-22T11:00:00Z' : null,
    'decision_reason': status == 'rejected' ? 'الوثيقة ناقصة' : null,
    'expires_at': status == 'approved' || status == 'expired'
        ? '2026-12-23T11:00:00Z'
        : null,
    'used_at': null,
    'payout_entry_id': null,
  };
}

/// Answers the two APIs, newest request first, in pages.
class _Backend {
  List<Map<String, dynamic>> requests = [];
  final List<http.Request> calls = [];
  http.Response? refuseNextPost;

  /// Stores the next request but loses the answer.
  bool loseNextAnswer = false;

  List<http.Request> posts(String end) => [
    for (final call in calls)
      if (call.method == 'POST' && call.url.path.endsWith(end)) call,
  ];

  late final client = MockClient((call) async {
    calls.add(call);
    final path = call.url.pathSegments;
    if (path.first == 'transfers') {
      if (path.last != 'payout') {
        return jsonReply(transferJson(status: 'approved'));
      }
      final refusal = refuseNextPost;
      refuseNextPost = null;
      return refusal ??
          jsonReply({
            'transaction_id': 1,
            'journal_entry_id': 501,
            'transfer': transferJson(status: 'completed'),
          });
    }
    if (call.method == 'GET') {
      final query = call.url.queryParameters;
      final status = query['status'];
      return jsonReply(
        requests
            .where((item) => status == null || item['status'] == status)
            .skip(int.parse(query['skip']!))
            .take(int.parse(query['limit']!))
            .toList(),
      );
    }
    final refusal = refuseNextPost;
    refuseNextPost = null;
    if (refusal != null) return refusal;
    if (path.last == 'payout-authorizations') {
      final created = _json(50);
      requests.insert(0, created);
      if (loseNextAnswer) {
        loseNextAnswer = false;
        throw http.ClientException('connection lost');
      }
      return jsonReply(created, 201);
    }
    final id = int.parse(path[path.length - 2]);
    final index = requests.indexWhere((r) => r['authorization_id'] == id);
    final old = requests[index];
    return jsonReply(
      requests[index] = _json(
        id,
        transaction: old['transaction_id'] as int,
        receiving: old['receiving_branch_id'] as int,
        payout: old['payout_branch_id'] as int,
        status: path.last == 'approve' ? 'approved' : 'rejected',
      ),
    );
  });
}

void main() {
  late _Backend backend;
  late PayoutAuthorizationService service;
  late TransferService transfers;

  // Inside each test, as in transfer_screens_test.dart.
  Future<void> signIn(
    String branch, {
    bool manager = false,
    Map<String, bool> grants = const {},
  }) async {
    AuthService.resetForTesting();
    PendingOperationStore.resetForTesting();
    backend = _Backend();
    final storage = MemoryStorage();
    final auth = AuthService(storage: storage);
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    final api = ApiClient(authService: auth, client: backend.client);
    service = PayoutAuthorizationService(apiClient: api);
    transfers = TransferService(
      apiClient: api,
      store: PendingOperationStore(storage: storage),
      currentUser: () => 'ali',
    );
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: branch,
      branchLabel: branch,
      manager: manager,
      grants: grants,
    );
  }

  tearDown(FinExSession.clear);

  Future<void> show(WidgetTester tester, Widget screen) async {
    tester.view
      ..physicalSize = const Size(1000, 3000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(MaterialApp(home: screen));
    await tester.pumpAndSettle();
  }

  Future<void> showDetails(WidgetTester tester) => show(
    tester,
    TransferDetailsScreen(
      transfer: transferView(status: 'approved'),
      service: transfers,
      authorizationService: service,
    ),
  );

  Future<void> showApprovals(WidgetTester tester) => show(
    tester,
    ApprovalsScreen(service: service, transferService: transfers),
  );

  Future<void> giveReason(WidgetTester tester, String reason) async {
    await tester.enterText(find.byKey(const ValueKey('payout-reason')), reason);
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
  }

  Future<void> pay(WidgetTester tester) async {
    await tester.tap(find.byKey(const ValueKey('identity-checked')));
    await tester.pump();
    await tester.tap(_payout);
    // The progress behind the question never settles.
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
  }

  group('transfer details', () {
    testWidgets('another branch asks first and pays after the approval', (
      tester,
    ) async {
      await signIn('2', grants: _cashier);
      await showDetails(tester);
      expect(_payout, findsNothing);

      await tester.tap(_request);
      await tester.pumpAndSettle();
      await giveReason(tester, '  abc ');
      expect(find.text('اكتب سبباً من 5 إلى 500 حرف'), findsOneWidget);
      expect(backend.posts('payout-authorizations'), isEmpty);
      await giveReason(tester, ' المستفيد في مدينتنا ');
      expect(jsonDecode(backend.posts('payout-authorizations').single.body), {
        'transfer_reference': 'FX-1',
        'reason': 'المستفيد في مدينتنا',
      });
      expect(find.textContaining('بانتظار الموافقة'), findsOneWidget);
      expect(_payout, findsNothing);
      expect(_request, findsNothing);

      backend.requests[0] = _json(50, status: 'approved');
      await tester.tap(find.text('تحديث الحالة'));
      await tester.pumpAndSettle();
      expect(find.textContaining('موافقة سارية'), findsOneWidget);
      await pay(tester);
      expect(find.textContaining('أكد الخادم صرف الحوالة'), findsOneWidget);
      expect(_payout, findsNothing);
      expect(find.byKey(const ValueKey('payout-authorization')), findsNothing);
    });

    testWidgets('only a valid approval of the own branch opens the payout', (
      tester,
    ) async {
      for (final status in PayoutAuthorization.statusLabels.keys) {
        await signIn('2', grants: _cashier);
        backend.requests = [_json(9, status: status)];
        await showDetails(tester);
        final approved = status == 'approved';
        expect(
          _payout,
          approved ? findsOneWidget : findsNothing,
          reason: status,
        );
        expect(
          _request,
          approved || status == 'pending' ? findsNothing : findsOneWidget,
          reason: status,
        );
      }
      for (final other in [
        _json(9, transaction: 5, status: 'approved'),
        _json(9, payout: 3, status: 'approved'),
      ]) {
        await signIn('2', grants: _cashier);
        backend.requests = [other];
        await showDetails(tester);
        expect(_payout, findsNothing);
      }
    });

    testWidgets('the newest request counts, not an older approval', (
      tester,
    ) async {
      await signIn('2', grants: _cashier);
      backend.requests = [
        _json(9, status: 'rejected'),
        _json(8, status: 'expired'),
      ];
      await showDetails(tester);
      expect(find.textContaining('الطلب #9: مرفوض'), findsOneWidget);
      expect(find.textContaining('الوثيقة ناقصة'), findsOneWidget);
    });

    testWidgets('an approval that ended is refused and shown as ended', (
      tester,
    ) async {
      await signIn('2', grants: _cashier);
      backend.requests = [_json(9, status: 'approved')];
      await showDetails(tester);
      backend
        ..requests = [_json(9, status: 'expired')]
        ..refuseNextPost = jsonReply({'detail': 'انتهت صلاحية الموافقة.'}, 409);
      await pay(tester);
      expect(find.text('انتهت صلاحية الموافقة.'), findsOneWidget);
      expect(_payout, findsNothing);
      expect(_request, findsOneWidget);
    });

    testWidgets('a request whose answer was lost is found again', (
      tester,
    ) async {
      await signIn('2', grants: _cashier);
      await showDetails(tester);
      backend.loseNextAnswer = true;
      await tester.tap(_request);
      await tester.pumpAndSettle();
      await giveReason(tester, 'سبب كاف');
      expect(find.text('تعذر الاتصال بالخادم.'), findsOneWidget);
      expect(find.textContaining('الطلب #50'), findsOneWidget);
      expect(_request, findsNothing);
    });

    testWidgets('nobody pays while the approval is unknown', (tester) async {
      await signIn('2', grants: _cashier);
      final broken = PayoutAuthorizationService(
        apiClient: ApiClient(
          authService: AuthService(storage: MemoryStorage()),
          client: backend.client,
        ),
      );
      AuthService.resetForTesting();
      await show(
        tester,
        TransferDetailsScreen(
          transfer: transferView(status: 'approved'),
          service: transfers,
          authorizationService: broken,
        ),
      );
      expect(find.textContaining('انتهت الجلسة'), findsOneWidget);
      expect(_payout, findsNothing);
      expect(_request, findsNothing);
    });

    testWidgets('the receiving branch and staff without the permission', (
      tester,
    ) async {
      await signIn('4', grants: _cashier);
      await showDetails(tester);
      expect(_payout, findsOneWidget);
      expect(_request, findsNothing);
      await signIn('2', grants: {'issue_transfers': true});
      await showDetails(tester);
      expect(_payout, findsNothing);
      expect(_request, findsNothing);
      expect(
        backend.calls.where((c) => c.url.path.contains('authorizations')),
        isEmpty,
      );
    });
  });

  group('approvals', () {
    testWidgets('the manager of the receiving branch approves', (tester) async {
      await signIn('4', manager: true);
      backend.requests = [_json(9), _json(8, receiving: 5, payout: 4)];
      await showApprovals(tester);
      expect(find.byKey(const ValueKey('payout-request-9')), findsOneWidget);
      expect(find.byKey(const ValueKey('payout-request-8')), findsNothing);

      await tester.tap(find.text('موافقة'));
      await tester.pumpAndSettle();
      await giveReason(tester, '');
      expect(jsonDecode(backend.posts('/9/approve').single.body), isEmpty);
      expect(find.text('الطلب #9: موافقة سارية'), findsOneWidget);
      expect(find.byKey(const ValueKey('payout-request-9')), findsNothing);
    });

    testWidgets('a rejection needs a reason', (tester) async {
      await signIn('4', manager: true);
      backend.requests = [_json(9)];
      await showApprovals(tester);
      await tester.tap(find.text('رفض'));
      await tester.pumpAndSettle();
      await giveReason(tester, '');
      expect(backend.posts('/reject'), isEmpty);
      await giveReason(tester, 'الوثيقة ناقصة');
      expect(jsonDecode(backend.posts('/9/reject').single.body), {
        'reason': 'الوثيقة ناقصة',
      });
      expect(find.text('الطلب #9: مرفوض'), findsOneWidget);
    });

    testWidgets('the refusal of the backend is shown', (tester) async {
      await signIn('4', manager: true);
      backend
        ..requests = [_json(9)]
        ..refuseNextPost = jsonReply({
          'detail': 'تمت معالجة هذا الطلب مسبقاً.',
        }, 409);
      await showApprovals(tester);
      await tester.tap(find.text('موافقة'));
      await tester.pumpAndSettle();
      await giveReason(tester, '');
      expect(find.text('تمت معالجة هذا الطلب مسبقاً.'), findsOneWidget);
    });

    testWidgets('nobody decides the requests of the own branch', (
      tester,
    ) async {
      for (final manager in [true, false]) {
        await signIn('2', manager: manager, grants: _cashier);
        backend.requests = [_json(9)];
        await showApprovals(tester);
        if (manager) {
          expect(find.text('لا توجد طلبات.'), findsOneWidget);
          await tester.tap(find.text('طلبات فرعي'));
          await tester.pumpAndSettle();
        }
        expect(find.byKey(const ValueKey('payout-request-9')), findsOneWidget);
        expect(find.text('موافقة'), findsNothing);
        expect(find.text('رفض'), findsNothing);
        expect(find.textContaining('إلغاء'), findsNothing);
      }
    });

    testWidgets('an approved request leads to the payout', (tester) async {
      await signIn('2', grants: _cashier);
      backend.requests = [_json(9, status: 'approved')];
      await showApprovals(tester);
      await tester.tap(find.text('متابعة صرف الحوالة'));
      await tester.pumpAndSettle();
      expect(find.byType(TransferDetailsScreen), findsOneWidget);
      expect(_payout, findsOneWidget);
    });

    testWidgets('without the permission nothing is loaded', (tester) async {
      await signIn('2');
      await showApprovals(tester);
      expect(find.text('ليست لديك صلاحية صرف الحوالات.'), findsOneWidget);
      expect(backend.calls, isEmpty);
    });

    testWidgets('looks beyond a page that holds only the other direction', (
      tester,
    ) async {
      await signIn('4', manager: true);
      backend.requests = [
        for (var id = 300; id > 150; id--) _json(id, receiving: 5, payout: 4),
        _json(9),
      ];
      await showApprovals(tester);
      expect(find.byKey(const ValueKey('payout-request-9')), findsOneWidget);
      expect((await service.awaitingDecision()).single.id, 9);
    });
  });

  group('dashboard', () {
    testWidgets('the drawer counts what the manager has to decide', (
      tester,
    ) async {
      await signIn('4', manager: true);
      backend.requests = [
        _json(10, transaction: 2),
        _json(9),
        _json(8, receiving: 5, payout: 4),
        _json(7, status: 'approved'),
      ];
      Finder count(String number) => find.descendant(
        of: find.widgetWithText(ListTile, 'موافقات الصرف في فرع آخر'),
        matching: find.text(number),
      );
      await show(tester, ManagerDashboard(payoutAuthorizationService: service));
      await tester.tap(find.byTooltip('فتح القائمة'));
      await tester.pumpAndSettle();
      expect(count('2'), findsOneWidget);

      await tester.tap(find.text('موافقات الصرف في فرع آخر'));
      await tester.pumpAndSettle();
      expect(find.byType(ApprovalsScreen), findsOneWidget);
      await tester.tap(find.text('موافقة').first);
      await tester.pumpAndSettle();
      await giveReason(tester, '');
      Navigator.of(tester.element(find.byType(ApprovalsScreen))).pop();
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('فتح القائمة'));
      await tester.pumpAndSettle();
      expect(count('1'), findsOneWidget);
    });

    testWidgets('an employee has no count and asks for none', (tester) async {
      await signIn('4', grants: _cashier);
      backend.requests = [_json(9)];
      await show(tester, ManagerDashboard(payoutAuthorizationService: service));
      expect(backend.calls, isEmpty);
    });
  });

  test('the search for a request ends at the age of the transfer', () async {
    await signIn('2', grants: _cashier);
    backend.requests = [
      for (var id = 500; id > 0; id--)
        _json(id, transaction: 900 + id, requestedAt: '2026-12-01T10:00:00Z'),
    ];
    expect(await service.latestFor(transferView(status: 'approved')), isNull);
    expect(backend.calls, hasLength(1));
  });
}
