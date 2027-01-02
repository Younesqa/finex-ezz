// The manager's attendance screen over HTTP, against a running backend that uses
// an isolated test database:
//
//   flutter test test/attendance_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by attendance_e2e_data.py seed>
//
// Afterwards run `attendance_e2e_data.py verify TAG`. Each run needs a new seed.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/attendance_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_config.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');
const _record = int.fromEnvironment('E2E_RECORD');
const _second = int.fromEnvironment('E2E_SECOND');
const _noWage = int.fromEnvironment('E2E_NO_WAGE');
const _zeroWage = int.fromEnvironment('E2E_ZERO_WAGE');
const _open = int.fromEnvironment('E2E_OPEN');
const _review = int.fromEnvironment('E2E_REVIEW');
const _own = int.fromEnvironment('E2E_OWN');
const _foreign = int.fromEnvironment('E2E_FOREIGN');
const _south = int.fromEnvironment('E2E_SOUTH');
const _bulk = int.fromEnvironment('E2E_BULK');
// Both as in attendance_e2e_data.py.
const _reason = 'خطأ في إدخال الساعات';
const _formReason = 'راجعت سجل الدوام';

/// Counts the requests, and how many ran at the same time. Not those for the
/// closing time, which has a card of its own on the screen.
class _CountingClient extends http.BaseClient {
  final http.Client _inner = http.Client();
  final List<Uri> lists = [];
  int _active = 0;
  int mostActive = 0;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    if (request.url.path.endsWith('/closing-time')) return _inner.send(request);
    if (request.method == 'GET') lists.add(request.url);
    mostActive = max(mostActive, ++_active);
    try {
      return await _inner.send(request);
    } finally {
      _active--;
    }
  }
}

typedef _Login = ({
  AttendanceService service,
  ApiClient api,
  _CountingClient client,
});

Future<_Login> _signIn(String name) async {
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
  );
  final client = _CountingClient();
  final api = ApiClient(authService: auth, client: client);
  return (service: AttendanceService(apiClient: api), api: api, client: client);
}

/// Changes approved hours, after every incomplete or outdated change was refused.
/// Plain HTTP: the session of this app is static and must stay as it is.
Future<Map<String, dynamic>> _changeOnAnotherDevice(
  String name,
  int record,
  String hours,
) async {
  const json = {'Content-Type': 'application/json'};
  final login = await http.post(
    Uri.parse(ApiConfig.loginEndpoint),
    headers: json,
    body: jsonEncode({'username': '$name-$_tag', 'password': _password}),
  );
  final headers = {
    ...json,
    'Authorization':
        'Bearer ${(jsonDecode(login.body) as Map)['access_token']}',
  };
  Future<Map<String, dynamic>> read() async {
    for (var skip = 0; ; skip += 200) {
      final page = await http.get(
        Uri.parse('${ApiConfig.attendanceEndpoint}?skip=$skip&limit=200'),
        headers: headers,
      );
      expect(page.statusCode, 200, reason: page.body);
      final rows = (jsonDecode(page.body) as List).cast<Map<String, dynamic>>();
      expect(rows, isNotEmpty, reason: 'No record $record');
      for (final row in rows) {
        if (row['attendance_id'] == record) return row;
      }
    }
  }

  Future<http.Response> change(Map<String, String> fields) => http.patch(
    Uri.parse('${ApiConfig.attendanceEndpoint}/$record/approval'),
    headers: headers,
    body: jsonEncode({'approved_hours': hours, ...fields}),
  );
  Future<void> refused(int status, String part, Map<String, String> f) async {
    final response = await change(f);
    expect(response.statusCode, status, reason: response.body);
    expect(response.body, contains(part));
  }

  final before = await read();
  final seen = {'expected_approved_at': before['approved_at'] as String};
  await refused(409, 'سبب التعديل', {});
  await refused(409, 'سبب التعديل', seen);
  await refused(409, 'سبب التعديل', {'reason': _reason});
  await refused(422, 'reason', {'reason': '12345', ...seen});
  await refused(409, 'عدّل مدير آخر', {
    'reason': _reason,
    'expected_approved_at': '2020-01-01T00:00:00Z',
  });
  expect(await read(), before);

  final response = await change({'reason': _reason, ...seen});
  expect(response.statusCode, 200, reason: response.body);
  // What this manager saw is outdated now, also for a change of their own.
  await refused(409, 'مطابقة', {'reason': _reason, ...seen});
  await refused(409, 'عدّل مدير آخر', {
    'approved_hours': '1.00',
    'reason': _reason,
    ...seen,
  });
  return jsonDecode(response.body) as Map<String, dynamic>;
}

Matcher _refused(AttendanceErrorKind kind, [String part = '']) => throwsA(
  isA<AttendanceException>()
      .having((e) => e.kind, 'kind', kind)
      .having((e) => e.message, 'message', contains(part)),
);

