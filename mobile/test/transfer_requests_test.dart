import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/notification_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_details_screen.dart';
import 'package:mobile/transfer_requests_screen.dart';

import 'transfer_test_support.dart';

const _issuer = {'issue_transfers': true};
final _collect = find.byKey(const ValueKey('collect-button'));

Map<String, dynamic> _json(int id, {String approval = 'pending'}) => {
  ...transferJson(
    id: id,
    status: approval == 'rejected' ? 'rejected' : 'pending',
  ),
  'amount': '20000.00',
  'currency_code': 'ILS',
  'approval_status': approval,
  'amount_usd': '5400.0000',
  'requested_by_name': 'علي الموظف',
  'requested_at': '2027-01-01T10:00:00Z',
  'reviewed_by_name': approval == 'pending' ? null : 'مدير الفرع',
  'reviewed_at': approval == 'pending' ? null : '2027-01-01T11:00:00Z',
  'review_notes': approval == 'rejected' ? 'مصدر الأموال غير واضح' : null,
};

class _Backend {
  List<Map<String, dynamic>> requests = [];
  String notification = 'transfer_request';
  String action = 'transfer';
  final List<http.Request> calls = [];

  List<http.Request> get decisions => [
    for (final call in calls)
      if (call.url.path.endsWith('/decision')) call,
  ];

  late final client = MockClient((call) async {
    calls.add(call);
    final path = call.url.path;
    if (path.endsWith('/unread-count')) return jsonReply({'unread_count': 1});
    if (path.contains('/notifications')) {
      final item = {
        'notification_id': 1,
        'notification_type': notification,
        'title': 'عنوان',
        'message': 'هناك طلب حوالة بقيمة 20,000.00 ILS',
        'is_read': call.method == 'PATCH',
        'created_at': '2027-01-01T10:00:00Z',
        'read_at': null,
        'action_type': action,
        'action_id': 1,
      };
      return jsonReply(
        call.method == 'PATCH'
            ? item
            : {
                'items': [item],
                'has_more': false,
                'unread_count': 1,
              },
      );
    }
    if (path.endsWith('/approvals')) {
      final status = call.url.queryParameters['status'];
      return jsonReply([
        for (final item in requests)
          if (status == null || item['approval_status'] == status) item,
      ]);
    }
    if (path == '/transfers' || path.endsWith('/api/transfers')) {
      final id = call.url.queryParameters['transaction_id'];
      return jsonReply([
        for (final item in requests)
          if (id == null || '${item['transaction_id']}' == id) item,
      ]);
    }
    if (path.contains('/reference/')) return jsonReply(requests.first);
    final id = int.parse(call.url.pathSegments[1]);
    final index = requests.indexWhere((r) => r['transaction_id'] == id);
    if (requests[index]['approval_status'] != 'pending') {
      return jsonReply({'detail': 'تمت معالجة هذا الطلب مسبقاً.'}, 409);
    }
    final approve = (jsonDecode(call.body) as Map)['decision'] == 'approve';
    return jsonReply(
      requests[index] = _json(id, approval: approve ? 'approved' : 'rejected'),
    );
  });
}

