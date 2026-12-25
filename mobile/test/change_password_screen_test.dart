import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/change_password_screen.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';

const _current = 'TemporaryPassword123!';
const _new = 'NewEmployeePassword123!';

void main() {
  testWidgets('submits a JSON object and advances only on success', (
    tester,
  ) async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/auth/change-password');
      expect(request.headers['content-type'], 'application/json');
      expect(jsonDecode(request.body), {
        'current_password': _current,
        'new_password': _new,
      });
      return http.Response(
        jsonEncode({'message': 'Password changed successfully'}),
        200,
      );
    });

    await tester.pumpWidget(_screen(client));
    await _fillAndSubmit(tester);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(ChangePasswordScreen), findsNothing);
    expect(find.byType(EmployeeDashboard), findsOneWidget);
  });

  group('HTTP 422 shows an Arabic reason and never the raw response', () {
    for (final (name, body, shown) in [
      (
        'a too short new password',
        _pydantic(
          'new_password',
          'string_too_short',
          'String should have at least 12 characters',
        ),
        'كلمة المرور الجديدة يجب ألا تقل عن 12 خانة.',
      ),
      (
        'a missing current password',
        _pydantic('current_password', 'missing', 'Field required'),
        'أدخل كلمة المرور المؤقتة أو الحالية.',
      ),
      (
        'a body that is not a JSON object',
        _pydantic(
          'body',
          'model_attributes_type',
          'Input should be a valid dictionary or object to extract fields from',
        ),
        'لم يصل الطلب إلى الخادم بصيغة صحيحة. أعد المحاولة، '
            'وإن تكرر ذلك فأبلغ الدعم الفني.',
      ),
      (
        'the password policy',
        jsonEncode({
          'detail': 'New password must differ from the temporary password',
        }),
        'يجب أن تختلف كلمة المرور الجديدة عن المؤقتة.',
      ),
      (
        'an unknown field',
        _pydantic('other', 'value_error', 'Value error, x'),
        _fallback,
      ),
      (
        'an unknown text',
        jsonEncode({'detail': 'Some new server rule'}),
        _fallback,
      ),
      (
        'a detail of another shape',
        jsonEncode({
          'detail': {'code': 7},
        }),
        _fallback,
      ),
      ('an empty list', jsonEncode({'detail': []}), _fallback),
      (
        'a body that is not JSON',
        '<html>Unprocessable {"x": 1}</html>',
        _fallback,
      ),
      ('an empty body', '', _fallback),
    ]) {
      testWidgets(name, (tester) async {
        final shownText = await _submitAgainst(
          tester,
          http.Response(body, 422),
        );
        expect(shownText.split('\n'), contains(shown));
        expect(find.byType(ChangePasswordScreen), findsOneWidget);
        expect(find.byType(EmployeeDashboard), findsNothing);
      });
    }
  });

  testWidgets('a wrong current password is explained', (tester) async {
    final shown = await _submitAgainst(
      tester,
      http.Response(
        jsonEncode({'detail': 'Current password is incorrect'}),
        400,
      ),
    );
    expect(shown.split('\n'), contains('كلمة المرور المؤقتة غير صحيحة.'));
  });

  testWidgets('HTTP 500 says the server failed and nothing changed', (
    tester,
  ) async {
    final shown = await _submitAgainst(
      tester,
      http.Response('Internal Server Error', 500),
    );
    expect(
      shown.split('\n'),
      contains(
        'حدث خطأ في الخادم، ولم تتغير كلمة المرور. أعد المحاولة لاحقاً.',
      ),
    );
    expect(find.byType(ChangePasswordScreen), findsOneWidget);
  });

  testWidgets('HTTP 429 asks the user to wait', (tester) async {
    final shown = await _submitAgainst(
      tester,
      http.Response(jsonEncode({'detail': 'Too many attempts'}), 429),
    );
    expect(
      shown.split('\n'),
      contains(
        'محاولات كثيرة لتغيير كلمة المرور. انتظر 15 دقيقة ثم أعد المحاولة.',
      ),
    );
  });

  testWidgets('HTTP 401 with an expired session asks to sign in again', (
    tester,
  ) async {
    final sessions = _RecordingSessionManager();
    final shown = await _submitAgainst(
      tester,
      http.Response(jsonEncode({'detail': 'Not authenticated'}), 401),
      auth: _AuthenticatedAuthService(refresh: RefreshOutcome.sessionExpired),
      sessions: sessions,
    );
    expect(
      shown.split('\n'),
      contains('انتهت الجلسة. سجّل الدخول من جديد ثم غيّر كلمة المرور.'),
    );
    expect(sessions.expiredGenerations, [1]);
    expect(find.byType(EmployeeDashboard), findsNothing);
  });

  testWidgets('a lost connection is reported as such', (tester) async {
    final client = MockClient((_) async => throw http.ClientException('down'));
    await tester.pumpWidget(_screen(client));
    await _fillAndSubmit(tester);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(
      find.text('تعذر الاتصال بالخادم. تحقق من الشبكة وأعد المحاولة.'),
      findsOneWidget,
    );
  });

  test('the API client logs no password, token or response body', () async {
    const token = 'secret-access-token-123';
    final echoed = jsonEncode({
      'detail': [
        {
          'loc': ['body', 'new_password'],
          'type': 'string_too_short',
          'msg': 'too short',
          'input': _new,
        },
      ],
      'refresh_token': 'secret-refresh-token-456',
    });
    final lines = <String>[];
    Object? failure;
    await runZoned(
      () async {
        try {
          await ApiClient(
            authService: _AuthenticatedAuthService(token: token),
            client: MockClient((_) async => http.Response(echoed, 422)),
          ).post(
            Uri.parse('http://127.0.0.1/auth/change-password?user=x'),
            body: {'current_password': _current, 'new_password': _new},
          );
        } catch (error) {
          failure = error;
        }
      },
      zoneSpecification: ZoneSpecification(
        print: (self, parent, zone, line) => lines.add(line),
      ),
    );

    expect(failure, isA<ValidationError>());
    final error = failure! as ValidationError;
    expect(
      error.responseBody,
      echoed,
      reason: 'the screen still gets the reasons',
    );
    expect(lines, ['[API Client] POST /auth/change-password -> 422']);
    for (final secret in [
      _current,
      _new,
      token,
      'secret-refresh-token-456',
      'user=x',
      'detail',
    ]) {
      expect(lines.join('\n'), isNot(contains(secret)));
      expect(error.message, isNot(contains(secret)));
      expect('$error', isNot(contains(secret)));
    }
  });
}

