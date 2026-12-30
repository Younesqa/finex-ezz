// What the employee form shows and sends when the role changes.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/users_screen.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

const _transfers = {'can_issue_transfers', 'can_payout_transfers'};
const _saved = 'تم تحديث بيانات الموظف.';
final _save = find.text('حفظ التعديلات');

/// One account, with the rules of the backend: a manager has every permission,
/// whatever is stored, and a demotion clears all but the stored transfer ones.
class _Backend {
  _Backend({required this.role, Set<String> stored = const {}})
    : stored = {...stored};

  String role;
  Set<String> stored;
  bool active = true;
  String address = 'الخليل';
  String wage = '10.00';
  final List<String> calls = [];

  /// Answers requests whose path ends with the key, instead of doing them.
  final Map<String, FutureOr<http.Response> Function()> instead = {};

  Map<String, dynamic> get json => {
    'user_id': 29,
    'employee_number': 29,
    'branch_id': 1,
    'full_name_ar': 'عز الموظف',
    'identity_number': '123456789',
    'has_id_image': true,
    'phone': '0590000001',
    'address': address,
    'username': 'ezz.employee',
    'role': role,
    'is_active': active,
    'hourly_wage_ils': wage,
    for (final key in userPermissionLabels.keys)
      key: role == 'manager' || stored.contains(key),
  };

  List<String> get changes => [
    for (final call in calls)
      if (call.startsWith('PATCH')) call,
  ];

  FutureOr<http.Response> answer(http.Request request) {
    final path = request.url.path.replaceFirst('/api/users', '');
    calls.add('${request.method} $path ${request.body}'.trim());
    for (final MapEntry(key: end, value: reply) in instead.entries) {
      if (path.endsWith(end) && request.method == 'PATCH') return reply();
    }
    if (request.method == 'GET') return jsonReply([json]);
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    switch (path) {
      case '/29':
        address = body['address'] as String? ?? address;
        final next = body['role'] as String? ?? role;
        if (role == 'manager' && next == 'employee') {
          stored = stored.intersection(_transfers);
        }
        role = next;
      case '/29/status':
        active = body['is_active'] as bool;
      case '/29/permissions':
        if (role == 'manager') return jsonReply({'detail': 'by role'}, 409);
        if (body.isEmpty) return jsonReply({'detail': 'empty'}, 422);
        for (final MapEntry(:key, :value) in body.entries) {
          value == true ? stored.add(key) : stored.remove(key);
        }
      case '/29/hourly-wage':
        wage = body['hourly_wage_ils'] as String;
    }
    return jsonReply(json);
  }
}

