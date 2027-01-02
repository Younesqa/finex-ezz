import 'dart:async';

import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'attendance_qr_display_screen.dart';
import 'dashboards/manager_dashboard.dart';
import 'dashboards/employee_dashboard.dart';
import 'change_password_screen.dart';
import 'login.dart';
import 'session_context.dart';
import 'services/api_config.dart';
import 'services/attendance_display.dart';
import 'services/auth_service.dart';
import 'services/session_manager.dart';

Future<void> main() async {
  ApiConfig.validateForProduction();
  WidgetsFlutterBinding.ensureInitialized();
  await ThemeChoice.load();
  runApp(const FinExApp());
}

class FinExApp extends StatefulWidget {
  const FinExApp({
    super.key,
    this.sessionManager,
    this.displayStore = const DisplayCredentialStore(),
    this.navigatorKey,
    this.extraNavigatorObservers = const [],
  });

  final SessionManager? sessionManager;
  final DisplayCredentialStore displayStore;
  final GlobalKey<NavigatorState>? navigatorKey;
  final List<NavigatorObserver> extraNavigatorObservers;

  @override
  State<FinExApp> createState() => _FinExAppState();
}

class _FinExAppState extends State<FinExApp> {
  late final SessionManager _sessionManager =
      widget.sessionManager ?? SessionManager.instance;
  late final GlobalKey<NavigatorState> _navigatorKey =
      widget.navigatorKey ?? GlobalKey<NavigatorState>();
  final _routeObserver = _CurrentRouteObserver();
  final Set<int> _handlingGenerations = {};
  final Set<int> _navigatedGenerations = {};
  late final StreamSubscription<SessionExpiredEvent> _expirationSubscription;
  _BootstrapState _bootstrapState = _BootstrapState.loading;
  String? _bootstrapError;
  Future<void>? _bootstrapTask;

  @override
  void initState() {
    super.initState();
    _expirationSubscription = _sessionManager.sessionExpiredEvents.listen(
      _onSessionExpired,
    );
    unawaited(_bootstrap());
  }

  Future<void> _bootstrap() {
    final activeTask = _bootstrapTask;
    if (activeTask != null) return activeTask;
    final task = _runBootstrap();
    _bootstrapTask = task;
    return task.whenComplete(() => _bootstrapTask = null);
  }

