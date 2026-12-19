import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/session_context.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _MemoryTokenStorage storage;
  late AuthService auth;
  late SessionManager manager;
  late List<SessionExpiredEvent> events;
  late StreamSubscription<SessionExpiredEvent> eventSubscription;

  setUp(() async {
    FinExSession.clear();
    storage = _MemoryTokenStorage();
    auth = AuthService(storage: storage);
    manager = SessionManager(authService: auth);
    events = [];
    eventSubscription = manager.sessionExpiredEvents.listen(events.add);

    final client = MockClient((request) async {
      expect(request.url.path, '/auth/login');
      return _loginResponse();
    });
    await _withClient(
      client,
      () => auth.login(
        username: 'first-user',
        password: 'pass',
        rememberMe: true,
      ),
    );
    FinExSession.setVerifiedSession(
      user: 'first-user',
      branch: '1',
      branchLabel: 'Branch 1',
    );
  });

  tearDown(() async {
    await eventSubscription.cancel();
    await manager.dispose();
    FinExSession.clear();
  });

  test('Refresh 401 clears both states and emits a confirmed event', () async {
    final generation = (await auth.getAccessTokenSnapshot()).sessionGeneration;
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        return http.Response('invalid refresh token', 401);
      }
      return http.Response('expired access token', 401);
    });
    final api = ApiClient(
      authService: auth,
      sessionManager: manager,
      client: client,
    );

    await expectLater(
      _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/private')),
      ),
      throwsA(isA<SessionExpired>()),
    );

    expect(events, hasLength(1));
    expect(events.single.sessionGeneration, generation);
    expect(events.single.localCredentialsCleared, isTrue);
    expect((await auth.getAccessTokenSnapshot()).sessionGeneration, generation);
    expect(storage.values, isEmpty);
    expect(FinExSession.username, isNull);
    expect(FinExSession.isManager, isFalse);
  });

  test(
    'duplicate events for one generation share cleanup and emit once',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      final firstDeleteStarted = Completer<void>();
      final finishDelete = Completer<void>();
      storage.pauseDeleteKey = 'access_token';
      storage.deleteStarted = firstDeleteStarted;
      storage.finishDelete = finishDelete;

      final first = manager.handleSessionExpired(generation);
      await firstDeleteStarted.future;
      final second = manager.handleSessionExpired(generation);
      finishDelete.complete();

      final results = await Future.wait([first, second]);
      final duplicateAfterCompletion = await manager.handleSessionExpired(
        generation,
      );

      expect(identical(results[0], results[1]), isTrue);
      expect(identical(results[0], duplicateAfterCompletion), isTrue);
      expect(storage.deleteCalls, 2);
      expect(events, hasLength(1));
    },
  );

  test(
    'stale expiration after a successful Login leaves new session intact',
    () async {
      final expiredGeneration =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      final client = MockClient((request) async {
        expect(request.url.path, '/auth/login');
        return _loginResponse(
          access: 'new-access',
          refresh: 'new-refresh',
          username: 'new-user',
        );
      });
      await _withClient(
        client,
        () => auth.login(
          username: 'new-user',
          password: 'pass',
          rememberMe: true,
        ),
      );
      FinExSession.setVerifiedSession(
        user: 'new-user',
        branch: '2',
        branchLabel: 'Branch 2',
      );

      final result = await manager.handleSessionExpired(expiredGeneration);

      expect(result.sessionWasCurrent, isFalse);
      expect(result.event, isNull);
      expect(events, isEmpty);
      expect(storage.values['access_token'], 'new-access');
      expect(storage.values['refresh_token'], 'new-refresh');
      expect(FinExSession.username, 'new-user');
    },
  );

  test(
    'failed Access Token delete is reported while Refresh delete is tried',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      storage.failDeleteKeys.add('access_token');

      final result = await manager.handleSessionExpired(generation);

      expect(result.sessionWasCurrent, isTrue);
      expect(result.localCredentialsCleared, isFalse);
      expect(result.event?.localCredentialsCleared, isFalse);
      expect(storage.values['access_token'], 'old-access');
      expect(storage.values.containsKey('refresh_token'), isFalse);
      expect(FinExSession.username, isNull);
      expect(events, hasLength(1));
    },
  );

  test(
    'failed Refresh Token delete is reported while Access delete succeeds',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      storage.failDeleteKeys.add('refresh_token');

      final result = await manager.handleSessionExpired(generation);

      expect(result.sessionWasCurrent, isTrue);
      expect(result.localCredentialsCleared, isFalse);
      expect(result.event?.localCredentialsCleared, isFalse);
      expect(storage.values.containsKey('access_token'), isFalse);
      expect(storage.values['refresh_token'], 'old-refresh');
      expect(events, hasLength(1));
    },
  );

  test(
    'network failure does not emit expiration or clear local state',
    () async {
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          throw http.ClientException('offline during refresh');
        }
        return http.Response('expired access token', 401);
      });
      final api = ApiClient(
        authService: auth,
        sessionManager: manager,
        client: client,
      );

      await expectLater(
        _withClient(
          client,
          () => api.get(Uri.parse('https://example.test/offline-refresh')),
        ),
        throwsA(isA<NetworkError>()),
      );

      _expectUnaffectedSession(storage, events);
    },
  );

  test('timeout does not emit expiration or clear local state', () async {
    final timeoutAuth = AuthService(
      storage: storage,
      refreshTimeout: const Duration(milliseconds: 1),
    );
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        return Completer<http.Response>().future;
      }
      return http.Response('expired access token', 401);
    });
    final api = ApiClient(
      authService: timeoutAuth,
      sessionManager: manager,
      client: client,
    );

    await expectLater(
      _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/refresh-timeout')),
      ),
      throwsA(isA<TimeoutError>()),
    );

    _expectUnaffectedSession(storage, events);
  });

  test(
    'Refresh HTTP 500 does not emit expiration or clear local state',
    () async {
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          return http.Response('server error', 500);
        }
        return http.Response('expired access token', 401);
      });
      final api = ApiClient(
        authService: auth,
        sessionManager: manager,
        client: client,
      );

      await expectLater(
        _withClient(
          client,
          () => api.get(Uri.parse('https://example.test/server-error')),
        ),
        throwsA(isA<RefreshHttpException>()),
      );

      _expectUnaffectedSession(storage, events);
    },
  );

  test('business 403 does not emit expiration or clear local state', () async {
    final client = MockClient((_) async => http.Response('forbidden', 403));
    final api = ApiClient(
      authService: auth,
      sessionManager: manager,
      client: client,
    );

    await expectLater(
      _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/forbidden')),
      ),
      throwsA(isA<Forbidden>()),
    );

    _expectUnaffectedSession(storage, events);
  });

  test(
    'manual Logout racing expiration does not cause duplicate events',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      final firstDeleteStarted = Completer<void>();
      final finishDelete = Completer<void>();
      storage.pauseDeleteKey = 'access_token';
      storage.deleteStarted = firstDeleteStarted;
      storage.finishDelete = finishDelete;

      final expiration = manager.handleSessionExpired(generation);
      await firstDeleteStarted.future;
      final client = MockClient((request) async {
        expect(request.url.path, '/auth/logout');
        return _logoutResponse();
      });
      final logout = _withClient(client, auth.logout);
      finishDelete.complete();

      final expirationResult = await expiration;
      final logoutResult = await logout;

      expect(expirationResult.sessionWasCurrent, isTrue);
      expect(logoutResult.localCredentialsCleared, isTrue);
      expect(events, hasLength(1));
      expect(storage.values, isEmpty);
    },
  );

  test(
    'Logout started first makes a later old expiration event stale',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      final client = MockClient((request) async {
        expect(request.url.path, '/auth/logout');
        return _logoutResponse();
      });
      final logout = _withClient(client, auth.logout);

      final expiration = await manager.handleSessionExpired(generation);
      final logoutResult = await logout;

      expect(expiration.sessionWasCurrent, isFalse);
      expect(expiration.event, isNull);
      expect(logoutResult.localCredentialsCleared, isTrue);
      expect(events, isEmpty);
      expect(storage.values, isEmpty);
    },
  );

  test(
    'concurrent confirmed expirations never deadlock or duplicate event',
    () async {
      final generation =
          (await auth.getAccessTokenSnapshot()).sessionGeneration;
      final first = manager.handleSessionExpired(generation);
      final second = manager.handleSessionExpired(generation);

      final results = await Future.wait([first, second])
          .timeout(const Duration(seconds: 2));

      expect(results.every((result) => result.sessionWasCurrent), isTrue);
      expect(events, hasLength(1));
      expect(storage.values, isEmpty);
    },
  );
}

void _expectUnaffectedSession(
  _MemoryTokenStorage storage,
  List<SessionExpiredEvent> events,
) {
  expect(events, isEmpty);
  expect(storage.values['access_token'], 'old-access');
  expect(storage.values['refresh_token'], 'old-refresh');
  expect(FinExSession.username, 'first-user');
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

class _MemoryTokenStorage implements AuthTokenStorage {
  final Map<String, String> values = {};
  final Set<String> failDeleteKeys = {};
  final Map<String, int> deleteCallsByKey = {};
  String? pauseDeleteKey;
  Completer<void>? deleteStarted;
  Completer<void>? finishDelete;

  int get deleteCalls => deleteCallsByKey.values.fold(0, (a, b) => a + b);

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    deleteCallsByKey.update(key, (count) => count + 1, ifAbsent: () => 1);
    if (key == pauseDeleteKey) {
      pauseDeleteKey = null;
      deleteStarted?.complete();
      await finishDelete!.future;
    }
    if (failDeleteKeys.contains(key)) {
      throw StateError('Injected storage delete failure');
    }
    values.remove(key);
  }
}
