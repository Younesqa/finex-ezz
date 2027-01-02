import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'pending_operation_store.dart' show newUuid;

enum AttendanceSessionStatus {
  open,
  closed,

  /// Over 16 hours without a check-out: a manager has to set the time.
  needsReview,
}

class AttendanceRecord {
  const AttendanceRecord({
    required this.id,
    required this.employeeId,
    required this.employeeNumber,
    required this.employeeName,
    required this.branchId,
    required this.checkedInAt,
    required this.checkedOutAt,
    required this.status,
    required this.isApproved,
    required this.actualHours,
    required this.approvedHours,
    required this.approvedByUserId,
    required this.approvedAt,
    required this.hourlyWageIls,
    required this.earnedIls,
  });

  final int id;
  final int employeeId;
  final int employeeNumber;
  final String employeeName;
  final int branchId;
  final DateTime checkedInAt;
  final DateTime? checkedOutAt;
  final AttendanceSessionStatus status;
  final bool isApproved;
  final String? actualHours;
  final String? approvedHours;
  final int? approvedByUserId;
  final DateTime? approvedAt;
  final String? hourlyWageIls;
  final String? earnedIls;

  /// The server stores an account opened without a wage as 0.00, so a zero wage
  /// means that none was set.
  bool get hasWage => (double.tryParse(hourlyWageIls ?? '') ?? 0) > 0;

  /// The amount the server calculated. Null without a wage: its 0.00 would look
  /// like a calculated amount.
  String? get payableIls => hasWage ? earnedIls : null;

  factory AttendanceRecord.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['attendance_id']);
    final employeeId = _asInt(json['user_id']);
    final employeeNumber = _asInt(json['employee_number']);
    final employeeName = json['employee_name'];
    final branchId = _asInt(json['branch_id']);
    final checkedInAt = _asDateTime(json['checked_in_at']);
    final status = switch (json['status']) {
      'open' => AttendanceSessionStatus.open,
      'closed' => AttendanceSessionStatus.closed,
      'needs_review' => AttendanceSessionStatus.needsReview,
      _ => null,
    };
    final isApproved = switch (json['approval_status']) {
      'approved' => true,
      'pending' => false,
      _ => null,
    };
    if (id == null ||
        employeeId == null ||
        employeeNumber == null ||
        employeeName is! String ||
        branchId == null ||
        checkedInAt == null ||
        status == null ||
        isApproved == null) {
      throw const FormatException('استجابة سجل الدوام غير صالحة.');
    }

    return AttendanceRecord(
      id: id,
      employeeId: employeeId,
      employeeNumber: employeeNumber,
      employeeName: employeeName,
      branchId: branchId,
      checkedInAt: checkedInAt,
      checkedOutAt: _asDateTime(json['checked_out_at']),
      status: status,
      isApproved: isApproved,
      actualHours: json['actual_hours']?.toString(),
      approvedHours: json['approved_hours']?.toString(),
      approvedByUserId: _asInt(json['approved_by_user_id']),
      approvedAt: _asDateTime(json['approved_at']),
      hourlyWageIls: json['hourly_wage_ils']?.toString(),
      earnedIls: json['earned_ils']?.toString(),
    );
  }
}

/// A branch screen that may show the attendance code.
class AttendanceDisplayDevice {
  const AttendanceDisplayDevice({
    required this.id,
    required this.branchId,
    required this.name,
    required this.createdAt,
    required this.revokedAt,
  });

  final int id;
  final int branchId;
  final String name;
  final DateTime createdAt;
  final DateTime? revokedAt;

  bool get isActive => revokedAt == null;

  factory AttendanceDisplayDevice.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['device_id']);
    final branchId = _asInt(json['branch_id']);
    final name = json['device_name'];
    final createdAt = _asDateTime(json['created_at']);
    final revokedAt = _asDateTime(json['revoked_at']);
    if (id == null ||
        branchId == null ||
        name is! String ||
        createdAt == null ||
        (json['revoked_at'] != null && revokedAt == null)) {
      throw const FormatException('استجابة جهاز العرض غير صالحة.');
    }
    return AttendanceDisplayDevice(
      id: id,
      branchId: branchId,
      name: name,
      createdAt: createdAt,
      revokedAt: revokedAt,
    );
  }
}

