import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/login.dart';
import 'package:mobile/main.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/session_context.dart';

late MemoryTokenStorage storage;
late AuthService auth;
late NavigationSessionManager manager;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    AuthService.resetForTesting();
    FlutterSecureStorage.setMockInitialValues({});
    FinExSession.clear();
    storage = MemoryTokenStorage();
    auth = AuthService(storage: storage);
    final client = MockClient((_) async => _loginResponse());
    await _withClient(
      client,
      () => auth.login(
        username: 'first-user',
        password: 'pass',
        rememberMe: true,
      ),
    );
    manager = NavigationSessionManager(
      authService: auth,
      currentGeneration:
          (await auth.getAccessTokenSnapshot()).sessionGeneration,
    );
    FinExSession.setVerifiedSession(
      user: 'first-user',
      branch: '1',
      branchLabel: 'Branch 1',
    );
  });

  tearDown(() async {
    manager.generationCheckOverride = null;
    await manager.dispose();
    FinExSession.clear();
  });

  testWidgets('expiration from Employee Dashboard resets stack to Login', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    final observer = _PushObserver();
    await _pumpApp(tester, navigatorKey, observer);
    await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');

    _expireCurrentSession();
    await _pumpFrames(tester);

    expect(find.byType(LoginScreen), findsOneWidget);
    expect(find.byType(EmployeeDashboard), findsNothing);
    expect(navigatorKey.currentState!.canPop(), isFalse);
  });

  testWidgets('expiration from a nested screen removes the whole route stack', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    await _pumpApp(tester, navigatorKey);
    await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');
    await _push(
      tester,
      navigatorKey,
      const Scaffold(body: Text('nested protected screen')),
      '/nested',
    );

    _expireCurrentSession();
    await _pumpFrames(tester);

    expect(find.text('nested protected screen'), findsNothing);
    expect(find.byType(EmployeeDashboard), findsNothing);
    expect(find.byType(LoginScreen), findsOneWidget);
    expect(navigatorKey.currentState!.canPop(), isFalse);
  });

  testWidgets(
    'simultaneous expiration events for one generation navigate once',
    (tester) async {
      final navigatorKey = GlobalKey<NavigatorState>();
      final observer = _PushObserver();
      await _pumpApp(tester, navigatorKey, observer);
      await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');
      manager.emitExpired(manager.currentGeneration);
      manager.emitExpired(manager.currentGeneration);
      await _pumpFrames(tester);

      expect(
        observer.pushed
            .where((route) => route.settings.name == LoginScreen.routeName)
            .length,
        2,
      );
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(navigatorKey.currentState!.canPop(), isFalse);
    },
  );

  testWidgets('expiration from an old generation cannot dismiss a new Login', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    await _pumpApp(tester, navigatorKey);
    final oldGeneration = manager.currentGeneration;

    final client = MockClient(
      (_) async => _loginResponse(
        access: 'new-access',
        refresh: 'new-refresh',
        username: 'new-user',
      ),
    );
    await _withClient(
      client,
      () =>
          auth.login(username: 'new-user', password: 'pass', rememberMe: true),
    );
    manager.currentGeneration = oldGeneration + 1;
    FinExSession.setVerifiedSession(
      user: 'new-user',
      branch: '2',
      branchLabel: 'Branch 2',
    );
    await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');

    manager.emitExpired(oldGeneration);
    await _pumpFrames(tester);

    expect(find.byType(EmployeeDashboard), findsOneWidget);
    expect(FinExSession.username, 'new-user');
    expect(storage.values['access_token'], 'new-access');
  });

  testWidgets('generation changed while validating cancels navigation', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    await _pumpApp(tester, navigatorKey);
    await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');
    final oldGeneration = manager.currentGeneration;
    final generationCheck = Completer<bool>();
    manager.generationCheckOverride = generationCheck.future;

    manager.emitExpired(oldGeneration);
    await tester.pump();
    generationCheck.complete(true);
    manager.currentGeneration++;
    await _pumpFrames(tester);

    expect(find.byType(EmployeeDashboard), findsOneWidget);
    expect(find.byType(LoginScreen), findsNothing);
  });

  testWidgets('event while Login is already current does not add a route', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    final observer = _PushObserver();
    await _pumpApp(tester, navigatorKey, observer);
    manager.emitExpired(manager.currentGeneration);
    await _pumpFrames(tester);

    expect(observer.pushed, hasLength(1));
    expect(observer.pushed.single.settings.name, LoginScreen.routeName);
    expect(find.byType(LoginScreen), findsOneWidget);
    expect(navigatorKey.currentState!.canPop(), isFalse);
  });

  testWidgets(
    'manual Logout route is not followed by automatic duplicate navigation',
    (tester) async {
      final navigatorKey = GlobalKey<NavigatorState>();
      final observer = _PushObserver();
      await _pumpApp(tester, navigatorKey, observer);
      await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');
      final oldGeneration = manager.currentGeneration;

      final client = MockClient((request) async {
        print('CHECK 3: MockClient received request');
        expect(request.url.path, '/auth/logout');
        return _logoutResponse();
      });
      print('CHECK 1: before logout');

      final result = await _withClient(
        client,
        auth.logout,
      ).timeout(const Duration(seconds: 5));

      print('CHECK 2: logout completed');
      manager.currentGeneration++;
      FinExSession.clear();
      navigatorKey.currentState!.pushAndRemoveUntil<void>(
        MaterialPageRoute<void>(
          settings: const RouteSettings(name: LoginScreen.routeName),
          builder: (_) => const LoginScreen(),
        ),
        (_) => false,
      );
      manager.emitExpired(oldGeneration);
      await _pumpFrames(tester);

      expect(result.localCredentialsCleared, isTrue);
      expect(
        observer.pushed
            .where((route) => route.settings.name == LoginScreen.routeName)
            .length,
        2,
      );
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(navigatorKey.currentState!.canPop(), isFalse);
    },
  );

  testWidgets(
    'Refresh and queued Login finish without deadlock or stale navigation',
    (tester) async {
      final navigatorKey = GlobalKey<NavigatorState>();
      final observer = _PushObserver();
      await _pumpApp(tester, navigatorKey, observer);
      await _push(tester, navigatorKey, const EmployeeDashboard(), '/employee');
      final oldGeneration = manager.currentGeneration;
      final refreshStarted = Completer<void>();
      final finishRefresh = Completer<http.Response>();
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          refreshStarted.complete();
          return finishRefresh.future;
        }
        if (request.url.path == '/auth/login') {
          return _loginResponse(
            access: 'login-after-refresh-access',
            refresh: 'login-after-refresh-token',
            username: 'new-user',
          );
        }
        return http.Response('expired access token', 401);
      });
      final api = ApiClient(
        authService: auth,
        sessionManager: manager,
        client: client,
      );

      final request = _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/protected')),
      );
      await refreshStarted.future;
      final login = _withClient(
        client,
        () => auth.login(
          username: 'new-user',
          password: 'pass',
          rememberMe: true,
        ),
      );
      finishRefresh.complete(http.Response('expired refresh token', 401));

      await expectLater(
        request,
        throwsA(isA<SessionExpired>()),
      ).timeout(const Duration(seconds: 2));
      await login.timeout(const Duration(seconds: 2));
      FinExSession.setVerifiedSession(
        user: 'new-user',
        branch: '2',
        branchLabel: 'Branch 2',
      );
      await _pumpFrames(tester);

      expect(manager.currentGeneration, oldGeneration + 1);
      expect(observer.pushed.last.settings.name, '/employee');
      expect(find.byType(EmployeeDashboard), findsOneWidget);
      expect(storage.values['access_token'], 'login-after-refresh-access');
    },
  );

  testWidgets('expiration from Manager Dashboard resets stack to Login', (
    tester,
  ) async {
    final navigatorKey = GlobalKey<NavigatorState>();
    final observer = _PushObserver();
    await _pumpApp(tester, navigatorKey, observer);
    await _push(tester, navigatorKey, const ManagerDashboard(), '/manager');
    _expireCurrentSession();
    await _pumpFrames(tester);

    expect(find.byType(LoginScreen), findsOneWidget);
    expect(find.byType(ManagerDashboard), findsNothing);
    expect(navigatorKey.currentState!.canPop(), isFalse);
    expect(observer.pushed.last.settings.name, LoginScreen.routeName);
  });
}

