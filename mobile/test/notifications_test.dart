import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/approvals_screen.dart';
import 'package:mobile/attendance_screen.dart';
import 'package:mobile/cashbox_balances_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/employee_transfers_screen.dart';
import 'package:mobile/my_attendance_screen.dart';
import 'package:mobile/notifications_controller.dart';
import 'package:mobile/password_reset_requests_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/notification_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart';

Map<String, dynamic> _json(
  int id, {
  String type = 'password_reset_request',
  String? action = 'password_reset_request',
  bool read = false,
}) => {
  'notification_id': id,
  'notification_type': type,
  'title': 'عنوان $id',
  'message': 'نص $id',
  'is_read': read,
  'created_at': '2026-12-24T10:00:00Z',
  'read_at': read ? '2026-12-24T11:00:00Z' : null,
  'action_type': action,
  'action_id': action == null ? null : 5,
};

class _Backend {
  /// Newest first.
  List<Map<String, dynamic>> rows = [];
  final List<String> calls = [];
  int status = 200;
  bool offline = false;

  /// Holds the next answer, computed before, until it completes.
  Completer<void>? gate;

  int get unread => rows.where((row) => row['is_read'] == false).length;

  void _read(int index, bool value) =>
      rows[index] = {...rows[index], 'is_read': value};

  late final client = MockClient((call) async {
    final path = call.url.path.replaceFirst('/api/notifications', '');
    calls.add('${call.method} $path');
    if (offline) throw http.ClientException('offline');
    if (status != 200) return jsonReply({'detail': 'x'}, status);
    final answer = _answer(call, path);
    final wait = gate;
    gate = null;
    await wait?.future;
    return answer;
  });

  http.Response _answer(http.Request call, String path) {
    if (path == '/unread-count') return jsonReply({'unread_count': unread});
    if (path == '/read-all') {
      final last = (jsonDecode(call.body) as Map)['up_to_id'] as int;
      for (var i = 0; i < rows.length; i++) {
        if (rows[i]['notification_id'] as int <= last) _read(i, true);
      }
      return jsonReply({'unread_count': unread});
    }
    if (call.method == 'PATCH') {
      final id = int.parse(path.substring(1));
      final index = rows.indexWhere((row) => row['notification_id'] == id);
      _read(index, (jsonDecode(call.body) as Map)['is_read'] as bool);
      return jsonReply(rows[index]);
    }
    final before = int.tryParse(call.url.queryParameters['before_id'] ?? '');
    final limit = int.parse(call.url.queryParameters['limit']!);
    final found = [
      for (final row in rows)
        if (before == null || row['notification_id'] as int < before) row,
    ];
    return jsonReply({
      'items': found.take(limit).toList(),
      'has_more': found.length > limit,
      'unread_count': unread,
    });
  }
}

