import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/auth_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _MemoryTokenStorage storage;

  setUp(() async {
    storage = _MemoryTokenStorage();

    await _withClient(
      (request) async {
        expect(request.url.path, '/auth/login');
        return _loginResponse('initial-access', 'initial-refresh');
      },
      () =>
          _service(storage)
              .login(username: 'test-user', password: 'pass', rememberMe: true),
    );
  });

  test('logout waits for refresh and sends the rotated token', () async {
    final refreshStarted = Completer<void>();
    final finishRefresh = Completer<http.Response>();
    var logoutToken = '';
    var logoutRequests = 0;

    await _withClient(
      (request) async {
        if (request.url.path == '/auth/refresh') {
          refreshStarted.complete();
          return finishRefresh.future;
        }
        if (request.url.path == '/auth/logout') {
          logoutRequests++;
          logoutToken = jsonDecode(request.body)['refresh_token'] as String;
          return _logoutResponse();
        }
        throw StateError('Unexpected request: ${request.url.path}');
      },
      () async {
        final refresh = _service(storage).refreshAccessToken();
        await refreshStarted.future;
        final logout = _service(storage).logout();

        await Future<void>.delayed(Duration.zero);
        expect(logoutRequests, 0);

        finishRefresh.complete(_refreshResponse());
        expect(await refresh, isTrue);

        final result = await logout;
        expect(logoutToken, 'rotated-refresh');
        expect(result.serverAcknowledged, isTrue);
        expect(result.localCredentialsCleared, isTrue);
        expect(await _service(storage).getAccessToken(), isNull);
        expect(await _service(storage).getRefreshToken(), isNull);
      },
    );
  });

  test('refresh started after logout is rejected', () async {
    final logoutStarted = Completer<void>();
    final finishLogout = Completer<http.Response>();
    var refreshRequests = 0;

    await _withClient(
      (request) async {
        if (request.url.path == '/auth/logout') {
          logoutStarted.complete();
          return finishLogout.future;
        }
        if (request.url.path == '/auth/refresh') {
          refreshRequests++;
          return _refreshResponse();
        }
        throw StateError('Unexpected request: ${request.url.path}');
      },
      () async {
        final logout = _service(storage).logout();
        await logoutStarted.future;

        final refresh = _service(storage).refreshAccessToken();
        await Future<void>.delayed(Duration.zero);
        expect(refreshRequests, 0);

        finishLogout.complete(_logoutResponse());
        expect((await logout).serverAcknowledged, isTrue);
        expect(await refresh, isFalse);
        expect(await _service(storage).getAccessToken(), isNull);
        expect(await _service(storage).getRefreshToken(), isNull);
      },
    );
  });

  test(
    'login started before logout writes first, then logout clears it',
    () async {
      final loginStarted = Completer<void>();
      final finishLogin = Completer<http.Response>();
      var logoutToken = '';

      await _withClient(
        (request) async {
          if (request.url.path == '/auth/login') {
            loginStarted.complete();
            return finishLogin.future;
          }
          if (request.url.path == '/auth/logout') {
            logoutToken = jsonDecode(request.body)['refresh_token'] as String;
            return _logoutResponse();
          }
          throw StateError('Unexpected request: ${request.url.path}');
        },
        () async {
          final login = _service(storage)
              .login(username: 'new', password: 'pass', rememberMe: true);
          await loginStarted.future;
          final logout = _service(storage).logout();

          finishLogin.complete(_loginResponse('new-access', 'new-refresh'));
          await login;
          final result = await logout;

          expect(logoutToken, 'new-refresh');
          expect(result.localCredentialsCleared, isTrue);
          expect(await _service(storage).getAccessToken(), isNull);
          expect(await _service(storage).getRefreshToken(), isNull);
        },
      );
    },
  );

  test('login started during logout runs after logout completes', () async {
    final logoutStarted = Completer<void>();
    final finishLogout = Completer<http.Response>();
    var loginRequests = 0;

    await _withClient(
      (request) async {
        if (request.url.path == '/auth/logout') {
          logoutStarted.complete();
          return finishLogout.future;
        }
        if (request.url.path == '/auth/login') {
          loginRequests++;
          return _loginResponse('post-logout-access', 'post-logout-refresh');
        }
        throw StateError('Unexpected request: ${request.url.path}');
      },
      () async {
        final logout = _service(storage).logout();
        await logoutStarted.future;
        final login = _service(storage)
            .login(username: 'new', password: 'pass', rememberMe: true);
        await Future<void>.delayed(Duration.zero);
        expect(loginRequests, 0);

        finishLogout.complete(_logoutResponse());
        await logout;
        await login;

        expect(loginRequests, 1);
        expect(await _service(storage).getAccessToken(), 'post-logout-access');
        expect(
          await _service(storage).getRefreshToken(),
          'post-logout-refresh',
        );
      },
    );
  });

  test('login then refresh uses the token written by login', () async {
    final loginStarted = Completer<void>();
    final finishLogin = Completer<http.Response>();
    var refreshToken = '';

    await _withClient(
      (request) async {
        if (request.url.path == '/auth/login') {
          loginStarted.complete();
          return finishLogin.future;
        }
        if (request.url.path == '/auth/refresh') {
          refreshToken = jsonDecode(request.body)['refresh_token'] as String;
          return _refreshResponse();
        }
        throw StateError('Unexpected request: ${request.url.path}');
      },
      () async {
        final login = _service(storage)
            .login(username: 'new', password: 'pass', rememberMe: true);
        await loginStarted.future;
        final refresh = _service(storage).refreshAccessToken();

        finishLogin.complete(_loginResponse('new-access', 'new-refresh'));
        await login;
        expect(await refresh, isTrue);

        expect(refreshToken, 'new-refresh');
        expect(await _service(storage).getRefreshToken(), 'rotated-refresh');
      },
    );
  });

  test(
    'refresh then login completes in queue order with a matching pair',
    () async {
      final refreshStarted = Completer<void>();
      final finishRefresh = Completer<http.Response>();
      var loginRequests = 0;

      await _withClient(
        (request) async {
          if (request.url.path == '/auth/refresh') {
            refreshStarted.complete();
            return finishRefresh.future;
          }
          if (request.url.path == '/auth/login') {
            loginRequests++;
            return _loginResponse('login-access', 'login-refresh');
          }
          throw StateError('Unexpected request: ${request.url.path}');
        },
        () async {
          final refresh = _service(storage).refreshAccessToken();
          await refreshStarted.future;
          final login = _service(storage)
              .login(username: 'new', password: 'pass', rememberMe: true);
          await Future<void>.delayed(Duration.zero);
          expect(loginRequests, 0);

          finishRefresh.complete(_refreshResponse());
          expect(await refresh, isTrue);
          await login;

          expect(await _service(storage).getAccessToken(), 'login-access');
          expect(await _service(storage).getRefreshToken(), 'login-refresh');
        },
      );
    },
  );

  test('concurrent logins write one matching token pair at a time', () async {
    final firstLoginStarted = Completer<void>();
    final finishFirstLogin = Completer<http.Response>();
    var loginRequests = 0;

    await _withClient(
      (request) async {
        expect(request.url.path, '/auth/login');
        loginRequests++;
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        if (body['username'] == 'first') {
          firstLoginStarted.complete();
          return finishFirstLogin.future;
        }
        return _loginResponse('second-access', 'second-refresh');
      },
      () async {
        final first = _service(storage)
            .login(username: 'first', password: 'p', rememberMe: true);
        await firstLoginStarted.future;
        final second = _service(storage)
            .login(username: 'second', password: 'p', rememberMe: true);
        await Future<void>.delayed(Duration.zero);
        expect(loginRequests, 1);

        finishFirstLogin.complete(
          _loginResponse('first-access', 'first-refresh'),
        );
        await first;
        await second;

        expect(loginRequests, 2);
        expect(await _service(storage).getAccessToken(), 'second-access');
        expect(await _service(storage).getRefreshToken(), 'second-refresh');
      },
    );
  });

  test(
    'failed login queued during logout leaves credentials cleared',
    () async {
      final logoutStarted = Completer<void>();
      final finishLogout = Completer<http.Response>();
      var refreshRequests = 0;

      await _withClient(
        (request) async {
          if (request.url.path == '/auth/logout') {
            logoutStarted.complete();
            return finishLogout.future;
          }
          if (request.url.path == '/auth/login') {
            return http.Response(
              jsonEncode({'detail': 'invalid credentials'}),
              401,
            );
          }
          if (request.url.path == '/auth/refresh') {
            refreshRequests++;
            return _refreshResponse();
          }
          throw StateError('Unexpected request: ${request.url.path}');
        },
        () async {
          final logout = _service(storage).logout();
          await logoutStarted.future;
          final login = _service(storage)
              .login(username: 'bad', password: 'bad', rememberMe: true);

          finishLogout.complete(_logoutResponse());
          await logout;
          await expectLater(login, throwsA(isA<Exception>()));

          expect(await _service(storage).getAccessToken(), isNull);
          expect(await _service(storage).getRefreshToken(), isNull);
          expect(await _service(storage).refreshAccessToken(), isFalse);
          expect(refreshRequests, 0);
        },
      );
    },
  );

  test('concurrent refresh calls across instances share one request', () async {
    final refreshStarted = Completer<void>();
    final finishRefresh = Completer<http.Response>();
    var refreshRequests = 0;

    await _withClient(
      (request) async {
        expect(request.url.path, '/auth/refresh');
        refreshRequests++;
        refreshStarted.complete();
        return finishRefresh.future;
      },
      () async {
        final first = _service(storage).refreshAccessToken();
        final second = _service(storage).refreshAccessToken();
        await refreshStarted.future;
        expect(refreshRequests, 1);

        finishRefresh.complete(_refreshResponse());
        expect(await Future.wait([first, second]), [true, true]);
        expect(await _service(storage).getRefreshToken(), 'rotated-refresh');
      },
    );
  });

  test(
    'failed refresh does not block logout or preserve local tokens',
    () async {
      final refreshStarted = Completer<void>();
      final finishRefresh = Completer<http.Response>();
      var logoutToken = '';

      await _withClient(
        (request) async {
          if (request.url.path == '/auth/refresh') {
            refreshStarted.complete();
            return finishRefresh.future;
          }
          if (request.url.path == '/auth/logout') {
            logoutToken = jsonDecode(request.body)['refresh_token'] as String;
            return _logoutResponse();
          }
          throw StateError('Unexpected request: ${request.url.path}');
        },
        () async {
          final refresh = _service(storage).refreshAccessToken();
          await refreshStarted.future;
          final logout = _service(storage).logout();

          finishRefresh.complete(http.Response('server error', 500));
          await expectLater(refresh, throwsA(isA<Exception>()));

          final result = await logout;
          expect(logoutToken, 'initial-refresh');
          expect(result.serverAcknowledged, isTrue);
          expect(result.localCredentialsCleared, isTrue);
          expect(await _service(storage).getAccessToken(), isNull);
          expect(await _service(storage).getRefreshToken(), isNull);
        },
      );
    },
  );

  test('failed logout does not allow refresh to rewrite tokens', () async {
    final refreshStarted = Completer<void>();
    final finishRefresh = Completer<http.Response>();
    var refreshRequests = 0;

    await _withClient(
      (request) async {
        if (request.url.path == '/auth/refresh') {
          refreshRequests++;
          refreshStarted.complete();
          return finishRefresh.future;
        }
        if (request.url.path == '/auth/logout') {
          return http.Response('server error', 500);
        }
        throw StateError('Unexpected request: ${request.url.path}');
      },
      () async {
        final refresh = _service(storage).refreshAccessToken();
        await refreshStarted.future;
        final logout = _service(storage).logout();

        finishRefresh.complete(_refreshResponse());
        expect(await refresh, isTrue);

        final result = await logout;
        expect(result.serverAcknowledged, isFalse);
        expect(result.localCredentialsCleared, isTrue);
        expect(await _service(storage).getAccessToken(), isNull);
        expect(await _service(storage).getRefreshToken(), isNull);
        expect(await _service(storage).refreshAccessToken(), isFalse);
        expect(refreshRequests, 1);
      },
    );
  });

  test('failed secure-storage write clears the partial login pair', () async {
    storage.failWriteKey = 'refresh_token';

    await _withClient(
      (request) async {
        expect(request.url.path, '/auth/login');
        return _loginResponse('partial-access', 'partial-refresh');
      },
      () async {
        await expectLater(
          _service(storage)
              .login(username: 'new', password: 'pass', rememberMe: true),
          throwsA(isA<StateError>()),
        );
        expect(storage.values, isEmpty);
      },
    );
  });

  test(
    'failed secure-storage delete is reported and other key is attempted',
    () async {
      storage.failDeleteKeys.add('access_token');

      await _withClient(
        (request) async {
          expect(request.url.path, '/auth/logout');
          return _logoutResponse();
        },
        () async {
          final result = await _service(storage).logout();

          expect(result.serverAcknowledged, isTrue);
          expect(result.localCredentialsCleared, isFalse);
          expect(storage.values['access_token'], 'initial-access');
          expect(storage.values.containsKey('refresh_token'), isFalse);
        },
      );
    },
  );

  test('concurrent logout calls across instances are serialized', () async {
    final logoutStarted = Completer<void>();
    final finishLogout = Completer<http.Response>();
    var logoutRequests = 0;

    await _withClient(
      (request) async {
        expect(request.url.path, '/auth/logout');
        logoutRequests++;
        logoutStarted.complete();
        return finishLogout.future;
      },
      () async {
        final first = _service(storage).logout();
        await logoutStarted.future;
        final second = _service(storage).logout();
        expect(logoutRequests, 1);

        finishLogout.complete(_logoutResponse());
        final results = await Future.wait([first, second]);
        expect(results.map((result) => result.serverAcknowledged), [
          true,
          false,
        ]);
        expect(results.map((result) => result.localCredentialsCleared), [
          true,
          true,
        ]);
        expect(logoutRequests, 1);
      },
    );
  });
}