const _fallback =
    'رفض الخادم بيانات تغيير كلمة المرور. تحقق من الحقول وأعد المحاولة.';

String _pydantic(String field, String type, String message) => jsonEncode({
  'detail': [
    {
      'loc': field == 'body' ? ['body'] : ['body', field],
      'type': type,
      'msg': message,
      'input': _new,
    },
  ],
});

/// Submits the form against [reply]; returns every text on screen, one per line.
Future<String> _submitAgainst(
  WidgetTester tester,
  http.Response reply, {
  _AuthenticatedAuthService? auth,
  SessionManager? sessions,
}) async {
  await tester.pumpWidget(
    _screen(MockClient((_) async => reply), auth: auth, sessions: sessions),
  );
  await _fillAndSubmit(tester);
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 100));
  // Whatever is shown, the response itself never is.
  for (final text in tester.widgetList<Text>(find.byType(Text))) {
    final data = text.data ?? '';
    expect(data, isNot(contains('{')), reason: 'raw JSON on screen: $data');
    expect(data, isNot(contains('detail')));
    expect(data, isNot(contains(_new)));
  }
  return [
    for (final text in tester.widgetList<Text>(find.byType(Text))) ?text.data,
  ].join('\n');
}

Widget _screen(
  http.Client client, {
  _AuthenticatedAuthService? auth,
  SessionManager? sessions,
}) {
  final authService = auth ?? _AuthenticatedAuthService();
  return MaterialApp(
    home: ChangePasswordScreen(
      apiClient: ApiClient(
        authService: authService,
        sessionManager: sessions ?? _RecordingSessionManager(authService),
        client: client,
      ),
    ),
  );
}

Future<void> _fillAndSubmit(WidgetTester tester) async {
  await tester.enterText(find.byType(TextFormField).at(0), _current);
  await tester.enterText(find.byType(TextFormField).at(1), _new);
  await tester.enterText(find.byType(TextFormField).at(2), _new);
  await tester.tap(find.text('حفظ كلمة المرور'));
}

class _AuthenticatedAuthService extends AuthService {
  _AuthenticatedAuthService({
    this.token = 'test-access-token',
    this.refresh = RefreshOutcome.sessionExpired,
  });

  final String token;
  final RefreshOutcome refresh;

  @override
  Future<AuthTokenSnapshot> getAccessTokenSnapshot() async =>
      AuthTokenSnapshot(accessToken: token, sessionGeneration: 1);

  @override
  Future<RefreshOutcome> refreshAccessTokenWithOutcome() async => refresh;
}

class _RecordingSessionManager extends SessionManager {
  _RecordingSessionManager([AuthService? authService])
    : super(authService: authService ?? _AuthenticatedAuthService());

  final List<int> expiredGenerations = [];

  @override
  Future<SessionExpirationResult> handleSessionExpired(
    int sessionGeneration,
  ) async {
    expiredGenerations.add(sessionGeneration);
    return const SessionExpirationResult(
      sessionWasCurrent: true,
      localCredentialsCleared: true,
    );
  }
}
