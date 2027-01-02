import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/attendance_display_devices_screen.dart';
import 'package:mobile/attendance_qr_display_screen.dart';
import 'package:mobile/login.dart';
import 'package:mobile/main.dart';
import 'package:mobile/services/attendance_display.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/session_context.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

const _token = 'secret-display-token';
const _credential = DisplayCredential(
  deviceId: 5,
  deviceName: 'شاشة المدخل',
  token: _token,
);

Map<String, dynamic> deviceJson({int id = 5, bool revoked = false}) => {
  'device_id': id,
  'branch_id': 1,
  'device_name': 'شاشة $id',
  'created_by_user_id': 7,
  'created_at': '2026-12-22T08:00:00Z',
  'revoked_at': revoked ? '2026-12-22T09:00:00Z' : null,
};

/// Answers GET /qr. The server's clock differs from the device's by years.
class FakeDisplayServer {
  final List<http.Request> requests = [];
  final List<Object> failures = [];

  /// The answers wait for it.
  Future<void>? gate;
  int secondsLeft = 5;

  late final client = AttendanceDisplayClient(client: MockClient(answer));

  Future<http.Response> answer(http.Request request) async {
    requests.add(request);
    await gate;
    if (failures.isNotEmpty) {
      final failure = failures.removeAt(0);
      if (failure is http.Response) return failure;
      throw failure;
    }
    final now = DateTime.utc(2030);
    return jsonReply({
      'qr_payload': 'finex-attendance:v2:${requests.length}:signature',
      'expires_at': now.add(Duration(seconds: secondsLeft)).toIso8601String(),
      'server_time': now.toIso8601String(),
    });
  }
}

/// The manager's device list, as the server keeps it.
class FakeDeviceServer {
  final List<Map<String, dynamic>> devices = [];
  final List<Object> failures = [];

  http.Response answer(http.Request request) {
    final failure = failures.isEmpty ? null : failures.removeAt(0);
    if (failure is http.Response) return failure;
    final http.Response response;
    if (request.method == 'GET') {
      response = jsonReply(devices);
    } else if (request.url.path.endsWith('/revoke')) {
      final id = int.parse(request.url.pathSegments.reversed.elementAt(1));
      final device = devices.firstWhere((d) => d['device_id'] == id);
      device['revoked_at'] = '2026-12-22T09:00:00Z';
      response = jsonReply(device);
    } else {
      final device = {
        ...deviceJson(id: devices.length + 5),
        'device_name': (jsonDecode(request.body) as Map)['device_name'],
      };
      devices.add(device);
      response = jsonReply({...device, 'display_token': _token}, 201);
    }
    if (failure != null) throw failure;
    return response;
  }
}

