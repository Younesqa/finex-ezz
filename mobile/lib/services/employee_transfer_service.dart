import 'dart:convert';

import 'package:http/http.dart' as http;

import '../session_context.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

/// A request to move an employee to another branch, as the backend describes it.
class EmployeeTransfer {
  const EmployeeTransfer({
    required this.id,
    required this.employeeName,
    required this.fromBranchId,
    required this.fromBranchName,
    required this.toBranchId,
    required this.toBranchName,
    required this.reason,
    required this.requestedBy,
    required this.createdAt,
    required this.status,
    required this.decidedBy,
    required this.decidedAt,
  });

  factory EmployeeTransfer.fromJson(Map<String, dynamic> json) =>
      EmployeeTransfer(
        id: json['request_id'] as int,
        employeeName: json['employee_name'] as String,
        fromBranchId: json['from_branch_id'] as int,
        fromBranchName: json['from_branch_name'] as String,
        toBranchId: json['to_branch_id'] as int,
        toBranchName: json['to_branch_name'] as String,
        reason: json['reason'] as String,
        requestedBy: json['requested_by_name'] as String,
        createdAt: DateTime.parse(json['created_at'] as String),
        status: json['status'] as String,
        decidedBy: json['decided_by_name'] as String?,
        decidedAt: json['decided_at'] == null
            ? null
            : DateTime.parse(json['decided_at'] as String),
      );

  /// Every status the backend knows, with its label.
  static const statusLabels = {
    'pending': 'بانتظار الموافقة',
    'approved': 'تمت الموافقة',
    'rejected': 'مرفوض',
    'cancelled': 'ملغى',
    'invalid': 'لم يعد صالحاً',
  };

  final int id, fromBranchId, toBranchId;
  final String employeeName, fromBranchName, toBranchName;
  final String reason, requestedBy, status;
  final String? decidedBy;
  final DateTime createdAt;
  final DateTime? decidedAt;

  bool get isPending => status == 'pending';
  String get statusLabel => statusLabels[status] ?? status;

  /// The own branch receives the employee and decides.
  bool get isIncoming => FinExSession.branchId == '$toBranchId';
}

/// Every rule is the backend's: who may ask, decide and cancel, and that a
/// request is decided once.
class EmployeeTransferService {
  EmployeeTransferService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  static const pageSize = 100;

  final ApiClient _api;

  /// From and to the manager's branch together, newest first.
  Future<List<EmployeeTransfer>> list({String? status, int skip = 0}) => _send(
    () => _api.get(
      Uri.parse(ApiConfig.employeeTransfersEndpoint).replace(
        queryParameters: {
          'status': ?status,
          'skip': '$skip',
          'limit': '$pageSize',
        },
      ),
    ),
    (data) => [for (final item in data as List) _parse(item)],
  );

  /// All requests that wait for a decision of the signed-in manager.
  Future<List<EmployeeTransfer>> awaitingDecision() async {
    final waiting = <int, EmployeeTransfer>{};
    for (var skip = 0; ; skip += pageSize) {
      final page = await list(status: 'pending', skip: skip);
      for (final item in page) {
        if (item.isIncoming) waiting[item.id] = item;
      }
      if (page.length < pageSize) return waiting.values.toList();
    }
  }

  Future<EmployeeTransfer> request({
    required int employeeId,
    required int toBranchId,
    required String reason,
  }) => _post('', {
    'user_id': employeeId,
    'to_branch_id': toBranchId,
    'reason': reason,
  });

  Future<EmployeeTransfer> approve(int id) => _post('/$id/approve');
  Future<EmployeeTransfer> reject(int id) => _post('/$id/reject');
  Future<EmployeeTransfer> cancel(int id) => _post('/$id/cancel');

  Future<EmployeeTransfer> _post(String path, [Map<String, dynamic>? body]) =>
      _send(
        () => _api.post(
          Uri.parse('${ApiConfig.employeeTransfersEndpoint}$path'),
          body: body,
        ),
        _parse,
      );

  static EmployeeTransfer _parse(dynamic data) =>
      EmployeeTransfer.fromJson(Map<String, dynamic>.from(data as Map));

  /// Throws an [ApiClientException] or an [ApiFailure]; see [errorMessage].
  static Future<T> _send<T>(
    Future<http.Response> Function() request,
    T Function(dynamic data) parse,
  ) async {
    final response = await request();
    final dynamic data;
    try {
      data = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode == 200 || response.statusCode == 201) {
        return parse(data);
      }
    } catch (_) {
      throw const FormatException('استجابة غير صالحة من الخادم.');
    }
    throw ApiFailure(data, 'رفض الخادم الطلب (${response.statusCode}).');
  }
}
