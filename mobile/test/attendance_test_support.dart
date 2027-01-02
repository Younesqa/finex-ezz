import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

const qrPayload = 'finex-attendance:v2:59000000:signature';

Map<String, dynamic> sessionJson({
  int id = 12,
  String status = 'open',
  String? approvedHours,
}) => {
  'attendance_id': id,
  'user_id': 29,
  'employee_number': 29,
  'employee_name': 'عز الموظف',
  'branch_id': 7,
  'checked_in_at': '2026-12-17T09:00:00Z',
  'checked_out_at': status == 'closed' ? '2026-12-17T17:00:00Z' : null,
  'status': status,
  'approval_status': approvedHours == null ? 'pending' : 'approved',
  'actual_hours': status == 'closed' ? '8.00' : null,
  'approved_hours': approvedHours,
  'approved_by_user_id': approvedHours == null ? null : 4,
  'approved_at': approvedHours == null ? null : '2026-12-17T18:00:00Z',
  'hourly_wage_ils': '10.00',
  'earned_ils': approvedHours == null ? null : '75.00',
};

/// Records each request id once and repeats its result, like the real backend.
class FakeAttendanceBackend {
  FakeAttendanceBackend({this.open = false, this.underReview = false});

  bool open;
  bool underReview;
  List<Map<String, dynamic>> history = [];

  /// Failures of the next requests, in order: a response, or an exception that
  /// is thrown after the scan was recorded, as when only the answer is lost.
  final List<Object> failures = [];
  final Map<String, Map<String, dynamic>> recorded = {};
  late final RecordingApi api;
  late final AttendanceService service;

  /// Signs in an employee whose requests this backend answers.
  static Future<FakeAttendanceBackend> signIn({
    bool open = false,
    bool underReview = false,
  }) async {
    final backend = FakeAttendanceBackend(open: open, underReview: underReview);
    backend.api = await RecordingApi.signIn(backend._answer);
    backend.service = AttendanceService(apiClient: backend.api.client);
    signInAs(manager: false);
    return backend;
  }

  static void signInAs({required bool manager}) =>
      FinExSession.setVerifiedSession(
        user: 'ali',
        branch: '7',
        branchLabel: '7',
        manager: manager,
      );

  List<Map<String, dynamic>> get scans => [
    for (final request in api.sent('POST'))
      jsonDecode(request.body) as Map<String, dynamic>,
  ];

  /// When the open session ends by itself.
  String? endsAt;

  http.Response _answer(http.Request request) {
    final failure = failures.isEmpty ? null : failures.removeAt(0);
    if (failure is http.Response) return failure;
    final response = switch (request.url.path) {
      '/api/attendance/status' => jsonReply({
        'open_session': open ? sessionJson() : null,
        'has_session_under_review': underReview,
        'ends_at': open ? endsAt : null,
      }),
      '/api/attendance/me' => jsonReply(history),
      '/api/attendance/scan' => _scan(request),
      _ => jsonReply({'detail': 'Not Found'}, 404),
    };
    if (failure != null) throw failure;
    return response;
  }

  http.Response _scan(http.Request request) {
    final id = (jsonDecode(request.body) as Map)['client_request_id'] as String;
    final earlier = recorded[id];
    if (earlier != null) return jsonReply({...earlier, 'replayed': true});
    open = !open;
    return jsonReply(
      recorded[id] = {
        'event_type': open ? 'check_in' : 'check_out',
        'occurred_at': open ? '2026-12-17T09:00:00Z' : '2026-12-17T17:00:00Z',
        'replayed': false,
        'has_session_under_review': underReview,
        'attendance': sessionJson(status: open ? 'open' : 'closed'),
      },
    );
  }
}
