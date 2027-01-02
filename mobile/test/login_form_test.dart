import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/change_password_screen.dart';
import 'package:mobile/login.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/session_context.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    AuthService.resetForTesting();
    FinExSession.clear();
    SharedPreferences.setMockInitialValues({});
  });

  testWidgets('requires username and password before making a request', (
    tester,
  ) async {
    var requests = 0;
    final client = MockClient((_) async {
      requests++;
      return http.Response('unexpected request', 500);
    });

    await http.runWithClient(() async {
      await tester.pumpWidget(const MaterialApp(home: LoginScreen()));
      await tester.tap(find.text('تسجيل الدخول'));
      await tester.pump();

      expect(find.text('يرجى إدخال اسم المستخدم'), findsOneWidget);
      expect(find.text('يرجى إدخال كلمة المرور'), findsOneWidget);
    }, () => client);

    expect(requests, 0);
  });

  testWidgets('authenticates with backend and applies Remember Me', (
    tester,
  ) async {
    final authService = _FakeAuthService(
      user: {'username': 'employee1', 'role': 'employee', 'branch_id': 4},
    );

    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.enterText(find.byType(TextFormField).at(0), 'employee1');
    await tester.enterText(find.byType(TextFormField).at(1), 'secret');
    await tester.tap(find.byType(Checkbox));
    await tester.tap(find.text('تسجيل الدخول'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(authService.username, 'employee1');
    expect(authService.password, 'secret');
    expect(authService.rememberMe, isTrue);
    expect(find.byType(EmployeeDashboard), findsOneWidget);
    expect(FinExSession.username, 'employee1');
    expect(FinExSession.branchId, '4');
    expect(FinExSession.isManager, isFalse);
  });

  testWidgets('shows backend authentication errors without entering app', (
    tester,
  ) async {
    final authService = _FakeAuthService(
      error: Exception('Invalid username or password'),
    );

    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.enterText(find.byType(TextFormField).at(0), 'employee1');
    await tester.enterText(find.byType(TextFormField).at(1), 'wrong');
    await tester.tap(find.text('تسجيل الدخول'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('اسم المستخدم أو كلمة المرور غير صحيحة'), findsOneWidget);
    expect(find.byType(EmployeeDashboard), findsNothing);
  });

  testWidgets('routes a backend manager profile to the manager dashboard', (
    tester,
  ) async {
    final authService = _FakeAuthService(
      user: {'username': 'manager1', 'role': 'manager', 'branch_id': 2},
    );

    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.enterText(find.byType(TextFormField).at(0), 'manager1');
    await tester.enterText(find.byType(TextFormField).at(1), 'secret');
    await tester.tap(find.text('تسجيل الدخول'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(ManagerDashboard), findsOneWidget);
    expect(FinExSession.username, 'manager1');
    expect(FinExSession.branchId, '2');
    expect(FinExSession.isManager, isTrue);
  });

  testWidgets('forces a reset account to change password before dashboard', (
    tester,
  ) async {
    final authService = _FakeAuthService(
      user: {
        'username': 'employee1',
        'role': 'employee',
        'branch_id': 4,
        'must_change_password': true,
      },
    );

    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.enterText(find.byType(TextFormField).at(0), 'employee1');
    await tester.enterText(find.byType(TextFormField).at(1), 'temporary');
    await tester.tap(find.text('تسجيل الدخول'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(ChangePasswordScreen), findsOneWidget);
    expect(find.byType(EmployeeDashboard), findsNothing);
  });

  testWidgets('forgot-password dialog submits username to auth service', (
    tester,
  ) async {
    final authService = _FakeAuthService();

    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.tap(find.text('نسيت كلمة المرور؟'));
    await tester.pump();
    await tester.enterText(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextField),
      ),
      'employee1',
    );
    await tester.tap(find.text('إرسال الطلب'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(authService.resetUsername, 'employee1');
    expect(
      find.text(
        'إذا كان الحساب موجوداً ونشطاً، فسيصل الطلب إلى مدير الفرع. لن نكشف حالة الحساب هنا.',
      ),
      findsOneWidget,
    );
    expect(find.text(_managerHint), findsOneWidget);
  });

  testWidgets('the forgot-password dialog asks again after a failure', (
    tester,
  ) async {
    final authService = _FakeAuthService(error: Exception('no connection'));
    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: authService)),
    );
    await tester.tap(find.text('نسيت كلمة المرور؟'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('إرسال الطلب'));
    await tester.pump();
    expect(find.text('يرجى إدخال اسم المستخدم.'), findsOneWidget);
    expect(authService.resetUsername, isNull);

    final name = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.byType(TextField),
    );
    await tester.enterText(name, ' employee1 ');
    await tester.tap(find.text('إرسال الطلب'));
    await tester.pump();
    await tester.pump();
    expect(authService.resetUsername, 'employee1');
    expect(find.textContaining('تعذر إرسال الطلب'), findsOneWidget);
    expect(find.text('يرجى إدخال اسم المستخدم.'), findsNothing);
    expect(name, findsOneWidget);
    expect(find.text('إرسال الطلب'), findsOneWidget);

    await tester.tap(find.text('إغلاق'));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('the forgot-password dialog tells managers whom to contact, on a '
      'low screen with the keyboard open', (tester) async {
    tester.view
      ..physicalSize = const Size(480, 640)
      ..devicePixelRatio = 1
      ..viewInsets = const FakeViewPadding(bottom: 280);
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(home: LoginScreen(authService: _FakeAuthService())),
    );
    await tester.ensureVisible(find.text('نسيت كلمة المرور؟'));
    await tester.tap(find.text('نسيت كلمة المرور؟'));
    await tester.pumpAndSettle();
    // Before a name is sent, and whoever asks.
    expect(find.text(_managerHint), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}

const _managerHint = 'إذا كنت مدير فرع، فتواصل مع مالك النظام.';

class _FakeAuthService extends AuthService {
  _FakeAuthService({this.user, this.error})
    : super(storage: _MemoryTokenStorage());

  final Map<String, dynamic>? user;
  final Exception? error;
  String? username;
  String? password;
  String? resetUsername;
  bool? rememberMe;

  @override
  Future<Map<String, dynamic>> login({
    required String username,
    required String password,
    bool rememberMe = false,
  }) async {
    this.username = username;
    this.password = password;
    this.rememberMe = rememberMe;
    if (error != null) throw error!;
    return user!;
  }

  @override
  Future<void> requestPasswordReset({required String username}) async {
    resetUsername = username;
    if (error != null) throw error!;
  }
}

class _MemoryTokenStorage implements AuthTokenStorage {
  @override
  Future<String?> read(String key) async => null;

  @override
  Future<void> write(String key, String value) async {}

  @override
  Future<void> delete(String key) async {}
}
