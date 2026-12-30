import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/employee_transfers_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/employee_transfer_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/users_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'transfer_test_support.dart';

Map<String, dynamic> _json(
  int id, {
  int from = 2,
  int to = 4,
  String status = 'pending',
}) => {
  'request_id': id,
  'user_id': 9,
  'employee_name': 'موظف $id',
  'from_branch_id': from,
  'from_branch_name': 'الفرع $from',
  'to_branch_id': to,
  'to_branch_name': 'الفرع $to',
  'reason': 'حاجة العمل $id',
  'requested_by_user_id': 7,
  'requested_by_name': 'المدير الطالب',
  'created_at': '2026-12-22T10:00:00Z',
  'status': status,
  'decided_by_user_id': status == 'pending' ? null : 8,
  'decided_by_name': status == 'pending' ? null : 'مدير آخر',
  'decided_at': status == 'pending' ? null : '2026-12-22T11:00:00Z',
};

Map<String, dynamic> _user(int id, int branch, {String role = 'employee'}) => {
  'user_id': id,
  'employee_number': id,
  'branch_id': branch,
  'full_name_ar': 'الاسم $id',
  'username': 'user$id',
  'role': role,
  'is_active': true,
  'has_id_image': false,
};

class _Backend {
  List<Map<String, dynamic>> requests = [];
  List<Map<String, dynamic>> users = [];
  final posts = <http.Request>[];
  http.Response? refuse;
  bool offline = false;

  late final client = MockClient((call) async {
    if (offline) throw http.ClientException('offline');
    final path = call.url.path;
    if (path == '/api/branches') {
      return jsonReply([
        for (final id in [2, 4, 5])
          {
            'branch_id': id,
            'branch_name': 'الفرع $id',
            'location': 'x',
            'phone': '0590000000',
            'email': null,
            'is_active': id != 5,
          },
      ]);
    }
    if (path == '/api/users') return jsonReply(users);
    if (call.method == 'GET') {
      final query = call.url.queryParameters;
      return jsonReply(
        requests
            .where(
              (r) => query['status'] == null || r['status'] == query['status'],
            )
            .skip(int.parse(query['skip']!))
            .take(int.parse(query['limit']!))
            .toList(),
      );
    }
    posts.add(call);
    final refusal = refuse;
    refuse = null;
    if (refusal != null) return refusal;
    if (path.endsWith('/employee-transfers')) return jsonReply(_json(70), 201);
    final parts = call.url.pathSegments;
    final id = int.parse(parts[parts.length - 2]);
    final index = requests.indexWhere((r) => r['request_id'] == id);
    return jsonReply(
      requests[index] = _json(
        id,
        from: requests[index]['from_branch_id'] as int,
        to: requests[index]['to_branch_id'] as int,
        status: switch (parts.last) {
          'approve' => 'approved',
          'reject' => 'rejected',
          _ => 'cancelled',
        },
      ),
    );
  });
}

