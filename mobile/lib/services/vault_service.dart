import 'dart:convert';

import 'package:http/http.dart' as http;

import '../session_context.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'cashbox_service.dart' show CashboxStatement;
import 'pending_operation_store.dart';
import 'transfer_service.dart'
    show
        PendingOperationExists,
        TransferException,
        TransferKeyConflict,
        TransferOutcomeUnknown,
        TransferRejected;
import 'voucher_service.dart' show ExpenseBalance;

export 'transfer_service.dart' show TransferException, TransferRejected;
export 'voucher_service.dart' show ExpenseBalance;

/// What the vault of the branch holds in one currency. [id] names its cashbox.
typedef VaultBalance = ({int id, ExpenseBalance balance});

/// Cash between the vault of the branch and the cashbox of an employee.
/// Amounts stay decimal strings.
class VaultRequest {
  VaultRequest.fromJson(Map<String, dynamic> json)
    : id = json['request_id'] as int,
      fromVault = json['direction'] == 'from_vault',
      money = '${json['amount']} ${json['currency_code']}',
      notes = json['notes'] as String?,
      status = json['status'] as String,
      requestedBy = json['requested_by_name'] as String,
      createdAt = DateTime.parse(json['created_at'] as String),
      decidedBy = json['decided_by_name'] as String?,
      decidedAt = json['decided_at'] == null
          ? null
          : DateTime.parse(json['decided_at'] as String),
      reason = json['decision_reason'] as String?,
      voucherId = json['journal_entry_id'] as int?;

  final int id;
  final bool fromVault;
  final String money, status, requestedBy;
  final DateTime createdAt;
  final String? notes, decidedBy, reason;
  final DateTime? decidedAt;

  /// Null until the cash has moved.
  final int? voucherId;

  static const statusLabels = {
    'pending': 'بانتظار موافقة مدير الفرع',
    'approved': 'نُفّذ',
    'rejected': 'مرفوض',
    'cancelled': 'ملغى',
  };

  bool get isPending => status == 'pending';
  String get statusLabel => statusLabels[status] ?? status;
  String get title => fromVault ? 'تغذية من الخزنة' : 'إعادة إلى الخزنة';
}

/// Serves the vault. As with an expense, what was sent without an answer is
/// kept on the device and only repeated with its own key, so that cash never
/// moves twice.
class VaultService {
  VaultService({ApiClient? apiClient, PendingOperationStore? store})
    : _api = apiClient ?? ApiClient(),
      _store = store ?? PendingOperationStore(name: 'pending_vault_operations');

  final ApiClient _api;
  final PendingOperationStore _store;

  static const int pageSize = 50;

  /// One at a time, whichever screen sends it.
  static bool _sending = false;

  static const _requests = '${ApiConfig.vaultEndpoint}/requests';

  /// Only for managers and whoever manages cashboxes.
  Future<List<VaultBalance>> balances() => _call(
    () => _api.get(Uri.parse(ApiConfig.vaultEndpoint)),
    (data) => [
      for (final item in (data as Map)['balances'] as List)
        (
          id: (item as Map)['cashbox_id'] as int,
          balance: ExpenseBalance.fromJson(_map(item)),
        ),
    ],
  );

  /// The own cashbox.
  Future<List<ExpenseBalance>> ownBalances() => _call(
    () => _api.get(Uri.parse(ApiConfig.cashboxBalancesEndpoint)),
    (data) => [
      for (final item in (data as Map)['balances'] as List)
        ExpenseBalance.fromJson(_map(item)),
    ],
  );

  Future<CashboxStatement> statement({
    String? currencyCode,
    DateTime? from,
    DateTime? to,
    int skip = 0,
  }) => _call(
    () => _api.get(
      Uri.parse('${ApiConfig.vaultEndpoint}/statement').replace(
        queryParameters: {
          'currency_code': ?currencyCode,
          if (from != null) 'created_from': from.toUtc().toIso8601String(),
          if (to != null) 'created_to': to.toUtc().toIso8601String(),
          'skip': '$skip',
          'limit': '$pageSize',
        },
      ),
    ),
    (data) => CashboxStatement.fromJson(_map(data)),
  );

  /// Newest first: for a manager those of the branch, else the own ones.
  Future<List<VaultRequest>> requests({String? status, int? beforeId}) => _call(
    () => _api.get(
      Uri.parse(_requests).replace(
        queryParameters: {
          'status': ?status,
          if (beforeId != null) 'before_id': '$beforeId',
          'limit': '$pageSize',
        },
      ),
    ),
    (data) => [
      for (final item in data as List) VaultRequest.fromJson(_map(item)),
    ],
  );

  /// The server decides a request once, so these need no key.
  Future<VaultRequest> decide(int id, {required bool approve, String? reason}) =>
      _call(
        () => _api.post(
          Uri.parse('$_requests/$id/decision'),
          body: {
            'decision': approve ? 'approve' : 'reject',
            'reason': ?reason,
          },
        ),
        (data) => VaultRequest.fromJson(_map(data)),
      );

  Future<VaultRequest> cancel(int id) => _call(
    () => _api.post(Uri.parse('$_requests/$id/cancel'), body: const {}),
    (data) => VaultRequest.fromJson(_map(data)),
  );

  /// Asks for a movement; a manager's is done when this returns.
  Future<VaultRequest> request({
    required bool fromVault,
    required int currencyId,
    required String amount,
    String? notes,
    required String summary,
  }) async => VaultRequest.fromJson(
    await _create(TransferOperationType.vaultRequest, {
      'direction': fromVault ? 'from_vault' : 'to_vault',
      'currency_id': currencyId,
      'amount': amount,
      'notes': ?notes,
    }, summary),
  );

