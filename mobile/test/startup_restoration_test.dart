import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/main.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/session_context.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  tearDown(() {
    AuthService.resetForTesting();
    FinExSession.clear();
  });

  testWidgets('startup routes restored manager to its dashboard', (
    tester,
  ) async {
    final storage = MemoryTokenStorage()..values['refresh_token'] = 'saved';
    final manager = SessionManager(authService: AuthService(storage: storage));
    final client = MockClient(
      (request) async => request.url.path == '/auth/refresh'
          ? _refreshResponse()
          : _profileResponse(role: 'manager'),
    );

    await http.runWithClient(() async {
      await tester.pumpWidget(FinExApp(sessionManager: manager));
      await _pumpBootstrapFrames(tester);
    }, () => client);

    expect(find.byType(ManagerDashboard), findsOneWidget);
    expect(FinExSession.username, 'manager1');
    expect(FinExSession.branchId, '4');
    await tester.pumpWidget(const SizedBox());
    await manager.dispose();
    FinExSession.clear();
  });
}

Future<void> _pumpBootstrapFrames(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
}

http.Response _refreshResponse() => http.Response(
  jsonEncode({'access_token': 'restored-access', 'refresh_token': 'rotated'}),
  200,
);

http.Response _profileResponse({required String role}) => http.Response(
  jsonEncode({
    'user_id': 12,
    'username': role == 'manager' ? 'manager1' : 'employee1',
    'role': role,
    'branch_id': 4,
  }),
  200,
);

class MemoryTokenStorage implements AuthTokenStorage {
  final Map<String, String> values = {};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    values.remove(key);
  }
}