void main() {
  setUp(() => HttpOverrides.global = null);
  tearDown(FinExSession.clear);

  Finder card(int id) => find.byKey(ValueKey('attendance-$id'));
  Finder inCard(int id, String text) =>
      find.descendant(of: card(id), matching: find.textContaining(text));

  Future<void> waitFor(WidgetTester tester, Finder finder) async {
    for (var i = 0; i < 200; i++) {
      await tester.pump(const Duration(milliseconds: 10));
      if (finder.evaluate().isNotEmpty) {
        await tester.pump(const Duration(milliseconds: 400));
        return;
      }
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 25)),
      );
    }
    final texts = tester
        .widgetList<Text>(find.byType(Text))
        .map((widget) => widget.data)
        .take(60)
        .join(' | ');
    fail('Not found: $finder\nOn screen: $texts');
  }

  Future<void> tap(WidgetTester tester, Finder finder) async {
    await waitFor(tester, finder);
    await tester.ensureVisible(finder.last);
    await tester.tap(finder.last);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
  }

  Future<_Login> open(WidgetTester tester, String name) async {
    tester.view
      ..physicalSize = const Size(1000, 6000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final login = (await tester.runAsync(() => _signIn(name)))!;
    await tester.pumpWidget(
      MaterialApp(home: AttendanceScreen(attendanceService: login.service)),
    );
    await waitFor(tester, find.textContaining('الحاضرون الآن'));
    return login;
  }

  Future<void> filter(WidgetTester tester, String name) async {
    await tap(tester, find.byType(DropdownButtonFormField<int?>));
    await tap(tester, find.textContaining('$name-$_tag'));
  }

  Future<void> approve(WidgetTester tester, int id, String hours) async {
    await tap(
      tester,
      find.descendant(of: card(id), matching: find.text('اعتماد الساعات')),
    );
    await tester.enterText(find.byType(TextField), hours);
    await tap(tester, find.text('متابعة'));
  }

  final skip = _tag.isEmpty;

  testWidgets(
    'a manager reads three pages, approves, and sees the change of a colleague',
    (tester) async {
      final login = await open(tester, 'manager');

      // Every page arrived once, and the numbers count all of them.
      expect(
        [for (final uri in login.client.lists) uri.queryParameters['skip']],
        ['0', '200', '400'],
      );
      expect(
        login.client.lists.any(
          (u) => u.queryParameters.containsKey('branch_id'),
        ),
        isFalse,
      );
      expect(
        find.text(
          'الحاضرون الآن: 1\nبانتظار الاعتماد: ${_bulk + 5}\nتحتاج مراجعة: 1',
        ),
        findsOneWidget,
      );

      await filter(tester, 'present');
      expect(inCard(_open, 'حاضر الآن'), findsOneWidget);
      expect(inCard(_open, 'اعتماد الساعات'), findsNothing);
      await filter(tester, 'forgot');
      expect(inCard(_review, 'يحتاج مراجعة'), findsOneWidget);
      expect(inCard(_review, 'أكثر من 16 ساعة'), findsOneWidget);
      expect(inCard(_review, 'حاضر الآن'), findsNothing);
      // 08:00 UTC, on the day summer time ended in Hebron but not in Israel.
      expect(inCard(_review, 'الدخول: 24/10/2026 10:00'), findsOneWidget);
      expect(
        find.descendant(
          of: card(_review),
          matching: find.bySubtype<ButtonStyleButton>(),
        ),
        findsNothing,
      );
      await filter(tester, 'zero');
      expect(inCard(_zeroWage, 'أجر الساعة: غير محدد'), findsOneWidget);
      expect(inCard(_zeroWage, '0.00'), findsNothing);

      // The server refuses an approval without a wage and says why.
      await filter(tester, 'nowage');
      await approve(tester, _noWage, '5');
      await tap(tester, find.text('تأكيد'));
      await waitFor(tester, find.text('لم يتم اعتماد الساعات'));
      expect(
        find.textContaining('لا يوجد أجر ساعة أكبر من صفر'),
        findsOneWidget,
      );
      await tap(tester, find.text('حسناً'));

      await filter(tester, 'worker');
      // 00:30 of the first day of the month in Hebron is still the previous
      // day in UTC, and the server's filter includes it.
      expect(inCard(_record, 'الدخول: 01/'), findsOneWidget);
      expect(inCard(_record, ' 00:30'), findsOneWidget);
      await approve(tester, _record, '8.01');
      expect(find.textContaining('لا يمكن أن تتجاوز'), findsOneWidget);
      await tester.enterText(find.byType(TextField), '7.5');
      await tap(tester, find.text('متابعة'));
      await tap(tester, find.text('تأكيد'));
      // The wage at check-in, not the later raise to 35.
      await waitFor(tester, inCard(_record, 'المبلغ المستحق: 150.00 ILS'));
      expect(inCard(_record, 'أجر الساعة: 20.00 ILS'), findsOneWidget);
      // Shown once the list was read again.
      await waitFor(tester, find.textContaining('تم اعتماد ساعات'));
      expect(inCard(_record, 'الساعات المعتمدة: 7.50'), findsOneWidget);
      expect(inCard(_record, 'اعتماد الساعات'), findsNothing);

      // Meanwhile a colleague changes the approval on another device.
      final before = login.client.lists.length;
      final changed = await tester.runAsync(
        () => _changeOnAnotherDevice('deputy', _record, '6.25'),
      );
      expect(changed!['earned_ils'], '125.00');
      await tester.pump(const Duration(seconds: 40));
      expect(login.client.lists.length, before);
      await tester.pump(const Duration(seconds: 6));
      await waitFor(tester, inCard(_record, 'المبلغ المستحق: 125.00 ILS'));
      expect(login.client.lists.length, before + 3);
      // The filter survived: only this employee's two records.
      expect(card(_second), findsOneWidget);
      expect(find.textContaining('bulk-$_tag'), findsNothing);

      // This manager changes it once more, through the form.
      await tap(tester, inCard(_record, 'تعديل الساعات المعتمدة'));
      expect(find.text('الساعات المعتمدة حالياً: 6.25'), findsOneWidget);
      await tester.enterText(find.byKey(const ValueKey('approved-hours')), '7');
      await tap(tester, find.text('متابعة'));
      expect(find.text('سبب التعديل مطلوب.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('change-reason')),
        '  $_formReason ',
      );
      await tap(tester, find.text('متابعة'));
      await tap(tester, find.text('تأكيد'));
      await waitFor(tester, inCard(_record, 'المبلغ المستحق: 140.00 ILS'));
      await waitFor(tester, find.textContaining('تم تعديل ساعات'));
      expect(inCard(_record, 'الساعات المعتمدة: 7.00'), findsOneWidget);
      expect(login.client.mostActive, 1);
    },
    skip: skip,
  );

  testWidgets('a manager cannot approve their own old session', (tester) async {
    await open(tester, 'promoted');
    await filter(tester, 'promoted');
    await approve(tester, _own, '4');
    await tap(tester, find.text('تأكيد'));
    await waitFor(tester, find.text('لم يتم اعتماد الساعات'));
    expect(find.text('لا يمكنك مراجعة سجل حضورك.'), findsOneWidget);
    await tap(tester, find.text('حسناً'));
    expect(inCard(_own, 'بانتظار الاعتماد'), findsOneWidget);
  }, skip: skip);

  test('branches are isolated and the server validates approvals', () async {
    final (:service, :api, client: _) = await _signIn('deputy');
    final records = await service.getAttendance(from: DateTime(2020));
    expect(records.map((r) => r.id).toSet(), hasLength(_bulk + 7));
    expect(records.map((r) => r.branchId).toSet(), hasLength(1));
    expect(records.map((r) => r.id), isNot(contains(_foreign)));

    await expectLater(
      service.approve(_foreign, '1'),
      _refused(AttendanceErrorKind.notFound),
    );
    await expectLater(
      api.get(Uri.parse('${ApiConfig.attendanceEndpoint}?branch_id=$_south')),
      throwsA(isA<Forbidden>()),
    );
    await expectLater(
      service.approve(_second, '6.01'),
      _refused(AttendanceErrorKind.conflict, 'لا يمكن أن تتجاوز'),
    );
    for (final id in [_open, _review]) {
      await expectLater(
        service.approve(id, '1'),
        _refused(AttendanceErrorKind.conflict, 'لم يتم تسجيل الانصراف'),
      );
    }
    for (final hours in ['-1', '1.234', 'x']) {
      await expectLater(
        service.approve(_second, hours),
        _refused(AttendanceErrorKind.invalid),
      );
    }
    // A reason must be text, and nobody names the approving manager.
    for (final (field, value, error) in [
      ('reason', '    ', 'at least 5 characters'),
      ('reason', '12345', 'at least 5 characters'),
      ('approved_by_user_id', '1', 'extra_forbidden'),
    ]) {
      await expectLater(
        api.patch(
          Uri.parse('${ApiConfig.attendanceEndpoint}/$_second/approval'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({'approved_hours': '5', field: value}),
        ),
        throwsA(
          isA<ValidationError>().having(
            (e) => e.responseBody,
            'body',
            allOf(contains(field), contains(error)),
          ),
        ),
      );
    }
    // The current approval, so that only the role can refuse the employee below.
    final approvedAt = records.singleWhere((r) => r.id == _record).approvedAt!;
    final second = (await service.getAttendance(from: DateTime(2020)))
        .singleWhere((r) => r.id == _second);
    expect((second.isApproved, second.approvedHours), (false, null));

    final other = await _signIn('other');
    expect(
      (await other.service.getAttendance(from: DateTime(2020))).single.id,
      _foreign,
    );
    final employee = await _signIn('worker');
    await expectLater(
      employee.service.getAttendance(),
      _refused(AttendanceErrorKind.forbidden),
    );
    await expectLater(
      employee.service.approve(_second, '1'),
      _refused(AttendanceErrorKind.forbidden),
    );
    await expectLater(
      employee.service.changeApproval(
        _record,
        '1',
        reason: _reason,
        seenApprovedAt: approvedAt,
      ),
      _refused(AttendanceErrorKind.forbidden),
    );
  }, skip: skip);
}