  /// New owner capital, straight into the vault.
  Future<void> depositCapital({
    required int vaultId,
    required String amount,
    String? notes,
    required String summary,
  }) => _create(TransferOperationType.vaultCapital, {
    'cashbox_id': vaultId,
    'amount': amount,
    'notes': ?notes,
  }, summary);

  /// What was sent without an answer, if anything.
  Future<PendingOperation?> unconfirmed() async {
    final user = FinExSession.username;
    if (user == null || _sending) return null;
    return (await _store.load(user)).firstOrNull;
  }

  /// Repeats it with its original key and data.
  Future<void> retry(PendingOperation operation) =>
      _exclusively((user) => _send(user, operation, firstAttempt: false));

  /// Drops one whose key was refused, after the user checked the vouchers.
  Future<void> dismissRefused(PendingOperation operation) async {
    if (!operation.keyRefused) {
      throw StateError('Only an operation with a refused key can be dismissed');
    }
    await _store.remove(FinExSession.username!, operation.key);
  }

  Future<Map<String, dynamic>> _create(
    TransferOperationType type,
    Map<String, dynamic> payload,
    String summary,
  ) => _exclusively((user) async {
    final PendingOperation operation;
    try {
      if ((await _store.load(user)).isNotEmpty) {
        throw const PendingOperationExists();
      }
      final key = newUuid();
      operation = PendingOperation(
        key: key,
        type: type,
        reference: key,
        payload: {
          ...payload,
          // This older route takes the key in its body.
          if (type == TransferOperationType.vaultCapital) 'idempotency_key': key,
        },
        summary: summary,
        createdAt: DateTime.now(),
      );
      await _store.save(user, operation);
    } on TransferException {
      rethrow;
    } catch (_) {
      throw const TransferRejected(
        'تعذر حفظ مفتاح العملية على الجهاز، لذلك لم يُرسل أي طلب.',
      );
    }
    return _send(user, operation, firstAttempt: true);
  });

  static Future<Map<String, dynamic>> _exclusively(
    Future<Map<String, dynamic>> Function(String user) action,
  ) async {
    final user = FinExSession.username;
    if (user == null) {
      throw const TransferRejected(
        'انتهت الجلسة. سجّل الدخول ثم أعد المحاولة.',
      );
    }
    if (_sending) throw const PendingOperationExists();
    _sending = true;
    try {
      return await action(user);
    } finally {
      _sending = false;
    }
  }

  Future<Map<String, dynamic>> _send(
    String user,
    PendingOperation operation, {
    required bool firstAttempt,
  }) async {
    Never unknown(String message) =>
        throw TransferOutcomeUnknown(operation, message);

    // One that is left over is harmless: a retry only replays it.
    Future<void> forget() async {
      try {
        await _store.remove(user, operation.key);
      } catch (_) {}
    }

    // A refusal from before the server looks at the key says nothing about an
    // earlier attempt, so it is final only for the first one.
    Future<Never> refusedEarly(String message) async {
      if (!firstAttempt) unknown(message);
      await forget();
      throw TransferRejected(message);
    }

    final http.Response response;
    try {
      response = await _api.post(
        Uri.parse(
          operation.type == TransferOperationType.vaultRequest
              ? _requests
              : '${ApiConfig.baseUrl}/cashboxes/deposits/owner-capital',
        ),
        headers: {'Idempotency-Key': operation.key},
        body: operation.payload,
      );
    } on NetworkError {
      unknown('انقطع الاتصال قبل وصول رد الخادم. نتيجة العملية غير مؤكدة.');
    } on TimeoutError {
      unknown('انتهت مهلة انتظار الخادم. نتيجة العملية غير مؤكدة.');
    } on ApiClientException catch (error) {
      return refusedEarly(describeApiError(error));
    } catch (_) {
      unknown('حدث خطأ أثناء الإرسال. نتيجة العملية غير مؤكدة.');
    }

    final status = response.statusCode;
    if (status >= 200 && status < 300) {
      final Map<String, dynamic> answer;
      try {
        answer = _map(jsonDecode(utf8.decode(response.bodyBytes)));
      } catch (_) {
        unknown('وصل رد غير مكتمل من الخادم. نتيجة العملية غير مؤكدة.');
      }
      await forget();
      return answer;
    }
    if (response.headers['idempotency-status'] == 'conflict') {
      final refused = operation.refused();
      try {
        await _store.save(user, refused);
      } catch (_) {
        // Unchanged; a retry reports the conflict again.
      }
      throw TransferKeyConflict(refused);
    }
    if (status == 409) {
      // The server checked the key first and then rolled the movement back.
      await forget();
      throw TransferRejected(_detail(response));
    }
    if (const {400, 401, 403, 404, 405, 422}.contains(status)) {
      return refusedEarly(_detail(response));
    }
    unknown('تعذر على الخادم إكمال الطلب ($status). نتيجة العملية غير مؤكدة.');
  }

  Future<T> _call<T>(
    Future<http.Response> Function() send,
    T Function(dynamic data) parse,
  ) async {
    final http.Response response;
    try {
      response = await send();
    } on ApiClientException catch (error) {
      throw TransferRejected(describeApiError(error));
    }
    if (response.statusCode != 200) throw TransferRejected(_detail(response));
    try {
      return parse(jsonDecode(utf8.decode(response.bodyBytes)));
    } catch (_) {
      throw const TransferRejected('استجابة غير صالحة من الخادم.');
    }
  }
}

Map<String, dynamic> _map(Object? value) =>
    Map<String, dynamic>.from(value as Map);

String _detail(http.Response response) {
  Object? body;
  try {
    body = jsonDecode(utf8.decode(response.bodyBytes));
  } catch (_) {
    body = null;
  }
  return ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message;
}