void main() {
  late _Backend backend;
  late NotificationService service;

  // Inside each test, as in transfer_screens_test.dart.
  Future<void> signIn({bool manager = true}) async {
    AuthService.resetForTesting();
    backend = _Backend();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    service = NotificationService(
      apiClient: ApiClient(authService: auth, client: backend.client),
    );
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '4',
      branchLabel: '4',
      manager: manager,
      grants: {'payout_transfers': true},
    );
  }

  tearDown(FinExSession.clear);

  Future<void> show(WidgetTester tester) async {
    tester.view
      ..physicalSize = const Size(1000, 3000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(
      MaterialApp(home: ManagerDashboard(notificationService: service)),
    );
    await tester.pump(const Duration(milliseconds: 400));
  }

  Finder badge(String number) => find.descendant(
    of: find.byKey(const ValueKey('unread-notifications')),
    matching: find.text(number),
  );

  Future<void> openPanel(WidgetTester tester) async {
    await tester.tap(find.byTooltip('الإشعارات'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump(const Duration(milliseconds: 400));
  }

  testWidgets('the count follows the backend without reopening anything', (
    tester,
  ) async {
    await signIn();
    await show(tester);
    expect(badge('1'), findsNothing);
    backend.rows = [_json(1)];
    await tester.pump(const Duration(seconds: 30));
    await tester.pump();
    expect(badge('1'), findsOneWidget);

    // The open panel shows what arrives, too.
    await openPanel(tester);
    expect(find.text('عنوان 1'), findsOneWidget);
    backend.rows = [_json(2), ...backend.rows];
    await tester.pump(const Duration(seconds: 30));
    await tester.pump();
    expect(find.text('عنوان 2'), findsOneWidget);
    expect(badge('2'), findsOneWidget);
    expect(find.textContaining('مثال'), findsNothing);
  });

  testWidgets('one is marked, then unmarked, then all are', (tester) async {
    await signIn();
    backend.rows = [_json(3), _json(2), _json(1, read: true)];
    await show(tester);
    await openPanel(tester);
    await tester.tap(find.byTooltip('تعليم كمقروء').first);
    await tester.pump();
    await tester.pump();
    expect(backend.rows.first['is_read'], isTrue);
    expect(badge('1'), findsOneWidget);
    await tester.tap(find.byTooltip('تعليم كغير مقروء').first);
    await tester.pump();
    await tester.pump();
    expect(badge('2'), findsOneWidget);
    await tester.tap(find.text('تعليم الكل كمقروء'));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump(const Duration(milliseconds: 100));
    expect(backend.unread, 0);
    expect(find.byTooltip('تعليم كمقروء'), findsNothing);
    expect(find.text('تعليم الكل كمقروء'), findsNothing);
  });

  for (final (type, incoming) in [
    ('employee_transfer_request', true),
    ('employee_transfer_result', false),
  ]) {
    testWidgets('$type opens the requests where it is listed', (tester) async {
      await signIn();
      backend.rows = [_json(1, type: type, action: 'employee_transfer')];
      await show(tester);
      await openPanel(tester);
      await tester.tap(find.text('عنوان 1'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
      final screen = tester.widget<EmployeeTransfersScreen>(
        find.byType(EmployeeTransfersScreen),
      );
      expect(screen.incoming, incoming);
      expect(backend.unread, 0);
    });
  }

  for (final (manager, type, action, screen) in [
    (true, 'payout_request', 'payout_authorization', ApprovalsScreen),
    (false, 'payout_decision', 'payout_authorization', ApprovalsScreen),
    (true, 'attendance_review', 'attendance', AttendanceScreen),
    (false, 'attendance_decision', 'attendance', MyAttendanceScreen),
    (false, 'cashbox_deposit', 'cashbox', CashboxBalancesScreen),
    (
      true,
      'password_reset_request',
      'password_reset_request',
      PasswordResetRequestsScreen,
    ),
  ]) {
    testWidgets('$type opens $screen and is read', (tester) async {
      await signIn(manager: manager);
      backend.rows = [_json(1, type: type, action: action)];
      await show(tester);
      await openPanel(tester);
      await tester.tap(find.text('عنوان 1'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byType(screen), findsOneWidget);
      expect(backend.unread, 0);

      // Nothing is asked for behind another screen.
      final asked = backend.calls.length;
      await tester.pump(const Duration(minutes: 2));
      expect(backend.calls, hasLength(asked));
    });
  }

  testWidgets('a result without a screen of its own is only read', (
    tester,
  ) async {
    await signIn(manager: false);
    backend.rows = [
      _json(1, type: 'employee_transfer_result', action: 'employee_transfer'),
    ];
    await show(tester);
    await openPanel(tester);
    await tester.tap(find.text('عنوان 1'));
    await tester.pump();
    await tester.pump();
    expect(backend.unread, 0);
    expect(find.text('عنوان 1'), findsOneWidget);
  });

  test('a lost connection keeps the list and tries again', () async {
    await signIn();
    backend.rows = [_json(1)];
    final controller = NotificationsController(service: service);
    addTearDown(controller.dispose);
    controller.panelOpen = true;
    await controller.refresh();
    expect(controller.items, hasLength(1));
    backend.offline = true;
    await controller.refresh();
    expect(controller.error, isNotNull);
    expect((controller.items!.length, controller.unread), (1, 1));
    backend.offline = false;
    await controller.refresh();
    expect(controller.error, isNull);
  });

  testWidgets('a refused session is not asked again', (tester) async {
    await signIn();
    backend.rows = [_json(1)];
    final controller = NotificationsController(service: service);
    await controller.refresh();
    expect(controller.unread, 1);
    backend.status = 403;
    await controller.refresh();
    expect(controller.unread, 0);
    final asked = backend.calls.length;
    await tester.pump(const Duration(minutes: 5));
    expect(backend.calls, hasLength(asked));
    controller.dispose();
  });

  test('an answer from before the reading does not undo it', () async {
    await signIn();
    backend.rows = [_json(1)];
    final controller = NotificationsController(service: service);
    addTearDown(controller.dispose);
    controller.panelOpen = true;
    await controller.refresh();
    final gate = backend.gate = Completer<void>();
    final stale = controller.refresh();
    // The old answer is on its way while the user reads.
    while (backend.gate != null) {
      await Future<void>.delayed(Duration.zero);
    }
    await controller.setRead(controller.items!.single, true);
    gate.complete();
    await stale;
    expect(controller.items!.single.isRead, isTrue);
    expect(controller.unread, 0);
  });

  test('older pages stay when a new one arrives, without repetition', () async {
    await signIn();
    backend.rows = [for (var id = 70; id > 0; id--) _json(id)];
    final controller = NotificationsController(service: service);
    addTearDown(controller.dispose);
    controller.panelOpen = true;
    await controller.refresh();
    await controller.loadMore();
    expect(controller.items, hasLength(60));
    backend.rows = [_json(71), ...backend.rows];
    await controller.refresh();
    await controller.loadMore();
    expect(controller.items!.map((item) => item.id), [
      for (var id = 71; id > 0; id--) id,
    ]);
    expect(controller.hasMore, isFalse);
    expect(controller.unread, 71);
  });
}
