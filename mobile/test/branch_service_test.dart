import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/session_manager.dart';

void main() {
  test(
    'active branch list uses the API filter and parses server IDs',
    () async {
      final api = _StubApiClient(
        getResponse: _jsonResponse([
          {
            'branch_id': 17,
            'branch_name': 'فرع الشمال',
            'location': 'شارع السوق',
            'phone': '0590000001',
            'email': null,
            'is_active': true,
            'created_at': '2026-12-16T10:00:00Z',
            'created_by_user_id': 4,
            'created_by_name': 'مدير النظام',
            'created_by_username': 'manager',
          },
        ], 200),
      );
      final service = BranchService(apiClient: api);

      final branches = await service.getBranches(active: true);

      expect(api.lastUri?.path, '/api/branches');
      expect(api.lastUri?.queryParameters['active'], 'true');
      expect(branches.single.id, 17);
      expect(branches.single.name, 'فرع الشمال');
      expect(branches.single.createdByUsername, 'manager');
    },
  );

  test('branch creation never sends a client-generated ID', () async {
    final api = _StubApiClient(
      postResponse: _jsonResponse({
        'branch_id': 23,
        'branch_name': 'فرع الجنوب',
        'location': 'الشارع الرئيسي',
        'phone': '0590000002',
        'email': null,
        'is_active': true,
        'created_at': '2026-12-16T10:00:00Z',
        'created_by_user_id': 4,
        'created_by_name': 'مدير النظام',
        'created_by_username': 'manager',
      }, 201),
    );
    final service = BranchService(apiClient: api);

    final branch = await service.createBranch(
      name: 'فرع الجنوب',
      location: 'الشارع الرئيسي',
      phone: '0590000002',
    );

    expect(api.lastUri?.path, '/api/branches');
    final sentBody = jsonDecode(api.lastBody as String) as Map<String, dynamic>;
    expect(api.lastHeaders?['Content-Type'], 'application/json');
    expect(sentBody['branch_name'], 'فرع الجنوب');
    expect(sentBody['is_active'], isTrue);
    expect(sentBody.containsKey('branch_id'), isFalse);
    expect(branch.id, 23);
  });

  test('branch creation exposes validation details from the API', () async {
    final api = _StubApiClient(
      postResponse: _jsonResponse({
        'detail': [
          {
            'type': 'string_too_long',
            'loc': ['body', 'phone'],
            'msg': 'String should have at most 20 characters',
            'ctx': {'max_length': 20},
          },
        ],
      }, 422),
    );
    final service = BranchService(apiClient: api);

    await expectLater(
      service.createBranch(
        name: 'فرع الشمال',
        location: 'شارع السوق',
        phone: '059000000000000000000',
      ),
      throwsA(
        predicate<Object>(
          (error) =>
              error.toString().contains('رقم الهاتف: الحد الأقصى 20 حرفًا.'),
        ),
      ),
    );
  });
}

http.Response _jsonResponse(Object body, int statusCode) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  statusCode,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

class _StubApiClient extends ApiClient {
  _StubApiClient({this.getResponse, this.postResponse})
      : super(
          authService: _FakeAuthService(),
          sessionManager: _FakeSessionManager(_FakeAuthService()),
        );

  final http.Response? getResponse;
  final http.Response? postResponse;
  Uri? lastUri;
  Map<String, String>? lastHeaders;
  Object? lastBody;

  @override
  Future<http.Response> get(Uri uri, {Map<String, String>? headers}) async {
    lastUri = uri;
    return getResponse!;
  }

  @override
  Future<http.Response> post(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? requestTimeout,
  }) async {
    lastUri = uri;
    lastHeaders = headers;
    lastBody = body;
    return postResponse!;
  }
}

class _FakeAuthService extends AuthService {
  _FakeAuthService() : super(storage: _FakeTokenStorage());

  @override
  Future<String?> getAccessToken() async => 'fake-token';

  @override
  Future<AuthTokenSnapshot> getAccessTokenSnapshot() async =>
      AuthTokenSnapshot(accessToken: 'fake-token', sessionGeneration: 1);

  @override
  Future<RefreshOutcome> refreshAccessTokenWithOutcome() async =>
      RefreshOutcome.refreshed;
}

class _FakeTokenStorage implements AuthTokenStorage {
  @override
  Future<String?> read(String key) async => null;

  @override
  Future<void> write(String key, String value) async {}

  @override
  Future<void> delete(String key) async {}
}

class _FakeSessionManager extends SessionManager {
  _FakeSessionManager(AuthService authService) : super(authService: authService);

  @override
  Future<SessionExpirationResult> handleSessionExpired(int sessionGeneration) async =>
      const SessionExpirationResult(
        sessionWasCurrent: false,
        localCredentialsCleared: false,
      );
}
