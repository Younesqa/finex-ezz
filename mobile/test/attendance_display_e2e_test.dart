// A branch screen over HTTP, from its registration to a scan of its code,
// against a running backend that uses an isolated test database:
//
//   flutter test test/attendance_display_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by attendance_e2e_data.py seed>
//
// Each run needs a new seed.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/attendance_display_devices_screen.dart';
import 'package:mobile/login.dart';
import 'package:mobile/main.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/attendance_display.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/session_context.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');

/// Keeps the last code that the server gave to the screen.
class _Client extends http.BaseClient {
  final http.Client _inner = http.Client();
  String? code;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    final response = await _inner.send(request);
    if (!request.url.path.endsWith('/attendance/qr')) return response;
    final body = await response.stream.toBytes();
    code = (jsonDecode(utf8.decode(body)) as Map)['qr_payload'] as String?;
    return http.StreamedResponse(
      Stream.value(body),
      response.statusCode,
      headers: response.headers,
    );
  }
}

void main() {
  setUp(() => HttpOverrides.global = null);
  tearDown(FinExSession.clear);

  testWidgets(
    'a registered screen shows a code that an employee checks in with',
    (tester) async {
      final client = _Client();
      await http.runWithClient(() => _run(tester, client), () => client);
    },
    skip: _tag.isEmpty,
  );
}

Future<void> _waitFor(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 200; i++) {
    await tester.pump(const Duration(milliseconds: 10));
    if (finder.evaluate().isNotEmpty) return;
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 25)),
    );
  }
  final texts = tester
      .widgetList<Text>(find.byType(Text))
      .map((widget) => widget.data)
      .join(' | ');
  fail('Not found: $finder\nOn screen: $texts');
}

Future<void> _run(WidgetTester tester, _Client client) async {
  Future<(AttendanceService, AuthService)> signIn(String name) async {
    AuthService.resetForTesting();
    FinExSession.clear();
    final auth = AuthService(storage: MemoryStorage());
    final user = (await tester.runAsync(
      () => auth.login(username: '$name-$_tag', password: _password),
    ))!;
    FinExSession.setVerifiedSession(
      user: user['username'] as String,
      branch: '${user['branch_id']}',
      branchLabel: '${user['branch_id']}',
      manager: user['role'] == 'manager',
    );
    return (
      AttendanceService(apiClient: ApiClient(authService: auth)),
      auth,
    );
  }

  // The secure storage of the branch screen.
  final store = DisplayCredentialStore(MemoryStorage());

  // The manager registers the device in hand.
  var (service, auth) = await signIn('manager');
  await tester.pumpWidget(
    MaterialApp(
      home: AttendanceDisplayDevicesScreen(
        attendanceService: service,
        store: store,
        authService: auth,
      ),
    ),
  );
  await _waitFor(tester, find.text('لا توجد أجهزة مسجلة.'));
  await tester.enterText(find.byType(TextField), 'شاشة المدخل');
  await tester.tap(find.text('تسجيل هذا الجهاز'));
  await _waitFor(tester, find.textContaining('نشط • هذا الجهاز'));
  final credential = (await store.read())!;
  expect(credential.deviceName, 'شاشة المدخل');

  // The display begins once the manager is signed out.
  await tester.tap(find.text('تسجيل الخروج وبدء العرض'));
  await _waitFor(tester, find.byType(QrImageView));
  expect(FinExSession.isManager, isFalse);
  final shown = client.code!;

  // The employee scans it, and the manager sees them at work.
  final (employee, _) = await signIn('worker');
  final scan = (await tester.runAsync(
    () => employee.scan(AttendanceScanRequest(shown)),
  ))!;
  expect(scan.eventType, AttendanceEventType.checkIn);
  expect(scan.attendance.status, AttendanceSessionStatus.open);
  (service, auth) = await signIn('deputy');
  final records = (await tester.runAsync(
    () => service.getAttendance(from: DateTime(2020)),
  ))!;
  expect(
    records.singleWhere((r) => r.id == scan.attendance.id).status,
    AttendanceSessionStatus.open,
  );
  // A code that this server did not make opens nothing.
  final forged = '${shown.substring(0, shown.length - 2)}'
      '${shown.endsWith('AA') ? 'BB' : 'AA'}';
  final (colleague, _) = await signIn('nowage');
  final refusal = await tester.runAsync(() async {
    try {
      await colleague.scan(AttendanceScanRequest(forged));
    } on AttendanceException catch (error) {
      return error.kind;
    }
    return null;
  });
  expect(refusal, isNotNull);
  expect(refusal, isNot(AttendanceErrorKind.unconfirmed));

  Future<void> restart() async {
    await tester.pumpWidget(const SizedBox());
    AuthService.resetForTesting();
    FinExSession.clear();
    client.code = null;
    final sessions = SessionManager(
      authService: AuthService(storage: MemoryStorage()),
    );
    addTearDown(sessions.dispose);
    await tester.pumpWidget(
      FinExApp(
        key: UniqueKey(),
        sessionManager: sessions,
        displayStore: store,
      ),
    );
  }

  // After a restart of the device the code is back without a manager.
  await restart();
  await _waitFor(tester, find.byType(QrImageView));
  expect(client.code, startsWith('finex-attendance:v2:'));

  // Once a manager revokes the device, it gets no code any more.
  (service, auth) = await signIn('deputy');
  final revoked = (await tester.runAsync(
    () => service.revokeDisplay(credential.deviceId),
  ))!;
  expect(revoked.isActive, isFalse);
  await restart();
  await _waitFor(tester, find.textContaining('أُلغي تسجيله'));
  expect(find.byType(QrImageView), findsNothing);
  expect(client.code, isNull);
  await tester.pageBack();
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  expect(find.byType(LoginScreen), findsOneWidget);
  await tester.pumpWidget(const SizedBox());
}