Future<void> _pumpApp(
  WidgetTester tester,
  GlobalKey<NavigatorState> navigatorKey, [
  _PushObserver? observer,
]) async {
  // These tests cover in-session navigation; startup restoration is covered
  // separately and must not issue a real refresh request here.
  storage.values.remove('refresh_token');
  await tester.pumpWidget(
    FinExApp(
      sessionManager: manager,
      navigatorKey: navigatorKey,
      extraNavigatorObservers: [?observer],
    ),
  );
  await _pumpFrames(tester);
}

Future<void> _push(
  WidgetTester tester,
  GlobalKey<NavigatorState> navigatorKey,
  Widget child,
  String routeName,
) async {
  navigatorKey.currentState!.push<void>(
    MaterialPageRoute<void>(
      settings: RouteSettings(name: routeName),
      builder: (_) => child,
    ),
  );
  await _pumpFrames(tester);
}

void _expireCurrentSession() {
  storage.values.clear();
  FinExSession.clear();
  manager.emitExpired(manager.currentGeneration);
}

Future<void> _pumpFrames(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
  await tester.pump();
  // Manager Dashboard can keep an indeterminate progress indicator alive;
  // fixed pumps let route transitions finish without waiting for all tickers.
  await tester.pump(const Duration(milliseconds: 500));
}