void main() {
  late _Backend backend;
  late ApiClient api;
  late EmployeeTransferService service;

  Future<void> signIn(String branch, {bool manager = true}) async {
    AuthService.resetForTesting();
    backend = _Backend();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    api = ApiClient(authService: auth, client: backend.client);
    service = EmployeeTransferService(apiClient: api);
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: branch,
      branchLabel: branch,
      manager: manager,
      grants: {'manage_users': true},
    );
  }

  tearDown(FinExSession.clear);

  Future<void> show(WidgetTester tester, Widget screen) async {
    tester.view
      ..physicalSize = const Size(1000, 3600)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(MaterialApp(home: screen));
    await tester.pumpAndSettle();
  }

  Finder card(int id) => find.byKey(ValueKey('employee-transfer-$id'));

  Future<void> decide(WidgetTester tester, String button) async {
    await tester.tap(find.text(button));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
  }

  for (final (button, action, label) in [
    ('موافقة', 'approve', 'تمت الموافقة'),
    ('رفض', 'reject', 'مرفوض'),
  ]) {
    testWidgets('the receiving manager can $action', (tester) async {
      await signIn('4');
      backend.requests = [_json(9), _json(8, from: 4, to: 2)];
      await show(tester, EmployeeTransfersScreen(service: service));
      expect(card(9), findsOneWidget);
      expect(card(8), findsNothing);
      expect(find.text('إلغاء الطلب'), findsNothing);
      await decide(tester, button);
      expect(
        backend.posts.single.url.path,
        '/api/employee-transfers/9/$action',
      );
      expect(find.text('طلب نقل موظف 9: $label'), findsOneWidget);
      expect(card(9), findsNothing, reason: 'the list was read again');
    });
  }

  testWidgets('the asking branch only follows and cancels', (tester) async {
    await signIn('2');
    backend.requests = [_json(9), _json(7, status: 'rejected')];
    await show(
      tester,
      EmployeeTransfersScreen(service: service, incoming: false),
    );
    expect(card(9), findsOneWidget);
    expect(card(7), findsOneWidget);
    expect(find.text('موافقة'), findsNothing);
    expect(find.text('رفض'), findsNothing);
    await decide(tester, 'إلغاء الطلب');
    expect(backend.posts.single.url.path, endsWith('/9/cancel'));
    expect(find.text('إلغاء الطلب'), findsNothing);
  });

  testWidgets('a request that somebody else decided is read again', (
    tester,
  ) async {
    await signIn('4');
    backend.requests = [_json(9)];
    await show(tester, EmployeeTransfersScreen(service: service));
    backend
      ..refuse = jsonReply({'detail': 'تمت معالجة هذا الطلب مسبقاً.'}, 409)
      ..requests = [_json(9, status: 'approved')];
    await decide(tester, 'موافقة');
    expect(find.text('تمت معالجة هذا الطلب مسبقاً.'), findsOneWidget);
    expect(card(9), findsNothing);
  });

  testWidgets('a double tap decides once', (tester) async {
    await signIn('4');
    backend.requests = [_json(9)];
    await show(tester, EmployeeTransfersScreen(service: service));
    await tester.tap(find.text('موافقة'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.tap(find.text('تأكيد'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(backend.posts, hasLength(1));
  });

  testWidgets('a lost connection is explained and can be retried', (
    tester,
  ) async {
    await signIn('4');
    backend
      ..requests = [_json(9)]
      ..offline = true;
    await show(tester, EmployeeTransfersScreen(service: service));
    expect(find.text('تعذر الاتصال بالخادم.'), findsOneWidget);
    backend.offline = false;
    await tester.tap(find.byTooltip('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(card(9), findsOneWidget);
  });

  testWidgets('an employee loads nothing', (tester) async {
    await signIn('4', manager: false);
    backend.requests = [_json(9)];
    await show(tester, EmployeeTransfersScreen(service: service));
    expect(find.text('طلبات النقل مخصصة لمديري الفروع.'), findsOneWidget);
    expect(card(9), findsNothing);
  });

  group('asking', () {
    Future<void> open(WidgetTester tester) async {
      await signIn('2');
      await BranchDirectory.refresh(
        force: true,
        service: BranchService(apiClient: api),
      );
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (context) => TextButton(
              onPressed: () => requestEmployeeTransfer(
                context,
                employee: EmployeeRecord.fromJson(_user(9, 2)),
                service: service,
              ),
              child: const Text('open'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    Future<void> fill(WidgetTester tester) async {
      await tester.tap(find.byKey(const ValueKey('transfer-branch')));
      await tester.pumpAndSettle();
      expect(find.text('الفرع 2'), findsNothing, reason: 'the own branch');
      expect(find.text('الفرع 5'), findsNothing, reason: 'inactive');
      await tester.tap(find.text('الفرع 4').last);
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('transfer-reason')),
        ' حاجة العمل ',
      );
    }

    final send = find.byKey(const ValueKey('transfer-send'));

    testWidgets('needs a branch and a reason, then sends once', (tester) async {
      await open(tester);
      await tester.tap(send);
      await tester.pumpAndSettle();
      expect(find.text('اختر الفرع المستقبل.'), findsOneWidget);
      expect(find.text('اكتب سبباً من 5 إلى 500 حرف.'), findsOneWidget);
      expect(backend.posts, isEmpty);
      await fill(tester);
      await tester.tap(send);
      await tester.pumpAndSettle();
      expect(jsonDecode(backend.posts.single.body), {
        'user_id': 9,
        'to_branch_id': 4,
        'reason': 'حاجة العمل',
      });
      expect(send, findsNothing);
    });

    testWidgets('offers branches that arrive after it opened', (tester) async {
      await open(tester);
      final loaded = BranchDirectory.records.value;
      BranchDirectory.records.value = [];
      await tester.pumpAndSettle();
      BranchDirectory.records.value = loaded;
      await tester.pumpAndSettle();
      await fill(tester);
    });

    testWidgets('puts a refusal at its field, or shows its reason', (
      tester,
    ) async {
      await open(tester);
      await fill(tester);
      backend.refuse = jsonReply({
        'detail': [
          {
            'loc': ['body', 'reason'],
            'type': 'value_error',
            'msg': 'Value error, A reason of at least 5 characters is required',
            'input': 'secret',
          },
        ],
      }, 422);
      await tester.tap(send);
      await tester.pumpAndSettle();
      final field = tester.widget<TextField>(
        find.byKey(const ValueKey('transfer-reason')),
      );
      expect(field.decoration!.errorText, 'اكتب سبباً من 5 أحرف على الأقل.');
      expect(find.textContaining('secret'), findsNothing);

      backend.refuse = jsonReply({
        'detail': 'لا يمكن نقل الموظف إلى فرع آخر قبل تصفير أرصدة صندوقه.',
      }, 409);
      await tester.tap(send);
      await tester.pumpAndSettle();
      expect(find.textContaining('قبل تصفير أرصدة صندوقه'), findsOneWidget);
      expect(send, findsOneWidget, reason: 'the dialog stays open');
    });
  });

  testWidgets('only an active employee of the own branch can be moved', (
    tester,
  ) async {
    await signIn('2');
    backend.users = [
      _user(1, 2),
      _user(2, 4),
      _user(3, 2, role: 'manager'),
      {..._user(4, 2), 'is_active': false},
    ];
    await BranchDirectory.refresh(
      force: true,
      service: BranchService(apiClient: api),
    );
    await show(
      tester,
      UsersScreen(
        userService: UserService(apiClient: api),
        transferService: service,
      ),
    );
    for (final (id, offered) in [
      (1, true),
      (2, false),
      (3, false),
      (4, false),
    ]) {
      final tile = find.widgetWithText(ListTile, '$id — الاسم $id');
      await tester.ensureVisible(tile);
      await tester.tap(
        find.descendant(
          of: tile,
          matching: find.byType(PopupMenuButton<String>),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('طلب نقل إلى فرع آخر'),
        offered ? findsOneWidget : findsNothing,
        reason: '$id',
      );
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
    }
  });

  group('from the screen of the requests', () {
    Future<void> openChoice(WidgetTester tester) async {
      await show(
        tester,
        EmployeeTransfersScreen(
          service: service,
          userService: UserService(apiClient: api),
          branchService: BranchService(apiClient: api),
        ),
      );
      await tester.tap(find.text('طلب نقل موظف'));
      await tester.pumpAndSettle();
    }

    testWidgets('a manager chooses the employee, and sees the request', (
      tester,
    ) async {
      await signIn('2');
      backend
        ..users = [
          _user(1, 2),
          _user(2, 4),
          _user(3, 2, role: 'manager'),
          {..._user(4, 2), 'is_active': false},
          {..._user(5, 2), 'can_manage_users': true},
        ]
        ..requests = [_json(70)];
      await openChoice(tester);
      expect(find.text('1 — الاسم 1'), findsOneWidget);
      for (final id in [2, 3, 4]) {
        expect(find.text('$id — الاسم $id'), findsNothing);
      }
      // Whoever manages something is shown with what to do first.
      expect(find.textContaining('أزل صلاحيات الإدارة'), findsOneWidget);
      await tester.tap(find.text('5 — الاسم 5'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('transfer-send')), findsNothing);

      await tester.tap(find.text('1 — الاسم 1'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('transfer-branch')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('الفرع 4').last);
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('transfer-reason')),
        'حاجة العمل',
      );
      await tester.tap(find.byKey(const ValueKey('transfer-send')));
      await tester.pumpAndSettle();
      expect(jsonDecode(backend.posts.single.body), {
        'user_id': 1,
        'to_branch_id': 4,
        'reason': 'حاجة العمل',
      });
      expect(find.textContaining('أُرسل طلب النقل'), findsOneWidget);
      expect(card(70), findsOneWidget, reason: 'the requests of the branch');
      expect(find.text('إلغاء الطلب'), findsOneWidget);
    });

    testWidgets('an empty branch is explained', (tester) async {
      await signIn('2');
      backend.users = [_user(3, 2, role: 'manager')];
      await openChoice(tester);
      expect(find.textContaining('لا يوجد في فرعك موظف نشط'), findsOneWidget);
      await tester.tap(find.text('إغلاق'));
      await tester.pumpAndSettle();
      expect(backend.posts, isEmpty);
    });
  });

  testWidgets('the drawer counts the requests that wait for the manager', (
    tester,
  ) async {
    await signIn('4');
    SharedPreferences.setMockInitialValues({});
    backend.requests = [
      _json(9),
      _json(8),
      _json(7, from: 4, to: 2),
      _json(6, status: 'approved'),
    ];
    Finder count(String number) => find.descendant(
      of: find.widgetWithText(ListTile, 'طلبات نقل الموظفين'),
      matching: find.text(number),
    );
    await show(tester, ManagerDashboard(employeeTransferService: service));
    await tester.tap(find.byTooltip('فتح القائمة'));
    await tester.pumpAndSettle();
    expect(count('2'), findsOneWidget);

    await tester.tap(find.text('طلبات نقل الموظفين'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('رفض').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
    Navigator.of(tester.element(find.byType(EmployeeTransfersScreen))).pop();
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('فتح القائمة'));
    await tester.pumpAndSettle();
    expect(count('1'), findsOneWidget);
  });

  testWidgets('the employees come first, and back leaves only the form', (
    tester,
  ) async {
    await signIn('2');
    backend.users = [_user(1, 2)];
    await show(tester, UsersScreen(userService: UserService(apiClient: api)));
    expect(find.text('1 — الاسم 1'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);

    await tester.tap(find.text('إضافة موظف'));
    await tester.pumpAndSettle();
    expect(find.text('إضافة موظف جديد'), findsOneWidget);
    expect(find.text('1 — الاسم 1'), findsNothing);
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.text('1 — الاسم 1'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
  });
}