AuthService _service(_MemoryTokenStorage storage) =>
    AuthService(storage: storage);

class _MemoryTokenStorage implements AuthTokenStorage {
  final Map<String, String> values = {};
  final Set<String> failDeleteKeys = {};
  String? failWriteKey;

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    if (key == failWriteKey) {
      throw StateError('Injected storage write failure');
    }
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    if (failDeleteKeys.contains(key)) {
      throw StateError('Injected storage delete failure');
    }
    values.remove(key);
  }
}

Future<T> _withClient<T>(
  Future<http.Response> Function(http.Request) handler,
  Future<T> Function() body,
) {
  return http.runWithClient(body, () => MockClient(handler));
}

http.Response _refreshResponse() => http.Response(
  jsonEncode({
    'access_token': 'rotated-access',
    'refresh_token': 'rotated-refresh',
    'token_type': 'bearer',
  }),
  200,
);

http.Response _logoutResponse() =>
    http.Response(jsonEncode({'message': 'Logged out successfully'}), 200);

http.Response _loginResponse(String accessToken, String refreshToken) =>
    http.Response(
      jsonEncode({
        'access_token': accessToken,
        'refresh_token': refreshToken,
        'user': {
          'user_id': 1,
          'full_name': 'Test User',
          'username': 'test-user',
          'role': 'employee',
          'branch_id': 1,
          'can_manage_exchange_rates': false,
        },
      }),
      200,
    );