Future<T> _withClient<T>(http.Client client, Future<T> Function() body) =>
    http.runWithClient(body, () => client);

http.Response _loginResponse({
  String access = 'old-access',
  String refresh = 'old-refresh',
  String username = 'first-user',
}) => http.Response(
  jsonEncode({
    'access_token': access,
    'refresh_token': refresh,
    'user': {'username': username, 'role': 'employee', 'branch_id': 1},
  }),
  200,
);

http.Response _logoutResponse() =>
    http.Response(jsonEncode({'message': 'Logged out successfully'}), 200);

class _PushObserver extends NavigatorObserver {
  final List<Route<dynamic>> pushed = [];

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    pushed.add(route);
    super.didPush(route, previousRoute);
  }
}

class NavigationSessionManager extends SessionManager {
  NavigationSessionManager({
    required super.authService,
    required this.currentGeneration,
  });

  final StreamController<SessionExpiredEvent> _navigationEvents =
      StreamController<SessionExpiredEvent>.broadcast(sync: true);
  int currentGeneration;
  Future<bool>? generationCheckOverride;

  @override
  Stream<SessionExpiredEvent> get sessionExpiredEvents =>
      _navigationEvents.stream;

  @override
  Future<bool> isCurrentSessionGeneration(int sessionGeneration) =>
      generationCheckOverride ??
      Future.value(currentGeneration == sessionGeneration);

  @override
  bool isCurrentSessionGenerationNow(int sessionGeneration) =>
      currentGeneration == sessionGeneration;

  void emitExpired(int sessionGeneration) {
    _navigationEvents.add(
      SessionExpiredEvent(
        sessionGeneration: sessionGeneration,
        localCredentialsCleared: true,
      ),
    );
  }

  @override
  Future<void> dispose() async {
    await _navigationEvents.close();
    await super.dispose();
  }
}

class MemoryTokenStorage implements AuthTokenStorage {
  final Map<String, String> values = {};

  @override
  Future<String?> read(String key) async {
    print('STORAGE READ: started - $key');
    final value = values[key];
    print('STORAGE READ: completed - $key - ${value != null}');
    return value;
  }

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    values.remove(key);
  }
}