void main() {
  late _Backend backend;
  late TransferService service;
  late NotificationService notifications;

  Future<void> signIn({
    bool manager = false,
    Map<String, bool> grants = _issuer,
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
    notifications = NotificationService(apiClient: api);
    service = TransferService(
      apiClient: api,
      store: PendingOperationStore(storage: storage),
      currentUser: () => 'ali',
    );
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الشمال',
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

  Future<void> decide(WidgetTester tester, String button, String reason) async {
    await tester.tap(find.text(button).first);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('payout-reason')), reason);
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
  }

  testWidgets('a manager sees the value and approves', (tester) async {
    await signIn(manager: true);
    backend.requests = [_json(1), _json(2, approval: 'approved')];
    await show(tester, TransferRequestsScreen(service: service));
    expect(find.text('طلب حوالة بقيمة 20000.00 ILS'), findsOneWidget);
    expect(find.text('ما يعادل: 5400.00 USD'), findsOneWidget);
    expect(find.textContaining('علي الموظف'), findsOneWidget);
    await tester.tap(find.text('موافقة'));
    await tester.pumpAndSettle();
    // The manager sees what enters the cashbox: the amount and the fee.
    expect(find.textContaining('إلى صندوق الموظف علي الموظف'), findsOneWidget);
    await tester.tap(find.text('رجوع').last);
    await tester.pumpAndSettle();
    await decide(tester, 'موافقة', '');
    expect(jsonDecode(backend.decisions.single.body), {'decision': 'approve'});
    expect(backend.decisions.single.url.path, '/transfers/1/decision');
    // Only what still waits is listed.
    expect(find.text('لا توجد طلبات.'), findsOneWidget);
  });

  testWidgets('a rejection needs a reason', (tester) async {
    await signIn(manager: true);
    backend.requests = [_json(1)];
    await show(tester, TransferRequestsScreen(service: service));
    await decide(tester, 'رفض', '');
    expect(backend.decisions, isEmpty);
    await tester.enterText(
      find.byKey(const ValueKey('payout-reason')),
      'مصدر الأموال غير واضح',
    );
    await tester.tap(find.byKey(const ValueKey('payout-reason-confirm')));
    await tester.pumpAndSettle();
    expect(jsonDecode(backend.decisions.single.body), {
      'decision': 'reject',
      'reason': 'مصدر الأموال غير واضح',
    });
  });

  testWidgets('a decision of another manager is reported', (tester) async {
    await signIn(manager: true);
    backend.requests = [_json(1)];
    await show(tester, TransferRequestsScreen(service: service));
    backend.requests = [_json(1, approval: 'rejected')];
    await decide(tester, 'موافقة', '');
    expect(find.text('تمت معالجة هذا الطلب مسبقاً.'), findsOneWidget);
  });

  testWidgets('an employee follows the own requests and decides nothing', (
    tester,
  ) async {
    await signIn();
    backend.requests = [_json(2), _json(1, approval: 'rejected')];
    await show(tester, TransferRequestsScreen(service: service));
    expect(find.text('موافقة'), findsNothing);
    expect(find.text('رفض'), findsNothing);
    expect(find.text('سبب القرار: مصدر الأموال غير واضح'), findsOneWidget);
  });

  testWidgets('the transfer is collected only after the approval', (
    tester,
  ) async {
    await signIn();
    backend.requests = [_json(1)];
    await show(
      tester,
      TransferDetailsScreen(
        transfer: TransferView.fromJson(_json(1)),
        qrToken: 'qr',
        service: service,
      ),
    );
    final qr = find.byKey(const ValueKey('transfer-qr'));
    expect(find.text('بانتظار موافقة مدير الفرع'), findsOneWidget);
    expect(_collect, findsNothing);
    expect(qr, findsNothing);
    backend.requests = [_json(1, approval: 'approved')];
    await tester.tap(find.text('تحديث الحالة'));
    await tester.pumpAndSettle();
    expect(_collect, findsOneWidget);
    expect(qr, findsOneWidget);
  });

  testWidgets('a rejected transfer offers nothing', (tester) async {
    await signIn();
    await show(
      tester,
      TransferDetailsScreen(
        transfer: TransferView.fromJson(_json(1, approval: 'rejected')),
        service: service,
      ),
    );
    expect(find.text('رفضها مدير الفرع'), findsOneWidget);
    expect(_collect, findsNothing);
    expect(find.byKey(const ValueKey('awaits-approval')), findsNothing);
  });

  for (final (manager, type) in [
    (true, 'transfer_request'),
    (false, 'transfer_decision'),
  ]) {
    testWidgets('$type names the value and opens the requests', (tester) async {
      await signIn(manager: manager);
      backend
        ..notification = type
        ..requests = [_json(1, approval: manager ? 'pending' : 'approved')];
      await show(
        tester,
        ManagerDashboard(
          notificationService: notifications,
          transferService: service,
        ),
      );
      await tester.tap(find.byTooltip('الإشعارات'));
      await tester.pumpAndSettle();
      expect(find.textContaining('20,000.00 ILS'), findsOneWidget);
      await tester.tap(find.text('عنوان'));
      await tester.pumpAndSettle();
      expect(find.byType(TransferRequestsScreen), findsOneWidget);
      expect(
        find.byKey(const ValueKey('transfer-request-1')),
        findsOneWidget,
      );
    });
  }

  testWidgets('the drawer counts what waits for the manager', (tester) async {
    await signIn(manager: true);
    backend.requests = [_json(2), _json(1), _json(3, approval: 'approved')];
    await show(
      tester,
      ManagerDashboard(
        notificationService: notifications,
        transferService: service,
      ),
    );
    await tester.tap(find.byTooltip('فتح القائمة'));
    await tester.pumpAndSettle();
    expect(
      find.descendant(
        of: find.widgetWithText(ListTile, 'موافقات إصدار الحوالات'),
        matching: find.text('2'),
      ),
      findsOneWidget,
    );
  });

  for (final found in [true, false]) {
    testWidgets('an unusual transfer ${found ? 'opens' : 'of another branch '
              'does not open'} from its notification', (tester) async {
      await signIn(manager: true);
      backend
        ..notification = 'unusual_transfer'
        ..action = 'transfer_alert'
        ..requests = [_json(2), if (found) _json(1)];
      await show(
        tester,
        ManagerDashboard(
          notificationService: notifications,
          transferService: service,
        ),
      );
      await tester.tap(find.byTooltip('الإشعارات'));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.warning_amber_rounded), findsOneWidget);
      await tester.tap(find.text('عنوان'));
      await tester.pumpAndSettle();
      final details = find.byType(TransferDetailsScreen);
      expect(details, found ? findsOneWidget : findsNothing);
      if (found) {
        final screen = tester.widget<TransferDetailsScreen>(details);
        expect(screen.transfer.transactionId, 1);
      } else {
        expect(find.text('الحوالة غير متاحة في فرعك.'), findsOneWidget);
      }
      expect(backend.calls.where((c) => c.method == 'PATCH'), hasLength(1));
    });
  }
}