void main() {
  late MemoryStorage storage;
  late DisplayCredentialStore store;

  setUp(() {
    storage = MemoryStorage();
    store = DisplayCredentialStore(storage);
  });
  tearDown(FinExSession.clear);

  group('display client', () {
    test('sends the display token only, never a user token', () async {
      final server = FakeDisplayServer()..secondsLeft = 12;
      final code = await server.client.currentCode(_credential);

      expect(code.remaining, const Duration(seconds: 12));
      final request = server.requests.single;
      expect(request.method, 'GET');
      expect(request.url.path, '/api/attendance/qr');
      expect(request.headers['X-Display-Token'], _token);
      expect(
        request.headers.keys.map((k) => k.toLowerCase()),
        isNot(contains('authorization')),
      );
    });

    for (final (failure, kind) in <(Object, AttendanceErrorKind)>[
      (http.Response('{}', 401), AttendanceErrorKind.session),
      (http.Response('{}', 403), AttendanceErrorKind.forbidden),
      (http.Response('{}', 404), AttendanceErrorKind.forbidden),
      (http.Response('{}', 409), AttendanceErrorKind.forbidden),
      (http.Response('{}', 422), AttendanceErrorKind.forbidden),
      (http.Response('{}', 500), AttendanceErrorKind.unconfirmed),
      (http.Response('{}', 200), AttendanceErrorKind.unconfirmed),
      (TimeoutException('slow'), AttendanceErrorKind.unconfirmed),
      (http.ClientException('lost'), AttendanceErrorKind.unconfirmed),
    ]) {
      final name = failure is http.Response
          ? '${failure.statusCode}'
          : '${failure.runtimeType}';
      test('$name is explained in Arabic without the token', () async {
        final server = FakeDisplayServer()..failures.add(failure);
        await expectLater(
          server.client.currentCode(_credential),
          throwsA(
            isA<AttendanceException>()
                .having((e) => e.kind, 'kind', kind)
                .having((e) => '$e', 'text', matches(RegExp('[\u0600-\u06FF]')))
                .having((e) => '$e', 'text', isNot(contains(_token))),
          ),
        );
      });
    }
  });

  group('credential store', () {
    test('keeps the credential apart from the tokens of the user', () async {
      storage.values['access_token'] = 'user';
      await store.save(_credential);

      expect((await store.read())!.token, _token);
      expect(storage.values['access_token'], 'user');
      expect(storage.values.keys, hasLength(2));
      expect('$_credential', isNot(contains(_token)));

      await store.clear();
      expect(await store.read(), isNull);
    });

    test('an unreadable entry means "not registered"', () async {
      await store.save(_credential);
      storage.values.updateAll((_, _) => '{broken');
      expect(await store.read(), isNull);
    });
  });

  group('display screen', () {
    late FakeDisplayServer server;

    Future<void> show(WidgetTester tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: AttendanceQrDisplayScreen(store: store, client: server.client),
        ),
      );
      await tester.pump();
      await tester.pump();
    }

    setUp(() => server = FakeDisplayServer());

    testWidgets('replaces the code when the server said it expires', (
      tester,
    ) async {
      await store.save(_credential);
      server.secondsLeft = 3;
      await show(tester);
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.text('شاشة المدخل'), findsOneWidget);

      // Opened in the middle of a period: 3 seconds, not 5.
      server.secondsLeft = 5;
      await tester.pump(const Duration(seconds: 2));
      expect(server.requests, hasLength(1));
      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(server.requests, hasLength(2));
      expect(find.byType(QrImageView), findsOneWidget);

      await tester.pump(const Duration(seconds: 4));
      expect(server.requests, hasLength(2));
      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(server.requests, hasLength(3));
    });

    testWidgets('a code stays until the next one arrives, but not for long', (
      tester,
    ) async {
      await store.save(_credential);
      await show(tester);
      final gate = Completer<void>();
      server.gate = gate.future;
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 1));
      expect(server.requests, hasLength(2));
      expect(find.byType(QrImageView), findsOneWidget);
      await tester.pump(const Duration(seconds: 1));
      expect(find.byType(QrImageView), findsNothing);
      gate.complete();
      await tester.pump();
      await tester.pump();
      expect(find.byType(QrImageView), findsOneWidget);
    });

    testWidgets('a device that is revoked loses its code at once', (
      tester,
    ) async {
      await store.save(_credential);
      await show(tester);
      server.failures.add(http.Response('{}', 401));
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.byType(QrImageView), findsNothing);
      expect(find.textContaining('أُلغي تسجيله'), findsOneWidget);
    });

    testWidgets('an expired code disappears while the connection is lost', (
      tester,
    ) async {
      await store.save(_credential);
      await show(tester);
      server.failures.addAll([
        http.ClientException('lost'),
        http.ClientException('lost'),
      ]);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 2));
      expect(find.byType(QrImageView), findsNothing);
      expect(find.text('تعذر الاتصال بالخادم.'), findsOneWidget);

      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.byType(QrImageView), findsNothing);

      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.text('تعذر الاتصال بالخادم.'), findsNothing);
    });

    testWidgets('a revoked device shows no code and says why', (tester) async {
      await store.save(_credential);
      server.failures.add(http.Response('{}', 401));
      await show(tester);

      expect(find.byType(QrImageView), findsNothing);
      expect(find.textContaining('أُلغي تسجيله'), findsOneWidget);
      await tester.pump(const Duration(seconds: 29));
      expect(server.requests, hasLength(1));
      expect(find.textContaining(_token), findsNothing);
    });

    testWidgets('a code from before the device slept is not shown', (
      tester,
    ) async {
      await store.save(_credential);
      await show(tester);
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await tester.pump(const Duration(minutes: 5));
      expect(server.requests, hasLength(1));

      server.failures.add(http.ClientException('lost'));
      for (final state in [
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await tester.pump();
      await tester.pump();
      expect(server.requests, hasLength(2));
      expect(find.byType(QrImageView), findsNothing);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
      expect(find.byType(QrImageView), findsOneWidget);
    });

    testWidgets('a registered device shows the code again after a restart', (
      tester,
    ) async {
      await store.save(_credential);
      final screen = <Object?>[];
      const channel = MethodChannel('finex/screen');
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(channel, (call) async {
        screen.add(call.arguments);
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
      final sessions = SessionManager(
        authService: AuthService(storage: MemoryStorage()),
      );
      addTearDown(sessions.dispose);
      final display = FakeDisplayServer();
      await http.runWithClient(() async {
        await tester.pumpWidget(
          FinExApp(sessionManager: sessions, displayStore: store),
        );
        for (var i = 0; i < 6; i++) {
          await tester.pump(const Duration(milliseconds: 200));
        }
        expect(find.byType(QrImageView), findsOneWidget);
        expect(display.requests.single.headers['X-Display-Token'], _token);
        expect(screen, [true]);

        await tester.pageBack();
        await tester.pump();
        await tester.pump(const Duration(seconds: 1));
        expect(find.byType(LoginScreen), findsOneWidget);
        expect(screen, [true, false]);
      }, () => MockClient(display.answer));
    });

    testWidgets('an unregistered device asks the server for nothing', (
      tester,
    ) async {
      await show(tester);
      expect(find.textContaining('غير مسجل كشاشة عرض'), findsOneWidget);
      expect(server.requests, isEmpty);
    });
  });

  group('device management', () {
    late FakeDeviceServer server;
    late RecordingApi api;

    Future<void> show(WidgetTester tester, {bool manager = true}) async {
      api = await RecordingApi.signIn(server.answer);
      if (!manager) {
        FinExSession.setVerifiedSession(
          user: 'ali',
          branch: '1',
          branchLabel: '1',
        );
      }
      await showScreen(
        tester,
        AttendanceDisplayDevicesScreen(
          attendanceService: AttendanceService(apiClient: api.client),
          store: store,
          authService: AuthService(storage: MemoryStorage()),
        ),
      );
    }

    Future<void> register(WidgetTester tester) async {
      await tester.enterText(find.byType(TextField), ' شاشة المدخل ');
      await tester.tap(find.text('تسجيل هذا الجهاز'));
      await tester.pumpAndSettle();
    }

    setUp(() => server = FakeDeviceServer());

    testWidgets('registers this device and keeps its token out of sight', (
      tester,
    ) async {
      final logs = <String>[];
      await runZoned(
        () async {
          await show(tester);
          await register(tester);
        },
        zoneSpecification: ZoneSpecification(
          print: (_, _, _, line) => logs.add(line),
        ),
      );

      final request = api.sent('POST').single;
      expect(request.url.path, '/api/attendance/display-devices');
      // No branch is sent: the server takes the manager's own.
      expect(jsonDecode(request.body), {'device_name': 'شاشة المدخل'});
      final saved = (await store.read())!;
      expect((saved.deviceId, saved.token), (5, _token));
      expect(find.textContaining('هذا الجهاز مسجل'), findsOneWidget);
      expect(find.text('تسجيل هذا الجهاز'), findsNothing);
      expect(find.textContaining(_token), findsNothing);
      expect(logs, isNotEmpty);
      expect(logs.join(), isNot(contains(_token)));
    });

    testWidgets('a device whose token cannot be stored is revoked', (
      tester,
    ) async {
      storage.failWrites = true;
      await show(tester);
      await register(tester);

      expect(find.textContaining('تعذر حفظ بيانات الجهاز'), findsOneWidget);
      expect(server.devices.single['revoked_at'], isNotNull);
    });

    testWidgets('a registration without an answer is not claimed', (
      tester,
    ) async {
      await show(tester);
      server.failures.add(TimeoutException('slow'));
      await register(tester);

      expect(find.textContaining('لم يكتمل التسجيل'), findsOneWidget);
      // One request only: repeating it could register a second device.
      expect(api.sent('POST'), hasLength(1));
      expect(await store.read(), isNull);
      expect(find.text('تسجيل هذا الجهاز'), findsOneWidget);
    });

    testWidgets('revokes after confirmation and forgets this device', (
      tester,
    ) async {
      server.devices.addAll([deviceJson(), deviceJson(id: 6, revoked: true)]);
      await store.save(_credential);
      await show(tester);
      expect(find.textContaining('ملغى'), findsOneWidget);

      await tester.tap(find.text('إلغاء'));
      await tester.pumpAndSettle();
      expect(api.sent('POST'), isEmpty);
      await tester.tap(find.text('إلغاء الجهاز'));
      await tester.pumpAndSettle();

      expect(
        api.sent('POST').single.url.path,
        '/api/attendance/display-devices/5/revoke',
      );
      expect(find.textContaining('ملغى'), findsNWidgets(2));
      expect(await store.read(), isNull);
      expect(find.text('تسجيل هذا الجهاز'), findsOneWidget);
    });

    for (final (status, message) in [
      (403, 'سبب الخادم'),
      (404, 'العنصر المطلوب غير موجود. حدّث البيانات.'),
      (409, 'سبب الخادم'),
      (422, 'سبب الخادم'),
    ]) {
      testWidgets('a $status is shown in Arabic', (tester) async {
        await show(tester);
        server.failures.add(jsonReply({'detail': 'سبب الخادم'}, status));
        await register(tester);

        expect(find.text(message), findsOneWidget);
        expect(await store.read(), isNull);
      });
    }

    testWidgets('starting the display signs the manager out first', (
      tester,
    ) async {
      server.devices.add(deviceJson());
      await store.save(_credential);
      final display = FakeDisplayServer();
      await http.runWithClient(() async {
        await show(tester);
        await tester.tap(find.text('تسجيل الخروج وبدء العرض'));
        for (var i = 0; i < 6; i++) {
          await tester.pump(const Duration(milliseconds: 200));
        }

        expect(FinExSession.isManager, isFalse);
        expect(await AuthService(storage: MemoryStorage()).getAccessToken(), null);
        expect(find.byType(QrImageView), findsOneWidget);
        final shown = display.requests.last;
        expect(shown.url.path, '/api/attendance/qr');
        expect(shown.headers['X-Display-Token'], _token);

        await tester.pageBack();
        await tester.pump();
        await tester.pump(const Duration(seconds: 1));
        expect(find.byType(LoginScreen), findsOneWidget);
        expect(find.byType(AttendanceDisplayDevicesScreen), findsNothing);
      }, () => MockClient(display.answer));
    });

    testWidgets('an employee cannot manage devices', (tester) async {
      await show(tester, manager: false);
      expect(find.text('هذا القسم للمدير فقط'), findsOneWidget);
      expect(api.requests, isEmpty);
    });
  });
}