  Future<void> _runBootstrap() async {
    if (mounted) {
      setState(() {
        _bootstrapState = _BootstrapState.loading;
        _bootstrapError = null;
      });
    }

    try {
      final user = await _sessionManager.authService.restoreSession();
      if (!mounted) return;
      if (user == null) {
        FinExSession.clear();
        setState(() => _bootstrapState = _BootstrapState.login);
        // A branch screen shows the code again after a restart, without a user.
        // Going back leads to the sign-in screen.
        final display = await widget.displayStore.read();
        if (!mounted || display == null || !_routeObserver.isLoginCurrent) {
          return;
        }
        unawaited(
          _navigatorKey.currentState?.push<void>(
            MaterialPageRoute<void>(
              builder: (_) =>
                  AttendanceQrDisplayScreen(store: widget.displayStore),
            ),
          ),
        );
        return;
      }

      _setVerifiedSession(user);
      final mustChangePassword = user['must_change_password'] == true;
      setState(() {
        _bootstrapState = _BootstrapState.dashboard;
      });
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _navigatorKey.currentState?.pushReplacement<void, void>(
          MaterialPageRoute<void>(
            settings: RouteSettings(
              name: mustChangePassword
                  ? ChangePasswordScreen.routeName
                  : '/dashboard',
            ),
            builder: (_) => mustChangePassword
                ? const ChangePasswordScreen()
                : FinExSession.isManager
                ? const ManagerDashboard()
                : const EmployeeDashboard(),
          ),
        );
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _bootstrapError = error is TimeoutException
            ? 'Connection timed out. Check your internet and retry.'
            : 'Could not restore your session. Check your connection and retry.';
        _bootstrapState = _BootstrapState.retry;
      });
    }
  }

  void _setVerifiedSession(Map<String, dynamic> user) {
    final verified = AuthService.validateUserProfile(user);
    final branchId = verified['branch_id'].toString();
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: verified['username'] as String,
      branch: branchId,
      // FinExSession requires a label; use only the backend-provided ID.
      branchLabel: branchId,
      manager: verified['role'] == 'manager',
      grants: Map<String, bool>.fromEntries(
        verified.entries
            .where(
              (entry) =>
                  entry.key.startsWith('can_') && entry.value is bool,
            )
            .map((entry) => MapEntry(entry.key.substring(4), entry.value as bool)),
      ),
    );
  }

  void _onSessionExpired(SessionExpiredEvent event) {
    final generation = event.sessionGeneration;
    if (_navigatedGenerations.contains(generation) ||
        !_handlingGenerations.add(generation)) {
      return;
    }
    unawaited(_navigateForExpiration(event));
  }

  Future<void> _navigateForExpiration(SessionExpiredEvent event) async {
    final generation = event.sessionGeneration;
    try {
      if (!mounted || _routeObserver.isLoginCurrent) return;

      final isCurrent = await _sessionManager.isCurrentSessionGeneration(
        generation,
      );
      if (!mounted ||
          !isCurrent ||
          !_sessionManager.isCurrentSessionGenerationNow(generation) ||
          _routeObserver.isLoginCurrent) {
        return;
      }

      final navigator = _navigatorKey.currentState;
      if (navigator == null || !_navigatedGenerations.add(generation)) return;

      navigator.pushAndRemoveUntil<void>(
        MaterialPageRoute<void>(
          settings: const RouteSettings(name: LoginScreen.routeName),
          builder: (_) => const LoginScreen(),
        ),
        (_) => false,
      );
    } finally {
      _handlingGenerations.remove(generation);
    }
  }

  @override
  void dispose() {
    _expirationSubscription.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder(
      valueListenable: ThemeChoice.mode,
      builder: (context, themeMode, _) => MaterialApp(
        navigatorKey: _navigatorKey,
        navigatorObservers: [_routeObserver, ...widget.extraNavigatorObservers],
        title: 'FinEx',
        debugShowCheckedModeBanner: false,
        theme: AppTheme.light,
        darkTheme: AppTheme.dark,
        themeMode: themeMode,
        initialRoute: LoginScreen.routeName,
        routes: {LoginScreen.routeName: (_) => _bootstrapScreen()},
      ),
    );
  }

  Widget _bootstrapScreen() => switch (_bootstrapState) {
    _BootstrapState.loading => const _BootstrapLoadingScreen(),
    _BootstrapState.retry => _BootstrapRetryScreen(
      message: _bootstrapError ?? 'Could not restore your session.',
      onRetry: () => unawaited(_bootstrap()),
    ),
    _BootstrapState.login => const LoginScreen(),
    _BootstrapState.dashboard => const _BootstrapLoadingScreen(),
  };
}

enum _BootstrapState { loading, retry, login, dashboard }

class _BootstrapLoadingScreen extends StatelessWidget {
  const _BootstrapLoadingScreen();

  @override
  Widget build(BuildContext context) =>
      const Scaffold(body: Center(child: CircularProgressIndicator()));
}

class _BootstrapRetryScreen extends StatelessWidget {
  const _BootstrapRetryScreen({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: 16),
            ElevatedButton(onPressed: onRetry, child: const Text('Retry')),
          ],
        ),
      ),
    ),
  );
}

class _CurrentRouteObserver extends NavigatorObserver {
  Route<dynamic>? _currentRoute;

  bool get isLoginCurrent =>
      _currentRoute?.settings.name == LoginScreen.routeName;

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    _currentRoute = route;
    super.didPush(route, previousRoute);
  }

  @override
  void didPop(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (identical(_currentRoute, route)) _currentRoute = previousRoute;
    super.didPop(route, previousRoute);
  }

  @override
  void didRemove(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (identical(_currentRoute, route)) _currentRoute = previousRoute;
    super.didRemove(route, previousRoute);
  }

  @override
  void didReplace({Route<dynamic>? newRoute, Route<dynamic>? oldRoute}) {
    if (identical(_currentRoute, oldRoute) || _currentRoute == null) {
      _currentRoute = newRoute;
    }
    super.didReplace(newRoute: newRoute, oldRoute: oldRoute);
  }
}