/// The employee's current session, as the server sees it.
class AttendanceStatus {
  const AttendanceStatus({
    required this.openSession,
    required this.hasSessionUnderReview,
    this.endsAt,
  });

  final AttendanceRecord? openSession;

  /// When the open session ends by itself, if the branch has a closing time.
  final DateTime? endsAt;
  final bool hasSessionUnderReview;

  factory AttendanceStatus.fromJson(Map<String, dynamic> json) {
    final open = json['open_session'];
    final underReview = json['has_session_under_review'];
    if (!json.containsKey('open_session') ||
        (open != null && open is! Map<String, dynamic>) ||
        underReview is! bool) {
      throw const FormatException('استجابة حالة الدوام غير صالحة.');
    }
    return AttendanceStatus(
      openSession: open == null
          ? null
          : AttendanceRecord.fromJson(open as Map<String, dynamic>),
      hasSessionUnderReview: underReview,
      endsAt: _asDateTime(json['ends_at']),
    );
  }
}

/// One scan the employee made. The id is created once, with the scan, so that
/// sending the same object again can never record the scan twice.
class AttendanceScanRequest {
  AttendanceScanRequest(this.qrPayload) : clientRequestId = newUuid();

  final String qrPayload;
  final String clientRequestId;
}

enum AttendanceEventType { checkIn, checkOut }

/// A scan the server confirmed. The server decides whether it was in or out.
class AttendanceScanResult {
  const AttendanceScanResult({
    required this.eventType,
    required this.occurredAt,
    required this.replayed,
    required this.hasSessionUnderReview,
    required this.attendance,
  });

  final AttendanceEventType eventType;
  final DateTime occurredAt;

  /// The server had already recorded this scan and repeated its answer.
  final bool replayed;
  final bool hasSessionUnderReview;
  final AttendanceRecord attendance;

  factory AttendanceScanResult.fromJson(Map<String, dynamic> json) {
    final eventType = switch (json['event_type']) {
      'check_in' => AttendanceEventType.checkIn,
      'check_out' => AttendanceEventType.checkOut,
      _ => null,
    };
    final occurredAt = _asDateTime(json['occurred_at']);
    final replayed = json['replayed'];
    final underReview = json['has_session_under_review'];
    final attendance = json['attendance'];
    if (eventType == null ||
        occurredAt == null ||
        replayed is! bool ||
        underReview is! bool ||
        attendance is! Map<String, dynamic>) {
      throw const FormatException('استجابة المسح غير صالحة.');
    }
    return AttendanceScanResult(
      eventType: eventType,
      occurredAt: occurredAt,
      replayed: replayed,
      hasSessionUnderReview: underReview,
      attendance: AttendanceRecord.fromJson(attendance),
    );
  }
}

enum AttendanceErrorKind {
  /// 401: sign in again.
  session,

  /// 403.
  forbidden,

  /// 404.
  notFound,

  /// 409: the server refused, and [AttendanceException.message] is its reason.
  conflict,

  /// 422.
  invalid,

  /// No usable answer: timeout, lost connection or server error. The request
  /// may have been carried out.
  unconfirmed,
}

/// A failed attendance request, with a message in Arabic for the user.
class AttendanceException implements Exception {
  const AttendanceException(this.kind, this.message);

  final AttendanceErrorKind kind;
  final String message;

  @override
  String toString() => message;
}

class AttendanceService {
  AttendanceService({ApiClient? apiClient})
    : _apiClient = apiClient ?? ApiClient();

  static const _scanAttempts = 2;
  static const pageSize = 200;

  final ApiClient _apiClient;

  Future<AttendanceStatus> getStatus() => _request(
    () => _apiClient.get(Uri.parse('${ApiConfig.attendanceEndpoint}/status')),
    (body) => AttendanceStatus.fromJson(body as Map<String, dynamic>),
  );

  /// Sends [scan] and returns only what the server confirmed. Without an answer
  /// the same scan is sent once more. If that fails too, the error is
  /// [AttendanceErrorKind.unconfirmed] and the caller may pass [scan] again.
  Future<AttendanceScanResult> scan(AttendanceScanRequest scan) async {
    for (var attempt = 1; ; attempt++) {
      try {
        return await _request(
          () => _apiClient.post(
            Uri.parse('${ApiConfig.attendanceEndpoint}/scan'),
            headers: _jsonHeaders,
            body: jsonEncode({
              'qr_payload': scan.qrPayload,
              'client_request_id': scan.clientRequestId,
            }),
          ),
          (body) => AttendanceScanResult.fromJson(body as Map<String, dynamic>),
        );
      } on AttendanceException catch (error) {
        if (error.kind != AttendanceErrorKind.unconfirmed ||
            attempt >= _scanAttempts) {
          rethrow;
        }
      }
    }
  }

