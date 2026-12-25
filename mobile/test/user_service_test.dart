import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/session_manager.dart';
import 'package:mobile/services/user_service.dart';

void main() {
  test(
    'user search filters by branch and parses server employee numbers',
    () async {
      final api = _StubApiClient(
        getResponse: _jsonResponse([_employeeJson()], 200),
      );
      final service = UserService(apiClient: api);

      final users = await service.getUsers(branchId: 7, search: 'عز');

      expect(api.lastUri?.path, '/api/users');
      expect(api.lastUri?.queryParameters, {
        'branch_id': '7',
        'search': 'عز',
        'skip': '0',
        'limit': '100',
      });
      expect(users.single.employeeNumber, 29);
      expect(users.single.hourlyWageIls, '10.00');
      expect(users.single.permissions['can_issue_transfers'], isTrue);
    },
  );

  test('create sends required employee data and image as JSON', () async {
    final api = _StubApiClient(
      postResponse: _jsonResponse(_employeeJson(), 201),
    );
    final service = UserService(apiClient: api);
    final image = Uint8List.fromList([1, 2, 3, 4]);
    final draft = EmployeeDraft(
      fullNameArabic: 'عز الموظف',
      fullNameEnglish: null,
      identityNumber: '123456789',
      phone: '0590000001',
      address: 'رام الله',
      branchId: 7,
      role: 'employee',
      active: true,
      username: 'ezz.employee',
      initialPassword: 'SecureInitialPass123',
      hourlyWageIls: '10.00',
      idImage: image,
      permissions: {for (final key in userPermissionLabels.keys) key: false},
    );

    final employee = await service.createUser(draft);

    final body = jsonDecode(api.lastBody as String) as Map<String, dynamic>;
    expect(api.lastUri?.path, '/api/users');
    expect(api.lastHeaders?['Content-Type'], 'application/json');
    expect(body['branch_id'], 7);
    expect(body['employee_number'], isNull);
    expect(base64Decode(body['id_image_base64'] as String), image);
    expect(body['initial_password'], 'SecureInitialPass123');
    expect(employee.id, 29);
  });

  test('422 validation details are surfaced to the user', () async {
    final api = _StubApiClient(
      postResponse: _jsonResponse({
        'detail': [
          {
            'loc': ['body', 'identity_number'],
            'msg': 'Identity number must be exactly 9 English digits',
            'type': 'value_error',
          },
        ],
      }, 422),
    );
    final service = UserService(apiClient: api);

    await expectLater(
      service.createUser(
        EmployeeDraft(
          fullNameArabic: 'عز الموظف',
          fullNameEnglish: null,
          identityNumber: '123456789',
          phone: '0590000001',
          address: 'رام الله',
          branchId: 7,
          role: 'employee',
          active: true,
          username: 'ezz.employee',
          initialPassword: 'SecureInitialPass123',
          hourlyWageIls: '10.00',
          idImage: Uint8List.fromList([1, 2]),
          permissions: {},
        ),
      ),
      throwsA(
        predicate<Object>(
          (error) => error.toString().contains(
            'رقم الهوية: يجب أن يتكون من 9 أرقام إنجليزية.',
          ),
        ),
      ),
    );
  });
}

Map<String, dynamic> _employeeJson() => {
  'user_id': 29,
  'employee_number': 29,
  'branch_id': 7,
  'full_name_ar': 'عز الموظف',
  'full_name_en': 'Ezz Employee',
  'identity_number': '123456789',
  'has_id_image': true,
  'phone': '0590000001',
  'address': 'رام الله',
  'username': 'ezz.employee',
  'role': 'employee',
  'is_active': true,
  'must_change_password': true,
  'hourly_wage_ils': '10.00',
  'created_at': '2026-12-16T10:00:00Z',
  'created_by_user_id': 4,
  for (final key in userPermissionLabels.keys)
    key: key == 'can_issue_transfers',
};

http.Response _jsonResponse(Object body, int statusCode) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  statusCode,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

class _StubApiClient extends ApiClient {
  _StubApiClient({
    this.getResponse,
    this.postResponse,
    this.patchResponse,
  }) : super(
          authService: _FakeAuthService(),
          sessionManager: _FakeSessionManager(_FakeAuthService()),
        );

  final http.Response? getResponse;
  final http.Response? postResponse;
  final http.Response? patchResponse;
  Uri? lastUri;
  Object? lastBody;
  Map<String, String>? lastHeaders;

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
    lastBody = body;
    lastHeaders = headers;
    return postResponse!;
  }

  @override
  Future<http.Response> patch(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) async {
    lastUri = uri;
    lastBody = body;
    lastHeaders = headers;
    return patchResponse!;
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
