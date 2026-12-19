import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/change_password_screen.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';

void main() {
  testWidgets('submits a JSON object and advances only on success', (
    tester,
  ) async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/auth/change-password');
      expect(request.headers['content-type'], 'application/json');
      expect(jsonDecode(request.body), {
        'current_password': 'TemporaryPassword123!',
        'new_password': 'NewEmployeePassword123!',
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

  testWidgets('shows the backend invalid-body validation reason', (
    tester,
  ) async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/auth/change-password');
      expect(request.headers['content-type'], 'application/json');
      expect(jsonDecode(request.body), {
        'current_password': 'TemporaryPassword123!',
        'new_password': 'NewEmployeePassword123!',
      });
      return http.Response(
        jsonEncode({
          'detail': [
            {
              'loc': ['body'],
              'type': 'model_attributes_type',
              'msg': 'Input should be a valid dictionary or object to extract fields from',
            },
          ],
        }),
        422,
      );
    });

    await tester.pumpWidget(_screen(client));
    await _fillAndSubmit(tester);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(
      find.text(
        'بيانات تغيير كلمة المرور غير صالحة: '
        'Input should be a valid dictionary or object to extract fields from',
      ),
      findsOneWidget,
    );
    expect(find.byType(ChangePasswordScreen), findsOneWidget);
    expect(find.byType(EmployeeDashboard), findsNothing);
  });
}

Widget _screen(http.Client client) => MaterialApp(
  home: ChangePasswordScreen(
    apiClient: ApiClient(
      authService: _AuthenticatedAuthService(),
      client: client,
    ),
  ),
);

Future<void> _fillAndSubmit(WidgetTester tester) async {
  await tester.enterText(
    find.byType(TextFormField).at(0),
    'TemporaryPassword123!',
  );
  await tester.enterText(
    find.byType(TextFormField).at(1),
    'NewEmployeePassword123!',
  );
  await tester.enterText(
    find.byType(TextFormField).at(2),
    'NewEmployeePassword123!',
  );
  await tester.tap(find.text('حفظ كلمة المرور'));
}

class _AuthenticatedAuthService extends AuthService {
  @override
  Future<AuthTokenSnapshot> getAccessTokenSnapshot() async =>
      const AuthTokenSnapshot(
        accessToken: 'test-access-token',
        sessionGeneration: 1,
      );
}