  /// Registers a screen in the manager's branch. Its token is readable only in
  /// this answer: store it securely and never show or log it.
  Future<({AttendanceDisplayDevice device, String token})> registerDisplay(
    String name,
  ) => _request(
    () => _apiClient.post(
      _displayDevices(),
      headers: _jsonHeaders,
      body: jsonEncode({'device_name': name}),
    ),
    (body) {
      final json = body as Map<String, dynamic>;
      final token = json['display_token'] as String;
      if (token.isEmpty) throw const FormatException();
      return (device: AttendanceDisplayDevice.fromJson(json), token: token);
    },
    expectedStatus: 201,
  );

  /// The screens of the manager's branch, revoked ones included.
  Future<List<AttendanceDisplayDevice>> getDisplays() => _request(
    () => _apiClient.get(_displayDevices()),
    (body) => [
      for (final item in body as List)
        AttendanceDisplayDevice.fromJson(item as Map<String, dynamic>),
    ],
  );

  /// Safe to repeat: a revoked screen stays revoked.
  Future<AttendanceDisplayDevice> revokeDisplay(int deviceId) => _request(
    () => _apiClient.post(_displayDevices('/$deviceId/revoke')),
    (body) => AttendanceDisplayDevice.fromJson(body as Map<String, dynamic>),
  );

  Uri _displayDevices([String path = '']) =>
      Uri.parse('${ApiConfig.attendanceEndpoint}/display-devices$path');

  /// When open sessions of the manager's branch end, like "16:30" in the time
  /// of Hebron. Null: only a scan ends them.
  Future<String?> getClosingTime() =>
      _request(() => _apiClient.get(_closingTime), _closingTimeOf);

  Future<String?> setClosingTime(String? closesAt) => _request(
    () => _apiClient.put(
      _closingTime,
      headers: _jsonHeaders,
      body: jsonEncode({'closes_at': closesAt}),
    ),
    _closingTimeOf,
  );

  static final _closingTime = Uri.parse(
    '${ApiConfig.attendanceEndpoint}/closing-time',
  );

  static String? _closingTimeOf(dynamic body) =>
      ((body as Map<String, dynamic>)['closes_at'] as String?)?.substring(0, 5);

  /// All the signed-in employee's records of the period, newest first. Sessions
  /// without a check-out are included whatever the dates.
  Future<List<AttendanceRecord>> getMyAttendance({
    DateTime? from,
    DateTime? to,
  }) => _getAllPages('${ApiConfig.attendanceEndpoint}/me', from: from, to: to);

  /// The same for everyone in the manager's branch, which the server takes from
  /// the session.
  Future<List<AttendanceRecord>> getAttendance({
    DateTime? from,
    DateTime? to,
  }) => _getAllPages(ApiConfig.attendanceEndpoint, from: from, to: to);

  Future<List<AttendanceRecord>> _getAllPages(
    String endpoint, {
    DateTime? from,
    DateTime? to,
  }) async {
    // By id: a session added between two pages shifts the second one.
    final records = <int, AttendanceRecord>{};
    for (var skip = 0; ; skip += pageSize) {
      final page = await _getList(
        Uri.parse(endpoint).replace(
          queryParameters: {
            ..._dateQuery(from: from, to: to),
            'skip': '$skip',
            'limit': '$pageSize',
          },
        ),
      );
      for (final record in page) {
        records[record.id] = record;
      }
      if (page.length < pageSize) return records.values.toList();
    }
  }

  Future<AttendanceRecord> approve(int attendanceId, String hours) =>
      _review(attendanceId, {'approved_hours': hours});

  /// Changes hours that are approved. The server keeps [reason] in the audit
  /// log, and refuses if the approval is no longer the one of [seenApprovedAt].
  Future<AttendanceRecord> changeApproval(
    int attendanceId,
    String hours, {
    required String reason,
    required DateTime seenApprovedAt,
  }) => _review(attendanceId, {
    'approved_hours': hours,
    'reason': reason,
    // With its microseconds: the server compares it exactly.
    'expected_approved_at': seenApprovedAt.toUtc().toIso8601String(),
  });