void main() {
  tearDown(() {
    FinExSession.clear();
    BranchDirectory.records.value = [];
    UserDirectory.records.value = [];
  });

  Future<void> openEditor(WidgetTester tester) async {
    await tester.tap(find.byType(PopupMenuButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تعديل'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('الصلاحيات الإضافية'));
    await tester.pumpAndSettle();
  }

  Future<void> edit(WidgetTester tester, _Backend backend) async {
    final api = await RecordingApi.signIn(backend.answer);
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await openEditor(tester);
  }

  Future<void> choose(WidgetTester tester, String role) async {
    await tester.tap(find.byType(DropdownButtonFormField<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text(role).last);
    await tester.pumpAndSettle();
  }

  Finder box(String permission) =>
      find.widgetWithText(CheckboxListTile, userPermissionLabels[permission]!);
  Future<void> toggle(WidgetTester tester, String permission) async {
    await tester.tap(box(permission));
    await tester.pumpAndSettle();
  }

  Set<String> ticked(WidgetTester tester) => {
    for (final key in userPermissionLabels.keys)
      if (tester.widget<CheckboxListTile>(box(key)).value!) key,
  };
  Future<void> save(WidgetTester tester) async {
    await tester.tap(_save);
    await tester.pumpAndSettle();
  }

  Map<String, dynamic> body(String call) =>
      jsonDecode(call.substring(call.indexOf('{'))) as Map<String, dynamic>;
  Iterable<String> paths(_Backend backend) =>
      backend.changes.map((call) => call.split(' ')[1]);
  final all = userPermissionLabels.keys.toSet();

  for (final kept in [
    _transfers,
    {'can_issue_transfers'},
    <String>{},
  ]) {
    testWidgets('a demotion sends no permissions and keeps $kept', (
      tester,
    ) async {
      final backend = _Backend(
        role: 'manager',
        stored: all.difference(_transfers).union(kept),
      );
      await edit(tester, backend);
      expect(ticked(tester), all);
      await choose(tester, 'موظف');
      expect(ticked(tester), _transfers, reason: 'at once, before saving');
      await save(tester);

      expect(paths(backend), ['/29', '/29/hourly-wage']);
      expect(body(backend.changes.first)['role'], 'employee');
      expect(backend.stored, kept);
      expect(find.text(_saved), findsOneWidget);
      // The list and a reopened form show what the server has.
      expect(backend.calls.last, startsWith('GET'));
      expect(find.textContaining('| موظف'), findsOneWidget);
      await openEditor(tester);
      expect(ticked(tester), kept);
    });
  }

  testWidgets('a permission ticked with the demotion is the only one sent', (
    tester,
  ) async {
    final backend = _Backend(role: 'manager', stored: all);
    await edit(tester, backend);
    await choose(tester, 'موظف');
    await toggle(tester, 'can_view_financial_reports');
    await toggle(tester, 'can_payout_transfers');
    await save(tester);
    expect(paths(backend), ['/29', '/29/permissions', '/29/hourly-wage']);
    expect(body(backend.changes[1]), {
      'can_view_financial_reports': true,
      'can_payout_transfers': false,
    });
    expect(backend.stored, {'can_view_financial_reports', 'can_issue_transfers'});
  });

  testWidgets('normal permission editing sends what was changed', (
    tester,
  ) async {
    final backend = _Backend(
      role: 'employee',
      stored: {'can_view_financial_reports', 'can_issue_transfers'},
    );
    await edit(tester, backend);
    await toggle(tester, 'can_view_financial_reports');
    await toggle(tester, 'can_manage_cashboxes');
    await toggle(tester, 'can_manage_users');
    await toggle(tester, 'can_manage_users'); // on and off again
    expect(ticked(tester), {'can_manage_cashboxes', 'can_issue_transfers'});
    await save(tester);
    expect(body(backend.changes[1]), {
      'can_view_financial_reports': false,
      'can_manage_cashboxes': true,
    });
    expect(backend.stored, {'can_manage_cashboxes', 'can_issue_transfers'});
  });

  testWidgets('editing details changes neither role nor permissions', (
    tester,
  ) async {
    for (final role in ['employee', 'manager']) {
      final backend = _Backend(role: role, stored: {'can_view_financial_reports'});
      await edit(tester, backend);
      // Meanwhile another device changes the role and the permissions.
      backend
        ..role = role == 'manager' ? 'employee' : 'manager'
        ..stored = {'can_manage_cashboxes'};
      await tester.enterText(
        find.widgetWithText(TextFormField, 'مكان السكن والعنوان *'),
        'نابلس',
      );
      await save(tester);
      expect(paths(backend), ['/29', '/29/hourly-wage']);
      expect(body(backend.changes.first).containsKey('role'), isFalse);
      expect(backend.address, 'نابلس');
      expect(backend.role, role == 'manager' ? 'employee' : 'manager');
      expect(backend.stored, {'can_manage_cashboxes'});
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a promotion gives the role, and with it every permission', (
    tester,
  ) async {
    final backend = _Backend(role: 'employee', stored: {'can_view_financial_reports'});
    await edit(tester, backend);
    await toggle(tester, 'can_manage_cashboxes');
    await choose(tester, 'مدير');
    expect(ticked(tester), all);
    await save(tester);
    expect(paths(backend), ['/29', '/29/hourly-wage']);
    expect(body(backend.changes.first)['role'], 'manager');
    expect(find.text(_saved), findsOneWidget);
    await openEditor(tester);
    expect(ticked(tester), all);
  });

  testWidgets('only the last of several role changes counts', (tester) async {
    var backend = _Backend(role: 'manager', stored: all);
    await edit(tester, backend);
    await choose(tester, 'موظف');
    await toggle(tester, 'can_manage_users');
    await choose(tester, 'مدير');
    expect(ticked(tester), all);
    await choose(tester, 'موظف');
    expect(ticked(tester), _transfers, reason: 'the old tick is gone');
    await save(tester);
    expect(paths(backend), ['/29', '/29/hourly-wage']);
    expect(backend.stored, _transfers);
    await tester.pumpWidget(const SizedBox());

    // Back to where it began: the own permissions, not those of a new employee.
    backend = _Backend(role: 'employee', stored: {'can_view_financial_reports'});
    await edit(tester, backend);
    await choose(tester, 'مدير');
    await choose(tester, 'موظف');
    expect(ticked(tester), {'can_view_financial_reports'});
    await save(tester);
    expect(body(backend.changes.first).containsKey('role'), isFalse);
    expect(backend.stored, {'can_view_financial_reports'});
  });

  testWidgets('a refused demotion is not a success', (tester) async {
    final backend = _Backend(role: 'manager', stored: all)
      ..instead['/29'] = () => jsonReply({'detail': 'غير مسموح'}, 409);
    await edit(tester, backend);
    await choose(tester, 'موظف');
    await save(tester);
    expect(paths(backend), ['/29'], reason: 'nothing follows a failure');
    expect(find.text(_saved), findsNothing);
    expect(find.textContaining('غير مسموح'), findsOneWidget);
    expect(_save, findsOneWidget, reason: 'the form stays open');
    expect(UserDirectory.records.value.single.role, 'manager');
  });

  for (final (step, label) in [
    ('/permissions', 'الصلاحيات'),
    ('/hourly-wage', 'أجر الساعة'),
    ('/status', 'حالة الحساب'),
  ]) {
    testWidgets('a failed $step says what was saved and can be repeated', (
      tester,
    ) async {
      final backend = _Backend(role: 'manager', stored: all)
        ..instead[step] = () => jsonReply({'detail': 'عطل مؤقت'}, 500);
      await edit(tester, backend);
      await choose(tester, 'موظف');
      await toggle(tester, 'can_view_financial_reports');
      await tester.tap(find.byType(SwitchListTile));
      await tester.pumpAndSettle();
      await save(tester);
      expect(find.text(_saved), findsNothing);
      expect(
        find.textContaining(RegExp('جزء من التعديلات.*$label.*عطل مؤقت')),
        findsOneWidget,
      );
      expect(UserDirectory.records.value.single.role, 'employee');
      expect(_save, findsOneWidget);
      expect(ticked(tester), {..._transfers, 'can_view_financial_reports'});

      backend.instead.clear();
      backend.calls.clear();
      await save(tester);
      expect(body(backend.changes.first).containsKey('role'), isFalse);
      expect(find.text(_saved), findsOneWidget);
      expect(backend.stored, {..._transfers, 'can_view_financial_reports'});
      expect(backend.active, isFalse);
    });
  }

  testWidgets('a running save is neither repeated nor redirected', (
    tester,
  ) async {
    final reply = Completer<http.Response>();
    final backend = _Backend(role: 'manager', stored: all)
      ..instead['/29'] = () => reply.future;
    await edit(tester, backend);
    await choose(tester, 'موظف');
    await tester.tap(_save);
    await tester.tap(_save);
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(_save, warnIfMissed: false);
    expect(backend.changes, hasLength(1));
    expect(
      tester.widget<CheckboxListTile>(box('can_manage_users')).onChanged,
      isNull,
    );
    // Going back to the list, to choose another employee, must wait.
    await tester.binding.handlePopRoute();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(ticked(tester), _transfers);

    backend
      ..role = 'employee'
      ..stored = {'can_issue_transfers'};
    reply.complete(jsonReply(backend.json));
    await tester.pumpAndSettle();
    expect(paths(backend), ['/29', '/29/hourly-wage']);
    expect(find.text(_saved), findsOneWidget);
  });

  testWidgets('a failed refresh does not show the old role', (tester) async {
    final backend = _Backend(role: 'manager', stored: all);
    var refuse = false;
    final api = await RecordingApi.signIn(
      (request) => refuse && request.method == 'GET'
          ? jsonReply({'detail': 'لا تحديث'}, 500)
          : backend.answer(request),
    );
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await openEditor(tester);
    await choose(tester, 'موظف');
    refuse = true;
    await save(tester);
    expect(find.textContaining('لا تحديث'), findsOneWidget);
    expect(find.textContaining('| موظف'), findsOneWidget);
  });
}
