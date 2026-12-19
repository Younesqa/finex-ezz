import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/customer_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _MemoryTokenStorage storage;
  late AuthService auth;

  setUp(() async {
    storage = _MemoryTokenStorage();
    auth = AuthService(storage: storage);
    final client = MockClient((request) async {
      expect(request.url.path, '/auth/login');
      return _loginResponse();
    });
    await http.runWithClient(
      () => auth.login(username: 'test', password: 'pass', rememberMe: true),
      () => client,
    );
  });

  test('GET refreshes and retries once with the rotated token', () async {
    final calls = <http.Request>[];
    final client = MockClient((request) async {
      calls.add(request);
      if (request.url.path == '/auth/refresh') return _refreshResponse();
      return request.headers['Authorization'] == 'Bearer new-access'
          ? http.Response('ok', 200)
          : http.Response('expired', 401);
    });
    final api = ApiClient(authService: auth, client: client);

    final response = await _withClient(
      client,
      () => api.get(Uri.parse('https://example.test/items?page=2')),
    );

    expect(response.statusCode, 200);
    expect(calls.map((request) => request.method), ['GET', 'POST', 'GET']);
    expect(calls.first.url.queryParameters['page'], '2');
    expect(calls.first.headers['Authorization'], 'Bearer old-access');
    expect(calls.last.headers['Authorization'], 'Bearer new-access');
  });

  test('POST replays the same JSON body after refresh', () async {
    var oldRequestBody = '';
    var retriedRequestBody = '';
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') return _refreshResponse();
      if (request.headers['Authorization'] == 'Bearer old-access') {
        oldRequestBody = request.body;
        return http.Response('expired', 401);
      }
      retriedRequestBody = request.body;
      return http.Response('created', 201);
    });
    final api = ApiClient(authService: auth, client: client);
    const body = '{"amount":42,"memo":"test"}';

    final response = await _withClient(
      client,
      () => api.post(
        Uri.parse('https://example.test/transfers?dry_run=true'),
        headers: {'Content-Type': 'application/json'},
        body: body,
      ),
    );

    expect(response.statusCode, 201);
    expect(oldRequestBody, body);
    expect(retriedRequestBody, body);
  });

  test('customer document extraction sends object-shaped JSON', () async {
    http.Request? sentRequest;
    final client = MockClient((request) async {
      sentRequest = request;
      await Future<void>.delayed(const Duration(milliseconds: 20));
      return http.Response(
        jsonEncode({
          'full_name_ar': 'أحمد محمد حسن الخطيب',
          'document_number': '123456789',
          'country': 'فلسطين',
          'city': 'الخليل',
          'confidence': {},
          'needs_review': true,
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });
    final service = CustomerService(
      apiClient: ApiClient(
        authService: auth,
        client: client,
        timeout: const Duration(milliseconds: 1),
      ),
    );

    final extracted = await _withClient(
      client,
      () => service.extractDocument(
        documentType: 'palestinian_id',
        imageBase64: 'dGVzdA==',
      ),
    );

    expect(sentRequest!.url.path, endsWith('/api/customers/extract-document'));
    expect(sentRequest!.headers['content-type'], 'application/json');
    final body = jsonDecode(sentRequest!.body);
    expect(body, isA<Map<String, dynamic>>());
    expect(body['document_type'], 'palestinian_id');
    expect(body['document_image_base64'], 'dGVzdA==');
    expect(extracted.fullNameArabic, 'أحمد محمد حسن الخطيب');
    expect(extracted.documentNumber, '123456789');
    expect(extracted.country, 'فلسطين');
    expect(extracted.city, 'الخليل');
  });

  test(
    'PUT, PATCH, and DELETE support bodies and retry after refresh',
    () async {
      final methods = <String>[];
      final firstAttemptByPath = <String>{};
      var refreshNumber = 0;
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          refreshNumber++;
          return _refreshResponse(
            access: 'rotated-$refreshNumber',
            refresh: 'refresh-$refreshNumber',
          );
        }
        methods.add('${request.method}:${request.body}');
        if (firstAttemptByPath.add(request.url.path)) {
          return http.Response('expired', 401);
        }
        return http.Response('ok', 200);
      });
      final api = ApiClient(authService: auth, client: client);

      await _withClient(client, () async {
        await api.put(Uri.parse('https://example.test/a'), body: '{"v":1}');
        await api.patch(Uri.parse('https://example.test/b'), body: '{"v":2}');
        await api.delete(Uri.parse('https://example.test/c'), body: '{"v":3}');
      });

      expect(methods, [
        'PUT:{"v":1}',
        'PUT:{"v":1}',
        'PATCH:{"v":2}',
        'PATCH:{"v":2}',
        'DELETE:{"v":3}',
        'DELETE:{"v":3}',
      ]);
      expect(refreshNumber, 3);
    },
  );

  test('simultaneous 401 responses share one refresh request', () async {
    var refreshRequests = 0;
    final refreshStarted = Completer<void>();
    final finishRefresh = Completer<http.Response>();
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        refreshRequests++;
        refreshStarted.complete();
        return finishRefresh.future;
      }
      return request.headers['Authorization'] == 'Bearer new-access'
          ? http.Response('ok', 200)
          : http.Response('expired', 401);
    });
    final api = ApiClient(authService: auth, client: client);

    final requests = _withClient(
      client,
      () => Future.wait([
        api.get(Uri.parse('https://example.test/one')),
        api.get(Uri.parse('https://example.test/two')),
      ]),
    );
    await refreshStarted.future;
    await Future<void>.delayed(Duration.zero);
    expect(refreshRequests, 1);
    finishRefresh.complete(_refreshResponse());

    final responses = await requests;
    expect(responses.map((response) => response.statusCode), [200, 200]);
    expect(refreshRequests, 1);
  });

  test(
    'late 401 after rotation retries with current token without refresh',
    () async {
      final lateResponse = Completer<http.Response>();
      final refreshStarted = Completer<void>();
      final finishRefresh = Completer<http.Response>();
      var refreshRequests = 0;
      var lateRetries = 0;
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          refreshRequests++;
          refreshStarted.complete();
          return finishRefresh.future;
        }
        if (request.url.path.endsWith('/late') &&
            request.headers['Authorization'] == 'Bearer old-access') {
          return lateResponse.future;
        }
        if (request.headers['Authorization'] == 'Bearer new-access') {
          if (request.url.path.endsWith('/late')) lateRetries++;
          return http.Response('ok', 200);
        }
        return http.Response('expired', 401);
      });
      final api = ApiClient(authService: auth, client: client);

      final early = _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/early')),
      );
      final late = _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/late')),
      );
      await refreshStarted.future;
      finishRefresh.complete(_refreshResponse());
      expect((await early).statusCode, 200);
      lateResponse.complete(http.Response('expired', 401));

      expect((await late).statusCode, 200);
      expect(refreshRequests, 1);
      expect(lateRetries, 1);
    },
  );

  test('refresh 401 reports SessionExpired and clears credentials', () async {
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        return http.Response('invalid refresh', 401);
      }
      return http.Response('expired', 401);
    });
    final api = ApiClient(authService: auth, client: client);

    await expectLater(
      _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/protected')),
      ),
      throwsA(isA<SessionExpired>()),
    );
    expect(storage.values, isEmpty);
  });

  test(
    'an old request is not replayed under a different login session',
    () async {
      final finishOldRequest = Completer<http.Response>();
      var protectedRequests = 0;
      final client = MockClient((request) async {
        if (request.url.path == '/auth/login') {
          return _loginResponse(
            access: 'account-b-access',
            refresh: 'account-b-refresh',
          );
        }
        if (request.url.path == '/auth/refresh') {
          fail('A new login session must not refresh an old request');
        }
        protectedRequests++;
        return finishOldRequest.future;
      });
      final api = ApiClient(authService: auth, client: client);

      final pending = _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/account-a-data')),
      );
      await Future<void>.delayed(Duration.zero);
      await _withClient(
        client,
        () => auth.login(
          username: 'account-b',
          password: 'pass',
          rememberMe: true,
        ),
      );
      finishOldRequest.complete(http.Response('expired', 401));

      await expectLater(pending, throwsA(isA<Unauthorized>()));
      expect(protectedRequests, 1);
      expect(storage.values['access_token'], 'account-b-access');
    },
  );

  test(
    'refresh HTTP 500 is not treated as expiration or cleared locally',
    () async {
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          return http.Response('server error', 500);
        }
        return http.Response('expired', 401);
      });
      final api = ApiClient(authService: auth, client: client);

      await expectLater(
        _withClient(
          client,
          () => api.get(Uri.parse('https://example.test/protected')),
        ),
        throwsA(isA<RefreshHttpException>()),
      );
      expect(storage.values['access_token'], 'old-access');
      expect(storage.values['refresh_token'], 'old-refresh');
    },
  );

  test('timeout and connection failure do not delete credentials', () async {
    final timeoutClient = MockClient((_) => Completer<http.Response>().future);
    final timeoutApi = ApiClient(
      authService: auth,
      client: timeoutClient,
      timeout: const Duration(milliseconds: 1),
    );
    await expectLater(
      _withClient(
        timeoutClient,
        () => timeoutApi.get(Uri.parse('https://example.test/slow')),
      ),
      throwsA(isA<TimeoutError>()),
    );
    expect(storage.values['refresh_token'], 'old-refresh');

    final networkClient = MockClient(
      (_) => Future<http.Response>.error(http.ClientException('offline')),
    );
    final networkApi = ApiClient(authService: auth, client: networkClient);
    await expectLater(
      _withClient(
        networkClient,
        () => networkApi.get(Uri.parse('https://example.test/offline')),
      ),
      throwsA(isA<NetworkError>()),
    );
    expect(storage.values['access_token'], 'old-access');
    expect(storage.values['refresh_token'], 'old-refresh');

    final refreshNetworkClient = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        throw http.ClientException('offline during refresh');
      }
      return http.Response('expired', 401);
    });
    final refreshNetworkApi = ApiClient(
      authService: auth,
      client: refreshNetworkClient,
    );
    await expectLater(
      _withClient(
        refreshNetworkClient,
        () => refreshNetworkApi.get(
          Uri.parse('https://example.test/refresh-offline'),
        ),
      ),
      throwsA(isA<NetworkError>()),
    );
    expect(storage.values['access_token'], 'old-access');
    expect(storage.values['refresh_token'], 'old-refresh');

    final refreshTimeoutAuth = AuthService(
      storage: storage,
      refreshTimeout: const Duration(milliseconds: 1),
    );
    final refreshTimeoutClient = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        return Completer<http.Response>().future;
      }
      return http.Response('expired', 401);
    });
    final refreshTimeoutApi = ApiClient(
      authService: refreshTimeoutAuth,
      client: refreshTimeoutClient,
    );
    await expectLater(
      _withClient(
        refreshTimeoutClient,
        () => refreshTimeoutApi.get(
          Uri.parse('https://example.test/refresh-timeout'),
        ),
      ),
      throwsA(isA<TimeoutError>()),
    );
    expect(storage.values['access_token'], 'old-access');
    expect(storage.values['refresh_token'], 'old-refresh');
  });

  test(
    'business 403 is Forbidden and does not refresh or clear tokens',
    () async {
      var refreshRequests = 0;
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') refreshRequests++;
        return http.Response('forbidden', 403);
      });
      final api = ApiClient(authService: auth, client: client);

      await expectLater(
        _withClient(
          client,
          () => api.get(Uri.parse('https://example.test/forbidden')),
        ),
        throwsA(isA<Forbidden>()),
      );
      expect(refreshRequests, 0);
      expect(storage.values['refresh_token'], 'old-refresh');
    },
  );

  test('a retried 401 becomes Unauthorized without another refresh', () async {
    var refreshRequests = 0;
    var protectedRequests = 0;
    final client = MockClient((request) async {
      if (request.url.path == '/auth/refresh') {
        refreshRequests++;
        return _refreshResponse();
      }
      protectedRequests++;
      return http.Response('still unauthorized', 401);
    });
    final api = ApiClient(authService: auth, client: client);

    await expectLater(
      _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/retry')),
      ),
      throwsA(isA<Unauthorized>()),
    );
    expect(refreshRequests, 1);
    expect(protectedRequests, 2);
  });

  test(
    'logout queued during refresh completes without a refresh/logout deadlock',
    () async {
      final refreshStarted = Completer<void>();
      final finishRefresh = Completer<http.Response>();
      var logoutRequests = 0;
      final client = MockClient((request) async {
        if (request.url.path == '/auth/refresh') {
          refreshStarted.complete();
          return finishRefresh.future;
        }
        if (request.url.path == '/auth/logout') {
          logoutRequests++;
          return http.Response(
            jsonEncode({'message': 'Logged out successfully'}),
            200,
          );
        }
        return http.Response('expired', 401);
      });
      final api = ApiClient(authService: auth, client: client);

      final pendingRequest = _withClient(
        client,
        () => api.get(Uri.parse('https://example.test/protected')),
      );
      await refreshStarted.future;
      final logout = _withClient(client, auth.logout);
      finishRefresh.complete(_refreshResponse());

      await expectLater(pendingRequest, throwsA(isA<SessionExpired>()));
      final result = await logout;
      expect(result.serverAcknowledged, isTrue);
      expect(result.localCredentialsCleared, isTrue);
      expect(logoutRequests, 1);
      expect(storage.values, isEmpty);
    },
  );
}

Future<T> _withClient<T>(http.Client client, Future<T> Function() body) =>
    http.runWithClient(body, () => client);

http.Response _loginResponse({
  String access = 'old-access',
  String refresh = 'old-refresh',
}) => http.Response(
  jsonEncode({
    'access_token': access,
    'refresh_token': refresh,
    'user': {'username': 'test', 'role': 'employee', 'branch_id': 1},
  }),
  200,
);

http.Response _refreshResponse({
  String access = 'new-access',
  String refresh = 'new-refresh',
}) => http.Response(
  jsonEncode({
    'access_token': access,
    'refresh_token': refresh,
    'token_type': 'bearer',
  }),
  200,
);

class _MemoryTokenStorage implements AuthTokenStorage {
  final Map<String, String> values = {};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async => values[key] = value;

  @override
  Future<void> delete(String key) async => values.remove(key);
}