  Future<AttendanceRecord> _review(int id, Map<String, String> fields) =>
      _request(
        () => _apiClient.patch(
          Uri.parse('${ApiConfig.attendanceEndpoint}/$id/approval'),
          headers: _jsonHeaders,
          body: jsonEncode(fields),
        ),
        (body) => AttendanceRecord.fromJson(body as Map<String, dynamic>),
      );

  Future<List<AttendanceRecord>> _getList(Uri uri) => _request(
    () => _apiClient.get(uri),
    (body) => [
      for (final item in body as List)
        AttendanceRecord.fromJson(item as Map<String, dynamic>),
    ],
  );

  /// Every failure leaves here as an [AttendanceException].
  Future<T> _request<T>(
    Future<http.Response> Function() send,
    T Function(dynamic body) parse, {
    int expectedStatus = 200,
  }) async {
    final http.Response response;
    try {
      response = await send();
    } on ApiClientException catch (error) {
      throw _clientError(error);
    } catch (_) {
      // Renewing the session failed for a reason ApiClient does not translate.
      throw _noAnswer;
    }
    if (response.statusCode != expectedStatus) throw _refusal(response);
    try {
      return parse(jsonDecode(utf8.decode(response.bodyBytes)));
    } catch (_) {
      throw const AttendanceException(
        AttendanceErrorKind.unconfirmed,
        'وصل رد غير مفهوم من الخادم. حاول مجدداً.',
      );
    }
  }

  AttendanceException _clientError(ApiClientException error) => switch (error) {
    SessionExpired() || Unauthorized() => const AttendanceException(
      AttendanceErrorKind.session,
      'انتهت الجلسة. سجّل الدخول ثم أعد المحاولة.',
    ),
    Forbidden() => AttendanceException(
      AttendanceErrorKind.forbidden,
      describeApiError(error),
    ),
    ValidationError(:final responseBody) => AttendanceException(
      AttendanceErrorKind.invalid,
      describeDetail(detailOf(responseBody)) ??
          'رفض الخادم البيانات المرسلة لأنها غير صالحة.',
    ),
    TimeoutError() => const AttendanceException(
      AttendanceErrorKind.unconfirmed,
      'انتهت مهلة الاتصال بالخادم. حاول مجدداً.',
    ),
    NetworkError() => _noAnswer,
  };

  AttendanceException _refusal(http.Response response) =>
      switch (response.statusCode) {
        404 => const AttendanceException(
          AttendanceErrorKind.notFound,
          'العنصر المطلوب غير موجود. حدّث البيانات.',
        ),
        409 => AttendanceException(
          AttendanceErrorKind.conflict,
          _detail(response) ??
              'تعذر تنفيذ العملية بسبب تعارض في البيانات. حدّث البيانات وحاول مجدداً.',
        ),
        _ => AttendanceException(
          AttendanceErrorKind.unconfirmed,
          'حدث خطأ في الخادم (${response.statusCode}). حاول مجدداً.',
        ),
      };

  static const _noAnswer = AttendanceException(
    AttendanceErrorKind.unconfirmed,
    'تعذر الاتصال بالخادم. تحقق من الإنترنت وحاول مجدداً.',
  );

  static const _jsonHeaders = {'Content-Type': 'application/json'};

  /// The reason of a refusal, if a user can read it.
  String? _detail(http.Response response) {
    try {
      return describeDetail(detailOf(utf8.decode(response.bodyBytes)));
    } catch (_) {
      return null;
    }
  }

  Map<String, String> _dateQuery({DateTime? from, DateTime? to}) => {
    if (from != null) 'from': _dateOnly(from),
    if (to != null) 'to': _dateOnly(to),
  };

  String _dateOnly(DateTime value) =>
      '${value.year.toString().padLeft(4, '0')}-'
      '${value.month.toString().padLeft(2, '0')}-'
      '${value.day.toString().padLeft(2, '0')}';
}

int? _asInt(dynamic value) {
  if (value is int) return value;
  if (value is String) return int.tryParse(value);
  return null;
}

DateTime? _asDateTime(dynamic value) =>
    value is String ? DateTime.tryParse(value) : null;
