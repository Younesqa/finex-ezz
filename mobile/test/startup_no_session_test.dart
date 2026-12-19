import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/login.dart';
import 'package:mobile/main.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('startup without saved session displays unchecked login', (
    tester,
  ) async {
    final manager = SessionManager(
      authService: AuthService(storage: MemoryTokenStorage()),
    );
    await tester.pumpWidget(FinExApp(sessionManager: manager));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(LoginScreen), findsOneWidget);
    expect(tester.widget<Checkbox>(find.byType(Checkbox)).value, isFalse);
    await tester.pumpWidget(const SizedBox());
    await manager.dispose();
  });
}

class MemoryTokenStorage implements AuthTokenStorage {
  @override
  Future<String?> read(String key) async => null;

  @override
  Future<void> write(String key, String value) async {}

  @override
  Future<void> delete(String key) async {}
}
