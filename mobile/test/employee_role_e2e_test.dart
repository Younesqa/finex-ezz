// The employee form over HTTP, against a running backend that uses an isolated
// test database:
//
//   flutter test test/employee_role_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by employee_role_e2e_data.py>
//
// Each run needs new data.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_config.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/users_screen.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');

class _RecordingClient extends http.BaseClient {
  final http.Client _inner = http.Client();
  final List<(String, Map<String, dynamic>)> changes = [];

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    if (request is http.Request && request.method == 'PATCH') {
      final path = request.url.path.replaceFirst(
        RegExp(r'^/api/users/\d+'),
        '',
      );
      changes.add((path, jsonDecode(request.body) as Map<String, dynamic>));
    }
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    return _inner.send(request);
  }
}

/// The permissions the account has after signing in itself.
Future<(String, Set<String>, String)> _signInAs(String name) async {
  final login = await http.post(
    Uri.parse(ApiConfig.loginEndpoint),
    headers: const {'Content-Type': 'application/json'},
    body: jsonEncode({'username': '$name-$_tag', 'password': _password}),
  );
  expect(login.statusCode, 200, reason: login.body);
  final token = (jsonDecode(login.body) as Map)['access_token'] as String;
  final me = jsonDecode((await _me(token)).body) as Map<String, dynamic>;
  final granted = (me['permissions'] as Map?) ?? me;
  return (
    me['role'] as String,
    {
      for (final key in userPermissionLabels.keys)
        if ((granted[key] ?? granted[key.replaceFirst('can_', '')]) == true)
          key,
    },
    token,
  );
}

Future<http.Response> _me(String token) => http.get(
  Uri.parse(ApiConfig.meEndpoint),
  headers: {'Authorization': 'Bearer $token'},
);

void main() {
  setUp(() => HttpOverrides.global = null);
  tearDown(() {
    FinExSession.clear();
    UserDirectory.records.value = [];
    BranchDirectory.records.value = [];
  });

  testWidgets('demotion, permission edit and promotion through the form', (
    tester,
  ) async {
    tester.view
      ..physicalSize = const Size(900, 4000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    Future<void> until(bool Function() done) async {
      for (var i = 0; i < 200 && !done(); i++) {
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 25)),
        );
        await tester.pump(const Duration(milliseconds: 50));
      }
      final texts = tester
          .widgetList<Text>(find.byType(Text))
          .map((text) => text.data)
          .join(' | ');
      expect(done(), isTrue, reason: texts);
      await tester.pump(const Duration(milliseconds: 400));
    }

    final all = userPermissionLabels.keys.toSet();
    final client = _RecordingClient();
    late UserService service;
    late String targetToken;
    late int branch;
    await tester.runAsync(() async {
      final (role, permissions, token) = await _signInAs('target');
      expect((role, permissions.length), ('manager', all.length));
      targetToken = token;
      AuthService.resetForTesting();
      final auth = AuthService(storage: MemoryStorage());
      final user = AuthService.validateUserProfile(
        await auth.login(username: 'boss-$_tag', password: _password),
      );
      branch = user['branch_id'] as int;
      FinExSession.setVerifiedSession(
        user: 'boss-$_tag',
        branch: '$branch',
        branchLabel: 'role-$_tag',
        manager: true,
      );
      service = UserService(
        apiClient: ApiClient(authService: auth, client: client),
      );
    });
    EmployeeRecord record(String name) => UserDirectory.records.value
        .singleWhere((user) => user.username == '$name-$_tag');
    Set<String> granted(String name) => {
      for (final MapEntry(:key, :value) in record(name).permissions.entries)
        if (value) key,
    };
    final idle = find.byType(LinearProgressIndicator);

    await tester.pumpWidget(
      MaterialApp(home: UsersScreen(userService: service)),
    );
    await until(
      () => UserDirectory.records.value.length == 3 && idle.evaluate().isEmpty,
    );
    BranchDirectory.records.value = [
      BranchRecord.fromJson({
        'branch_id': branch,
        'branch_name': 'role-$_tag',
        'location': 'x',
        'phone': '0590000001',
        'email': null,
        'is_active': true,
        'created_at': '2026-12-01T00:00:00Z',
      }),
    ];

    Future<void> edit(String name) async {
      await tester.tap(
        find.descendant(
          of: find.ancestor(
            of: find.textContaining('$name-$_tag'),
            matching: find.byType(ListTile),
          ),
          matching: find.byType(PopupMenuButton<String>),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('تعديل'));
      await tester.pumpAndSettle();
    }

    Future<void> choose(String role) async {
      await tester.tap(find.byType(DropdownButtonFormField<String>));
      await tester.pumpAndSettle();
      await tester.tap(find.text(role).last);
      await tester.pumpAndSettle();
    }

    Future<List<(String, Map<String, dynamic>)>> save() async {
      client.changes.clear();
      ScaffoldMessenger.of(tester.element(find.byType(ListView)))
          .removeCurrentSnackBar();
      await tester.pump();
      await tester.tap(find.text('حفظ التعديلات'));
      await until(
        () =>
            find.text('تم تحديث بيانات الموظف.').evaluate().isNotEmpty &&
            idle.evaluate().isEmpty,
      );
      return [...client.changes];
    }

    // The demotion: one request for the role, none for permissions.
    await edit('target');
    await choose('موظف');
    var sent = await save();
    expect([for (final (path, _) in sent) path], ['', '/hourly-wage']);
    expect(sent.first.$2['role'], 'employee');
    expect(record('target').role, 'employee');
    expect(granted('target'), {'can_issue_transfers'});
    await tester.runAsync(() async {
      expect((await _me(targetToken)).statusCode, 401);
      final (role, permissions, _) = await _signInAs('target');
      expect(role, 'employee');
      expect(permissions, {'can_issue_transfers'});
    });

    // A permission is still given to an employee by ticking it.
    await edit('target');
    await tester.tap(find.text('الصلاحيات الإضافية'));
    await tester.pumpAndSettle();
    await tester.tap(find.text(userPermissionLabels['can_view_financial_reports']!));
    await tester.pumpAndSettle();
    sent = await save();
    expect(sent[1].$1, '/permissions');
    expect(sent[1].$2, {'can_view_financial_reports': true});
    expect(granted('target'), {'can_issue_transfers', 'can_view_financial_reports'});

    // A promotion gives every permission by the role alone.
    await edit('worker');
    await choose('مدير');
    sent = await save();
    expect([for (final (path, _) in sent) path], ['', '/hourly-wage']);
    expect(record('worker').role, 'manager');
    expect(granted('worker'), all);

    // Editing a manager's details changes neither the role nor permissions.
    await edit('worker');
    await tester.enterText(
      find.widgetWithText(TextFormField, 'مكان السكن والعنوان *'),
      'نابلس',
    );
    sent = await save();
    expect(sent.first.$2.containsKey('role'), isFalse);
    expect(record('worker').address, 'نابلس');
    expect(record('worker').role, 'manager');
    expect(granted('worker'), all);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 20));
  }, skip: _tag.isEmpty);
}
