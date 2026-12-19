import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/api_client.dart';

void main() {
  test(
    'check-in and own attendance use authenticated attendance endpoints',
    () async {
      final api = _StubApiClient(
        postResponse: _jsonResponse(_attendanceJson(), 201),
        getResponse: _jsonResponse([_attendanceJson()], 200),
      );
      final service = AttendanceService(apiClient: api);

      final qrPayload = 'finex-attendance:${'a' * 43}';
      final started = await service.checkIn(qrPayload);
      final history = await service.getMyAttendance(
        from: DateTime(2026, 12, 1),
        to: DateTime(2026, 12, 17),
      );

      expect(api.lastPostUri?.path, '/api/attendance/check-in');
      expect(jsonDecode(api.lastPostBody as String), {'qr_payload': qrPayload});
      expect(started.employeeNumber, 29);
      expect(started.isOpen, isTrue);
      expect(api.lastGetUri?.path, '/api/attendance/me');
      expect(api.lastGetUri?.queryParameters, {
        'from': '2026-12-01',
        'to': '2026-12-17',
      });
      expect(
        history.single.checkedInAt,
        DateTime.parse('2026-12-17T09:00:00Z'),
      );
    },
  );

  test(
    'manager QR display asks the server for a short-lived branch code',
    () async {
      final api = _StubApiClient(
        postResponse: _jsonResponse({
          'branch_id': 7,
          'qr_payload': 'finex-attendance:${'b' * 43}',
          'expires_at': '2026-12-17T09:00:45Z',
        }, 200),
      );
      final service = AttendanceService(apiClient: api);

      final code = await service.createQrCode(7);

      expect(api.lastPostUri?.path, '/api/attendance/qr-code');
      expect(jsonDecode(api.lastPostBody as String), {'branch_id': 7});
      expect(code.branchId, 7);
      expect(code.payload, startsWith('finex-attendance:'));
    },
  );

  test('manager can submit approved hours', () async {
    final api = _StubApiClient(
      patchResponse: _jsonResponse({
        ..._attendanceJson(),
        'checked_out_at': '2026-12-17T17:00:00Z',
        'actual_hours': '8.00',
        'approved_hours': '7.50',
        'approved_by_user_id': 4,
        'approved_at': '2026-12-17T17:10:00Z',
        'hourly_wage_ils': '10.00',
        'earned_ils': '75.00',
      }, 200),
    );
    final service = AttendanceService(apiClient: api);

    final record = await service.approve(12, '7.50');

    expect(api.lastPatchUri?.path, '/api/attendance/12/approval');
    expect(jsonDecode(api.lastPatchBody as String), {'approved_hours': '7.50'});
    expect(record.isApproved, isTrue);
    expect(record.earnedIls, '75.00');
  });
}

Map<String, dynamic> _attendanceJson() => {
  'attendance_id': 12,
  'user_id': 29,
  'employee_number': 29,
  'employee_name': 'عز الموظف',
  'branch_id': 7,
  'checked_in_at': '2026-12-17T09:00:00Z',
  'checked_out_at': null,
  'actual_hours': null,
  'approved_hours': null,
  'approved_by_user_id': null,
  'approved_at': null,
  'hourly_wage_ils': '10.00',
  'earned_ils': null,
};

http.Response _jsonResponse(Object body, int statusCode) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  statusCode,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

class _StubApiClient extends ApiClient {
  _StubApiClient({this.getResponse, this.postResponse, this.patchResponse});

  final http.Response? getResponse;
  final http.Response? postResponse;
  final http.Response? patchResponse;
  Uri? lastGetUri;
  Uri? lastPostUri;
  Uri? lastPatchUri;
  Object? lastPostBody;
  Object? lastPatchBody;

  @override
  Future<http.Response> get(Uri uri, {Map<String, String>? headers}) async {
    lastGetUri = uri;
    return getResponse!;
  }

  @override
  Future<http.Response> post(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) async {
    lastPostUri = uri;
    lastPostBody = body;
    return postResponse!;
  }

  @override
  Future<http.Response> patch(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) async {
    lastPatchUri = uri;
    lastPatchBody = body;
    return patchResponse!;
  }
}
