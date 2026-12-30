import 'dart:convert';

import 'package:http/http.dart' as http;

import '../session_context.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'transfer_service.dart' show TransferView;

class PayoutAuthorizationException implements Exception {
  const PayoutAuthorizationException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// A request to pay a transfer once at another branch than the receiving one,
/// exactly as the backend describes it. It names no customer and no amount.
class PayoutAuthorization {
  const PayoutAuthorization({
    required this.id,
    required this.transactionId,
    required this.reference,
    required this.receivingBranchId,
    required this.receivingBranchName,
    required this.payoutBranchId,
    required this.payoutBranchName,
    required this.status,
    required this.reason,
    required this.requestedBy,
    required this.requestedAt,
    required this.decidedBy,
    required this.decidedAt,
    required this.decisionReason,
    required this.expiresAt,
  });

  factory PayoutAuthorization.fromJson(Map<String, dynamic> json) {
    DateTime? time(String key) =>
        json[key] == null ? null : DateTime.parse(json[key] as String);
    return PayoutAuthorization(
      id: json['authorization_id'] as int,
      transactionId: json['transaction_id'] as int,
      reference: json['transfer_reference'] as String,
      receivingBranchId: json['receiving_branch_id'] as int,
      receivingBranchName: json['receiving_branch_name'] as String,
      payoutBranchId: json['payout_branch_id'] as int,
      payoutBranchName: json['payout_branch_name'] as String,
      status: json['status'] as String,
      reason: json['reason'] as String,
      requestedBy: json['requested_by_name'] as String,
      requestedAt: time('requested_at')!,
      decidedBy: json['decided_by_name'] as String?,
      decidedAt: time('decided_at'),
      decisionReason: json['decision_reason'] as String?,
      expiresAt: time('expires_at'),
    );
  }

  /// Every status the backend knows, with its label.
  static const statusLabels = {
    'pending': 'بانتظار الموافقة',
    'approved': 'موافقة سارية',
    'rejected': 'مرفوض',
    'used': 'استُخدمت الموافقة',
    'expired': 'انتهت صلاحية الموافقة',
    'invalid': 'لم يعد صالحاً',
  };

  final int id, transactionId, receivingBranchId, payoutBranchId;
  final String reference, receivingBranchName, payoutBranchName;
  final String status, reason, requestedBy;
  final DateTime requestedAt;
  final String? decidedBy, decisionReason;
  final DateTime? decidedAt, expiresAt;

  bool get isPending => status == 'pending';
  bool get isApproved => status == 'approved';
  String get statusLabel => statusLabels[status] ?? status;

  /// The signed-in user's branch has to decide, rather than having asked.
  bool get isIncoming => FinExSession.branchId == '$receivingBranchId';
  bool get isOutgoing => FinExSession.branchId == '$payoutBranchId';
}

/// Every rule is the backend's: who may ask, who decides, how long an approval
/// lasts and that it pays once. It offers no cancellation of a request.
class PayoutAuthorizationService {
  PayoutAuthorizationService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  static const pageSize = 100;

  final ApiClient _api;

  /// Newest first: what the user's branch asked for and, for its manager, what
  /// other branches ask of it.
  Future<List<PayoutAuthorization>> list({String? status, int skip = 0}) =>
      _send(
        () => _api.get(
          Uri.parse(ApiConfig.payoutAuthorizationsEndpoint).replace(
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
  Future<List<PayoutAuthorization>> awaitingDecision() async {
    final waiting = <int, PayoutAuthorization>{};
    for (var skip = 0; ; skip += pageSize) {
      final page = await list(status: 'pending', skip: skip);
      for (final item in page) {
        if (item.isIncoming) waiting[item.id] = item;
      }
      if (page.length < pageSize) return waiting.values.toList();
    }
  }

  /// The newest request of the own branch for [transfer]: the one that decides
  /// whether the branch may pay it.
  Future<PayoutAuthorization?> latestFor(TransferView transfer) async {
    // No request is older than its transfer; the day allows for time zones.
    final oldest = transfer.createdAt.subtract(const Duration(days: 1));
    for (var skip = 0; ; skip += pageSize) {
      final page = await list(skip: skip);
      for (final item in page) {
        if (item.transactionId == transfer.transactionId && item.isOutgoing) {
          return item;
        }
      }
      if (page.length < pageSize || page.last.requestedAt.isBefore(oldest)) {
        return null;
      }
    }
  }

  Future<PayoutAuthorization> request(String reference, String reason) =>
      _post('', {'transfer_reference': reference, 'reason': reason});

  Future<PayoutAuthorization> approve(int id, {String? reason}) =>
      _post('/$id/approve', {'reason': ?reason});

  Future<PayoutAuthorization> reject(int id, String reason) =>
      _post('/$id/reject', {'reason': reason});

  Future<PayoutAuthorization> _post(String path, Map<String, String> body) =>
      _send(
        () => _api.post(
          Uri.parse('${ApiConfig.payoutAuthorizationsEndpoint}$path'),
          body: body,
        ),
        _parse,
      );

  static PayoutAuthorization _parse(dynamic data) =>
      PayoutAuthorization.fromJson(Map<String, dynamic>.from(data as Map));

  static Future<T> _send<T>(
    Future<http.Response> Function() request,
    T Function(dynamic data) parse,
  ) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw PayoutAuthorizationException(describeApiError(error));
    }
    dynamic data;
    try {
      data = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode == 200 || response.statusCode == 201) {
        return parse(data);
      }
    } catch (_) {
      throw const PayoutAuthorizationException('استجابة غير صالحة من الخادم.');
    }
    throw PayoutAuthorizationException(
      ApiFailure(
        data,
        'رفض الخادم الطلب (${response.statusCode}).',
      ).message,
    );
  }
}
