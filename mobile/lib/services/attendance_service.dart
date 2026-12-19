import 'dart:convert';

import 'api_client.dart';
import 'api_config.dart';

class AttendanceRecord {
  const AttendanceRecord({
    required this.id,
    required this.employeeId,
    required this.employeeNumber,
    required this.employeeName,
    required this.branchId,
    required this.checkedInAt,
    required this.checkedOutAt,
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
  final String? actualHours;
  final String? approvedHours;
  final int? approvedByUserId;
  final DateTime? approvedAt;
  final String? hourlyWageIls;
  final String? earnedIls;

  bool get isOpen => checkedOutAt == null;
  bool get isApproved => approvedHours != null;

  factory AttendanceRecord.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['attendance_id']);
    final employeeId = _asInt(json['user_id']);
    final employeeNumber = _asInt(json['employee_number']);
    final employeeName = json['employee_name'];
    final branchId = _asInt(json['branch_id']);
    final checkedInAt = _asDateTime(json['checked_in_at']);
    if (id == null ||
        employeeId == null ||
        employeeNumber == null ||
        employeeName is! String ||
        branchId == null ||
        checkedInAt == null) {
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
      actualHours: json['actual_hours']?.toString(),
      approvedHours: json['approved_hours']?.toString(),
      approvedByUserId: _asInt(json['approved_by_user_id']),
      approvedAt: _asDateTime(json['approved_at']),
      hourlyWageIls: json['hourly_wage_ils']?.toString(),
      earnedIls: json['earned_ils']?.toString(),
    );
  }
}

class AttendanceQrCode {
  const AttendanceQrCode({
    required this.branchId,
    required this.payload,
    required this.expiresAt,
  });

  final int branchId;
  final String payload;
  final DateTime expiresAt;

  factory AttendanceQrCode.fromJson(Map<String, dynamic> json) {
    final branchId = _asInt(json['branch_id']);
    final payload = json['qr_payload'];
    final expiresAt = _asDateTime(json['expires_at']);
    if (branchId == null ||
        payload is! String ||
        payload.isEmpty ||
        expiresAt == null) {
      throw const FormatException('استجابة رمز QR غير صالحة.');
    }
    return AttendanceQrCode(
      branchId: branchId,
      payload: payload,
      expiresAt: expiresAt,
    );
  }
}

class AttendanceService {
  AttendanceService({ApiClient? apiClient})
    : _apiClient = apiClient ?? ApiClient();

  final ApiClient _apiClient;

  Future<AttendanceRecord> checkIn(String qrPayload) async {
    final response = await _apiClient.post(
      Uri.parse('${ApiConfig.attendanceEndpoint}/check-in'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({'qr_payload': qrPayload}),
    );
    return _recordResponse(response.body, response.statusCode, 201);
  }

  Future<AttendanceQrCode> createQrCode(int branchId) async {
    final response = await _apiClient.post(
      Uri.parse('${ApiConfig.attendanceEndpoint}/qr-code'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({'branch_id': branchId}),
    );
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw Exception(_errorMessage(decoded, 'تعذر إنشاء رمز الحضور.'));
    }
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('استجابة رمز QR من الخادم غير صالحة.');
    }
    return AttendanceQrCode.fromJson(decoded);
  }

  Future<AttendanceRecord> checkOut() async {
    final response = await _apiClient.post(
      Uri.parse('${ApiConfig.attendanceEndpoint}/check-out'),
    );
    return _recordResponse(response.body, response.statusCode, 200);
  }

  Future<List<AttendanceRecord>> getMyAttendance({
    DateTime? from,
    DateTime? to,
  }) => _getList(
    Uri.parse('${ApiConfig.attendanceEndpoint}/me').replace(
      queryParameters: _dateQuery(from: from, to: to),
    ),
  );

  Future<List<AttendanceRecord>> getAttendance({
    int? branchId,
    int? employeeId,
    DateTime? from,
    DateTime? to,
  }) {
    final query = _dateQuery(from: from, to: to);
    if (branchId != null) query['branch_id'] = '$branchId';
    if (employeeId != null) query['user_id'] = '$employeeId';
    return _getList(
      Uri.parse(ApiConfig.attendanceEndpoint).replace(queryParameters: query),
    );
  }

  Future<AttendanceRecord> approve(int attendanceId, String hours) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.attendanceEndpoint}/$attendanceId/approval'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({'approved_hours': hours}),
    );
    return _recordResponse(response.body, response.statusCode, 200);
  }

  Future<List<AttendanceRecord>> _getList(Uri uri) async {
    final response = await _apiClient.get(uri);
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw Exception(_errorMessage(decoded, 'تعذر تحميل سجلات الدوام.'));
    }
    if (decoded is! List) {
      throw const FormatException('قائمة الدوام من الخادم غير صالحة.');
    }
    return decoded.map((item) {
      if (item is! Map<String, dynamic>) {
        throw const FormatException('بيانات سجل الدوام غير صالحة.');
      }
      return AttendanceRecord.fromJson(item);
    }).toList();
  }

  AttendanceRecord _recordResponse(
    String body,
    int statusCode,
    int expectedStatus,
  ) {
    final decoded = _decode(body);
    if (statusCode != expectedStatus) {
      throw Exception(_errorMessage(decoded, 'تعذر حفظ سجل الدوام.'));
    }
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('استجابة سجل الدوام من الخادم غير صالحة.');
    }
    return AttendanceRecord.fromJson(decoded);
  }

  Map<String, String> _dateQuery({DateTime? from, DateTime? to}) => {
    if (from != null) 'from': _dateOnly(from),
    if (to != null) 'to': _dateOnly(to),
  };

  String _dateOnly(DateTime value) =>
      '${value.year.toString().padLeft(4, '0')}-'
      '${value.month.toString().padLeft(2, '0')}-'
      '${value.day.toString().padLeft(2, '0')}';

  dynamic _decode(String body) {
    try {
      return jsonDecode(body);
    } on FormatException {
      throw const FormatException('استجابة الخادم غير صالحة.');
    }
  }

  String _errorMessage(dynamic decoded, String fallback) {
    final detail = decoded is Map ? decoded['detail'] : null;
    if (detail is String) return detail;
    if (detail is List) {
      final messages = detail
          .whereType<Map>()
          .map((item) => item['msg'])
          .whereType<String>()
          .toSet()
          .toList();
      if (messages.isNotEmpty) return messages.join('\n');
    }
    return fallback;
  }
}

int? _asInt(dynamic value) {
  if (value is int) return value;
  if (value is String) return int.tryParse(value);
  return null;
}

DateTime? _asDateTime(dynamic value) =>
    value is String ? DateTime.tryParse(value) : null;
