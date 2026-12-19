import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/auth_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'remembered login securely persists both tokens and sends true',
    () async {
      final storage = MemoryTokenStorage();
      final auth = AuthService(storage: storage);
      final client = MockClient((request) async {
        expect(request.url.path, '/auth/login');
        expect(jsonDecode(request.body)['remember_me'], isTrue);
        return _loginResponse();
      });

      await _withClient(
        client,
        () => auth.login(
          username: 'manager1',
          password: 'secret',
          rememberMe: true,
        ),
      );

      expect(storage.values['access_token'], 'access-1');
      expect(storage.values['refresh_token'], 'refresh-1');
    },
  );

  test(
    'non-remembered login persists no refresh token and sends false',
    () async {
      final storage = MemoryTokenStorage()..values['refresh_token'] = 'stale';
      final auth = AuthService(storage: storage);
      final client = MockClient((request) async {
        expect(jsonDecode(request.body)['remember_me'], isFalse);
        return _loginResponse();
      });

      await _withClient(
        client,
        () => auth.login(
          username: 'employee1',
          password: 'secret',
          rememberMe: false,
        ),
      );

      expect(storage.values['access_token'], 'access-1');
      expect(storage.values.containsKey('refresh_token'), isFalse);
      expect(await auth.getRefreshToken(), 'refresh-1');
    },
  );

  test('forgot-password request submits only the username', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/auth/password-reset-requests');
      expect(jsonDecode(request.body), {'username': 'employee1'});
      return http.Response(jsonEncode({'message': 'Request accepted'}), 202);
    });

    await _withClient(
      client,
      () => AuthService().requestPasswordReset(username: ' employee1 '),
    );
  });

  test(
    'remembered refresh rotation securely replaces the old refresh token',
    () async {
      final storage = MemoryTokenStorage();
      final auth = AuthService(storage: storage);
      await _loginRemembered(auth);
      final client = MockClient((request) async {
        expect(jsonDecode(request.body)['refresh_token'], 'refresh-1');
        return _refreshResponse();
      });

      expect(
        await _withClient(client, () => auth.refreshAccessToken()),
        isTrue,
      );
      expect(storage.values['refresh_token'], 'refresh-2');
      expect(storage.values['access_token'], 'access-2');
    },
  );

  test('non-remembered refresh rotation keeps token only in memory', () async {
    final storage = MemoryTokenStorage();
    final auth = AuthService(storage: storage);
    await _withClient(
      MockClient((_) async => _loginResponse()),
      () => auth.login(
        username: 'employee1',
        password: 'secret',
        rememberMe: false,
      ),
    );
    final client = MockClient((_) async => _refreshResponse());

    expect(await _withClient(client, () => auth.refreshAccessToken()), isTrue);
    expect(storage.values.containsKey('refresh_token'), isFalse);
    expect(await auth.getRefreshToken(), 'refresh-2');
    expect(await auth.getAccessToken(), 'access-2');
  });

  test('startup restoration refreshes token then verifies profile', () async {
    final storage = MemoryTokenStorage()..values['refresh_token'] = 'saved';
    final auth = AuthService(storage: storage);
    final calls = <String>[];
    final client = MockClient((request) async {
      calls.add(request.url.path);
      if (request.url.path == '/auth/refresh') return _refreshResponse();
      expect(request.headers['authorization'], 'Bearer access-2');
      return _profileResponse(role: 'employee');
    });

    final profile = await _withClient(client, () => auth.restoreSession());

    expect(calls, ['/auth/refresh', '/auth/me']);
    expect(profile?['username'], 'employee1');
    expect(profile?['role'], 'employee');
    expect(storage.values['refresh_token'], 'refresh-2');
  });

  test(
    'startup without a saved refresh token does not call the backend',
    () async {
      final auth = AuthService(storage: MemoryTokenStorage());
      final client = MockClient((_) async => fail('Unexpected request'));

      expect(await _withClient(client, () => auth.restoreSession()), isNull);
    },
  );

  for (final reason in ['expired', 'revoked']) {
    test('startup clears a $reason refresh token after HTTP 401', () async {
      final storage = MemoryTokenStorage()..values['refresh_token'] = 'bad';
      final auth = AuthService(storage: storage);
      final client = MockClient(
        (_) async => http.Response('unauthorized', 401),
      );

      expect(await _withClient(client, () => auth.restoreSession()), isNull);
      expect(storage.values, isEmpty);
      expect(await auth.getRefreshToken(), isNull);
    });
  }

  test('network failure preserves saved token and retry can restore', () async {
    final storage = MemoryTokenStorage()..values['refresh_token'] = 'saved';
    final auth = AuthService(storage: storage);
    final failingClient = MockClient(
      (_) async => throw const SocketException('offline'),
    );

    await expectLater(
      _withClient(failingClient, () => auth.restoreSession()),
      throwsA(isA<SocketException>()),
    );
    expect(storage.values['refresh_token'], 'saved');

    final retryClient = MockClient(
      (request) async => request.url.path == '/auth/refresh'
          ? _refreshResponse()
          : _profileResponse(role: 'employee'),
    );
    expect(
      (await _withClient(retryClient, () => auth.restoreSession()))?['role'],
      'employee',
    );
  });

  test('timeout preserves saved token and retry can restore', () async {
    final storage = MemoryTokenStorage()..values['refresh_token'] = 'saved';
    final auth = AuthService(
      storage: storage,
      refreshTimeout: const Duration(milliseconds: 10),
    );
    final slowClient = MockClient((_) async {
      await Future<void>.delayed(const Duration(milliseconds: 50));
      return _refreshResponse();
    });

    await expectLater(
      _withClient(slowClient, () => auth.restoreSession()),
      throwsA(isA<TimeoutException>()),
    );
    expect(storage.values['refresh_token'], 'saved');

    final retryClient = MockClient(
      (request) async => request.url.path == '/auth/refresh'
          ? _refreshResponse()
          : _profileResponse(role: 'employee'),
    );
    expect(
      await _withClient(retryClient, () => auth.restoreSession()),
      isNotNull,
    );
  });

  test('profile validation accepts exact roles and positive branch IDs', () {
    expect(
      AuthService.validateUserProfile({
        'username': 'manager1',
        'role': 'manager',
        'branch_id': 4,
        'must_change_password': true,
      })['branch_id'],
      4,
    );
    expect(
      AuthService.validateUserProfile({
        'username': 'employee1',
        'role': 'employee',
        'branch_id': 1,
        'must_change_password': true,
      })['must_change_password'],
      isTrue,
    );
    for (final profile in [
      {'username': 'x', 'role': 'admin', 'branch_id': 1},
      {'username': 'x', 'role': 'employee', 'branch_id': 0},
      {'username': '', 'role': 'employee', 'branch_id': 1},
    ]) {
      expect(
        () => AuthService.validateUserProfile(profile),
        throwsFormatException,
      );
    }
  });

  test(
    'invalid login profile is rejected before tokens are persisted',
    () async {
      final storage = MemoryTokenStorage();
      final auth = AuthService(storage: storage);
      final client = MockClient(
        (_) async => http.Response(
          jsonEncode({
            'access_token': 'access-1',
            'refresh_token': 'refresh-1',
            'user': {'username': 'employee1', 'role': 'admin', 'branch_id': 4},
          }),
          200,
        ),
      );

      await expectLater(
        _withClient(
          client,
          () => auth.login(
            username: 'employee1',
            password: 'secret',
            rememberMe: true,
          ),
        ),
        throwsFormatException,
      );
      expect(storage.values, isEmpty);
    },
  );

  test('concurrent refresh requests rotate once', () async {
    final storage = MemoryTokenStorage();
    final auth = AuthService(storage: storage);
    await _loginRemembered(auth);
    var requests = 0;
    final client = MockClient((_) async {
      requests++;
      await Future<void>.delayed(const Duration(milliseconds: 10));
      return _refreshResponse();
    });

    final outcomes = await _withClient(
      client,
      () => Future.wait([auth.refreshAccessToken(), auth.refreshAccessToken()]),
    );
    expect(outcomes, [true, true]);
    expect(requests, 1);
  });

  test(
    'manual logout clears saved refresh token and prevents restoration',
    () async {
      final storage = MemoryTokenStorage();
      final auth = AuthService(storage: storage);
      await _loginRemembered(auth);
      final logoutClient = MockClient((request) async {
        expect(request.url.path, '/auth/logout');
        return http.Response('{"message":"Logged out successfully"}', 200);
      });

      await _withClient(logoutClient, auth.logout);
      final neverCallClient = MockClient(
        (_) async => fail('Unexpected request'),
      );
      expect(
        await _withClient(neverCallClient, () => auth.restoreSession()),
        isNull,
      );
      expect(storage.values, isEmpty);
    },
  );
}

Future<void> _loginRemembered(AuthService auth) async {
  final client = MockClient((_) async => _loginResponse());
  await _withClient(
    client,
    () =>
        auth.login(username: 'employee1', password: 'secret', rememberMe: true),
  );
}

Future<T> _withClient<T>(http.Client client, Future<T> Function() operation) =>
    http.runWithClient(operation, () => client);

http.Response _loginResponse() => http.Response(
  jsonEncode({
    'access_token': 'access-1',
    'refresh_token': 'refresh-1',
    'user': {'username': 'employee1', 'role': 'employee', 'branch_id': 4},
  }),
  200,
);

http.Response _refreshResponse() => http.Response(
  jsonEncode({'access_token': 'access-2', 'refresh_token': 'refresh-2'}),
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
