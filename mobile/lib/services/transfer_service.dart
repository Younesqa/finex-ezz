import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../session_context.dart';
import '../transfer_store.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'pending_operation_store.dart';

export 'api_errors.dart' show describeApiError;
export 'pending_operation_store.dart'
    show PendingOperation, PendingOperationStore, TransferOperationType;

/// How a branch manager set the fee of the branch's transfers.
enum TransferFeeType {
  fixed,
  percent;

  /// The fee of [amountCents], rounded as the backend rounds. [value] is in
  /// hundredths: of the currency, or of a percent.
  int feeFor(int amountCents, int value) => switch (this) {
    fixed => value,
    percent =>
      ((BigInt.from(amountCents) * BigInt.from(value) + BigInt.from(5000)) ~/
              BigInt.from(10000))
          .toInt(),
  };
}

class TransferCurrency {
  const TransferCurrency({
    required this.id,
    required this.code,
    required this.available,
    this.feeType,
    this.feeValue,
  });

  final int id;
  final String code;

  /// False while the system has no accounting valuation rate for it.
  final bool available;

  /// Set by the manager of the branch. Null: the employee enters the fee.
  final TransferFeeType? feeType;
  final String? feeValue;

  /// The fee of a transfer of [amountCents], or null when it is entered.
  int? feeFor(int amountCents) =>
      feeType?.feeFor(amountCents, parseCents(feeValue!)!);

  String get feeLabel => switch (feeType) {
    TransferFeeType.fixed => 'ثابتة: $feeValue $code لكل حوالة',
    TransferFeeType.percent => 'مئوية: $feeValue% من مبلغ الحوالة',
    null => 'يدوية: يُدخلها الموظف',
  };

  factory TransferCurrency.fromJson(Map<String, dynamic> json) =>
      TransferCurrency(
        id: json['currency_id'] as int,
        code: json['currency_code'] as String,
        available: json['available'] as bool,
        feeType: json['fee_type'] == null
            ? null
            : TransferFeeType.values.byName(json['fee_type'] as String),
        feeValue: json['fee_type'] == null ? null : _money(json['fee_value']),
      );
}

/// A transfer exactly as the backend describes it. Amounts stay decimal strings.
class TransferView {
  const TransferView({
    required this.transactionId,
    required this.reference,
    required this.status,
    required this.payoutStatus,
    required this.amount,
    required this.fee,
    required this.currencyCode,
    required this.senderName,
    required this.beneficiaryName,
    required this.beneficiaryPhone,
    required this.beneficiaryCity,
    required this.beneficiaryDocumentLast4,
    required this.sendingBranchId,
    required this.sendingBranchName,
    required this.receivingBranchId,
    required this.receivingBranchName,
    required this.createdAt,
    required this.paidAt,
    required this.cashboxIds,
    this.approvalStatus,
    this.qrToken,
    this.cancelReason,
    this.canCancel = false,
  });

  final int transactionId;
  final String reference, status, payoutStatus, amount, fee, currencyCode;
  final String? senderName, beneficiaryName, beneficiaryPhone;
  final String? beneficiaryCity, beneficiaryDocumentLast4;
  final int sendingBranchId;
  final String sendingBranchName;
  final int? receivingBranchId;
  final String? receivingBranchName;
  final DateTime createdAt;
  final DateTime? paidAt;

  /// The employee's own cashbox in this currency.
  final List<int> cashboxIds;

  /// Null when the transfer needed no approval of a manager.
  final String? approvalStatus;

  /// What the QR code holds, if the backend still knows it.
  final String? qrToken;

  /// Known to the sending branch only.
  final String? cancelReason;

  /// Whether the server lets the signed-in user cancel it now.
  final bool canCancel;

  String get total => formatCents(parseCents(amount)! + parseCents(fee)!);
  bool get awaitsApproval => status == 'pending' && approvalStatus == 'pending';
  bool get awaitsCollection => status == 'pending' && !awaitsApproval;
  bool get isRejected => status == 'rejected';
  bool get isCancelled => status == 'cancelled';
  bool get isPaid => payoutStatus == 'paid';
  bool get awaitsPayout => status == 'approved' && payoutStatus == 'pending';

  String get statusLabel => switch (status) {
    'pending' when awaitsApproval => 'بانتظار موافقة مدير الفرع',
    'pending' => 'بانتظار التحصيل من المرسل',
    'rejected' => 'رفضها مدير الفرع',
    'cancelled' => 'ملغاة',
    'approved' when payoutStatus == 'pending' => 'محصّلة وبانتظار الصرف',
    'completed' => 'مصروفة للمستفيد',
    _ => status,
  };

  factory TransferView.fromJson(Map<String, dynamic> json) => TransferView(
    transactionId: json['transaction_id'] as int,
    reference: json['transfer_reference'] as String,
    status: json['transaction_status'] as String,
    payoutStatus: json['payout_status'] as String,
    amount: _money(json['amount']),
    fee: _money(json['fee_amount']),
    currencyCode: json['currency_code'] as String,
    senderName: json['sender_name'] as String?,
    beneficiaryName: json['beneficiary_name'] as String?,
    beneficiaryPhone: json['beneficiary_phone'] as String?,
    beneficiaryCity: json['beneficiary_city'] as String?,
    beneficiaryDocumentLast4: json['beneficiary_document_last4'] as String?,
    sendingBranchId: json['sending_branch_id'] as int,
    sendingBranchName: json['sending_branch_name'] as String,
    receivingBranchId: json['receiving_branch_id'] as int?,
    receivingBranchName: json['receiving_branch_name'] as String?,
    createdAt: DateTime.parse(json['created_at'] as String).toLocal(),
    paidAt: json['paid_at'] == null
        ? null
        : DateTime.parse(json['paid_at'] as String).toLocal(),
    cashboxIds: (json['cashbox_ids'] as List).cast<int>(),
    approvalStatus: json['approval_status'] as String?,
    qrToken: json['qr_token'] as String?,
    cancelReason: json['cancel_reason'] as String?,
    canCancel: json['can_cancel'] == true,
  );
}

/// An employee's large transfer and what a manager of the branch decided.
class TransferApproval {
  TransferApproval.fromJson(Map<String, dynamic> json)
    : transfer = TransferView.fromJson(json),
      status = json['approval_status'] as String,
      amountUsd = double.parse('${json['amount_usd']}').toStringAsFixed(2),
      requestedBy = json['requested_by_name'] as String,
      requestedAt = DateTime.parse(json['requested_at'] as String),
      reviewedBy = json['reviewed_by_name'] as String?,
      reviewedAt = json['reviewed_at'] == null
          ? null
          : DateTime.parse(json['reviewed_at'] as String),
      reviewNotes = json['review_notes'] as String?;

  static const statusLabels = {
    'pending': 'بانتظار الموافقة',
    'approved': 'تمت الموافقة',
    'rejected': 'مرفوضة',
  };

  final TransferView transfer;
  final String status, amountUsd, requestedBy;
  final DateTime requestedAt;
  final String? reviewedBy, reviewNotes;
  final DateTime? reviewedAt;

  bool get isPending => status == 'pending';
  /// The employee may have cancelled the transfer before the decision.
  String get statusLabel => transfer.isCancelled
      ? transfer.statusLabel
      : statusLabels[status] ?? status;
}

class CreateTransferRequest {
  const CreateTransferRequest({
    required this.customerId,
    required this.beneficiaryId,
    required this.currencyId,
    required this.receivingBranchId,
    required this.amount,
    required this.fee,
    required this.summary,
  });

  final int customerId, beneficiaryId, currencyId, receivingBranchId;
  final String amount, fee;

  /// Shown to the employee if the result stays unknown. Not sent.
  final String summary;

  Map<String, dynamic> toJson() => {
    'customer_id': customerId,
    'beneficiary_id': beneficiaryId,
    'currency_id': currencyId,
    'receiving_branch_id': receivingBranchId,
    'amount': _money(amount),
    'fee_amount': _money(fee),
  };
}

/// A result confirmed by the backend, either new or replayed for the same key.
class TransferOutcome {
  const TransferOutcome({
    required this.type,
    required this.transfer,
    this.qrToken,
    this.journalEntryId,
  });

  final TransferOperationType type;
  final TransferView transfer;
  final String? qrToken;
  final int? journalEntryId;

  factory TransferOutcome.fromJson(
    TransferOperationType type,
    Map<String, dynamic> json,
  ) => TransferOutcome(
    type: type,
    transfer: TransferView.fromJson(
      Map<String, dynamic>.from(json['transfer'] as Map),
    ),
    qrToken: json['qr_token'] as String?,
    journalEntryId: type == TransferOperationType.create
        ? null
        : json['journal_entry_id'] as int,
  );
}

sealed class TransferException implements Exception {
  const TransferException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// The operation was certainly not executed; a new attempt gets a new key.
class TransferRejected extends TransferException {
  const TransferRejected(super.message);
}

/// The operation may have been executed. Only the same key may be retried.
class TransferOutcomeUnknown extends TransferException {
  const TransferOutcomeUnknown(this.operation, super.message);

  final PendingOperation operation;
}

/// The backend refused the key because it belongs to a different request.
class TransferKeyConflict extends TransferException {
  const TransferKeyConflict(this.operation)
    : super(
        'رفض الخادم مفتاح العملية لأنه مرتبط ببيانات مختلفة. '
        'راجع أرشيف الحوالات قبل إعادة العملية.',
      );

  final PendingOperation operation;
}

/// An earlier operation must be settled before a different one starts.
class PendingOperationExists extends TransferException {
  const PendingOperationExists()
    : super('توجد عملية سابقة لم تتأكد نتيجتها. أعد محاولتها أولاً.');
}

class _Running {
  const _Running(this.payload, this.result);

  final String payload;
  final Future<TransferOutcome> result;
}

class TransferService {
  TransferService({
    ApiClient? apiClient,
    PendingOperationStore? store,
    String? Function()? currentUser,
  }) : _api = apiClient ?? ApiClient(),
       _store = store ?? PendingOperationStore(),
       _currentUser = currentUser ?? (() => FinExSession.username);

  final ApiClient _api;
  final PendingOperationStore _store;
  final String? Function() _currentUser;

  @visibleForTesting
  ApiClient get apiClientForTesting => _api;

  static const int listLimit = 100;

  /// Requests in progress. Shared by all instances so that repeated taps, even
  /// from different screens, join the running request instead of sending another.
  static final Map<String, _Running> _running = {};

  /// Keys being sent right now: stored already, but not yet of unknown result.
  static final Set<String> _sending = {};

  // ---- Financial operations -------------------------------------------------

  Future<TransferOutcome> create(CreateTransferRequest request) => _start(
    TransferOperationType.create,
    reference: null,
    payload: request.toJson(),
    summary: request.summary,
  );

  Future<TransferOutcome> collect(
    TransferView transfer,
    int cashboxId,
  ) => _start(
    TransferOperationType.collect,
    reference: '${transfer.transactionId}',
    payload: {'cashbox_id': cashboxId},
    summary:
        'تحصيل ${transfer.total} ${transfer.currencyCode} - ${transfer.reference}',
  );

  Future<TransferOutcome> payout(
    TransferView transfer,
    int cashboxId,
  ) => _start(
    TransferOperationType.payout,
    reference: '${transfer.transactionId}',
    payload: {'cashbox_id': cashboxId},
    summary:
        'صرف ${transfer.amount} ${transfer.currencyCode} - ${transfer.reference}',
  );

  /// Repeats a stored operation with its original key and payload.
  Future<TransferOutcome> retry(PendingOperation operation) => _start(
    operation.type,
    reference: operation.type == TransferOperationType.create
        ? null
        : operation.reference,
    payload: operation.payload,
    summary: operation.summary,
    resumeKey: operation.key,
  );

  /// Operations of this user whose result is unknown.
  Future<List<PendingOperation>> pending() async {
    final user = _currentUser();
    if (user == null) return [];
    return (await _store.load(user))
        .where((operation) => !_sending.contains(operation.key))
        .toList();
  }

  /// Drops an operation whose key was refused, after the employee checked it.
  Future<void> dismissRefused(PendingOperation operation) async {
    if (!operation.keyRefused) {
      throw StateError('Only an operation with a refused key can be dismissed');
    }
    await _store.remove(_currentUser()!, operation.key);
  }

  // Not async: the slot must be taken before anything can yield.
  Future<TransferOutcome> _start(
    TransferOperationType type, {
    required String? reference,
    required Map<String, dynamic> payload,
    required String summary,
    String? resumeKey,
  }) {
    final user = _currentUser();
    if (user == null) {
      return Future.error(
        const TransferRejected('انتهت الجلسة. سجّل الدخول ثم أعد المحاولة.'),
      );
    }
    final slot = '$user|${type.wireName}|${reference ?? ''}';
    final encoded = jsonEncode(payload);
    final running = _running[slot];
    if (running != null) {
      return running.payload == encoded
          ? running.result
          : Future.error(const PendingOperationExists());
    }
    final result = _execute(
      user,
      type,
      reference,
      payload,
      summary,
      resumeKey,
    ).whenComplete(() => _running.remove(slot));
    _running[slot] = _Running(encoded, result);
    return result;
  }

  Future<TransferOutcome> _execute(
    String user,
    TransferOperationType type,
    String? reference,
    Map<String, dynamic> payload,
    String summary,
    String? resumeKey,
  ) async {
    PendingOperation? earlier;
    try {
      for (final item in await _store.load(user)) {
        if (item.type == type &&
            (reference == null || item.reference == reference)) {
          earlier = item;
          break;
        }
      }
    } catch (_) {
      throw const TransferRejected(
        'تعذرت قراءة العمليات المعلّقة من التخزين الآمن. لم يُرسل أي طلب.',
      );
    }
    if (resumeKey != null && earlier?.key != resumeKey) {
      throw const TransferRejected(
        'هذه العملية لم تعد معلّقة. راجع أرشيف الحوالات.',
      );
    }
    if (earlier != null) {
      if (earlier.keyRefused) throw TransferKeyConflict(earlier);
      if (jsonEncode(earlier.payload) != jsonEncode(payload)) {
        throw const PendingOperationExists();
      }
      return _track(
        earlier.key,
        () => _send(user, earlier!, firstAttempt: false),
      );
    }

    final operation = PendingOperation(
      key: newUuid(),
      type: type,
      reference: reference ?? newUuid(),
      payload: payload,
      summary: summary,
      createdAt: DateTime.now(),
    );
    return _track(operation.key, () async {
      try {
        await _store.save(user, operation);
      } catch (_) {
        throw const TransferRejected(
          'تعذر حفظ مفتاح العملية على الجهاز، لذلك لم يُرسل أي طلب.',
        );
      }
      return _send(user, operation, firstAttempt: true);
    });
  }

  static Future<TransferOutcome> _track(
    String key,
    Future<TransferOutcome> Function() action,
  ) async {
    _sending.add(key);
    try {
      return await action();
    } finally {
      _sending.remove(key);
      PendingOperationStore.revision.value++;
    }
  }

  Future<TransferOutcome> _send(
    String user,
    PendingOperation operation, {
    required bool firstAttempt,
  }) async {
    Never unknown(String message) =>
        throw TransferOutcomeUnknown(operation, message);

    // Refusals issued before the backend looks at the key say nothing about an
    // earlier attempt, so they are final only for the first one.
    Future<Never> refusedEarly(String message) async {
      if (!firstAttempt) unknown(message);
      await _forget(user, operation);
      throw TransferRejected(message);
    }

    final http.Response response;
    try {
      response = await _api.post(
        Uri.parse(_path(operation)),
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
      final TransferOutcome outcome;
      try {
        outcome = TransferOutcome.fromJson(
          operation.type,
          Map<String, dynamic>.from(_decode(response) as Map),
        );
      } catch (_) {
        unknown('وصل رد غير مكتمل من الخادم. نتيجة العملية غير مؤكدة.');
      }
      await _forget(user, operation);
      if (operation.type == TransferOperationType.create) {
        recordIssuedTransfer(outcome.transfer);
      }
      return outcome;
    }
    if (response.headers['idempotency-status'] == 'conflict') {
      final refused = operation.refused();
      try {
        await _store.save(user, refused);
      } catch (_) {
        // The stored operation is unchanged; a retry reports the conflict again.
      }
      throw TransferKeyConflict(refused);
    }
    if (status == 400 || status == 409) {
      // The backend checked the key first and then rolled the operation back.
      await _forget(user, operation);
      throw TransferRejected(_detail(response));
    }
    if (status == 401 || status == 404 || status == 405) {
      return refusedEarly(_detail(response));
    }
    unknown('تعذر على الخادم إكمال الطلب ($status). نتيجة العملية غير مؤكدة.');
  }

  /// Best effort: a leftover operation is harmless, a retry only replays it.
  Future<void> _forget(String user, PendingOperation operation) async {
    try {
      await _store.remove(user, operation.key);
    } catch (_) {}
  }

  static String _path(PendingOperation operation) => switch (operation.type) {
    TransferOperationType.create => ApiConfig.transfersEndpoint,
    TransferOperationType.collect =>
      '${ApiConfig.transfersEndpoint}/${operation.reference}/collect',
    TransferOperationType.payout =>
      '${ApiConfig.transfersEndpoint}/${operation.reference}/payout',
    // Kept in stores of their own, by ExchangeService and VoucherService.
    TransferOperationType.exchange ||
    TransferOperationType.expense ||
    TransferOperationType.customerVoucher ||
    TransferOperationType.customerTransfer ||
    TransferOperationType.vaultRequest ||
    TransferOperationType.vaultCapital => throw StateError('Not a transfer'),
  };

  // ---- Reads ----------------------------------------------------------------

  Future<List<TransferCurrency>> currencies() async => _list(
    await _read(
      () => _api.get(Uri.parse('${ApiConfig.transfersEndpoint}/currencies')),
    ),
    TransferCurrency.fromJson,
  );

  /// Without a [type] the employees enter the fee. Answers like [currencies].
  Future<List<TransferCurrency>> setFee(
    int currencyId,
    TransferFeeType? type,
    String? value,
  ) async => _list(
    await _read(
      () => _api.put(
        Uri.parse('${ApiConfig.transfersEndpoint}/fees'),
        body: {
          'currency_id': currencyId,
          'fee_type': type?.name ?? 'manual',
          'fee_value': ?value,
        },
      ),
    ),
    TransferCurrency.fromJson,
  );

  /// How many the signed-in user, or the branch of a manager, issued today, a
  /// day in Hebron, without the rejected and cancelled ones.
  Future<int> issuedToday() async {
    final data = await _read(
      () => _api.get(Uri.parse('${ApiConfig.transfersEndpoint}/today')),
    );
    return (data as Map)['issued'] as int;
  }

  Future<List<TransferView>> list({
    String? search,
    DateTime? from,
    DateTime? to,
  }) async => _list(
    await _read(
      () => _api.get(
        Uri.parse(ApiConfig.transfersEndpoint).replace(
          queryParameters: {
            if (search != null && search.trim().isNotEmpty)
              'search': search.trim(),
            if (from != null) 'created_from': from.toUtc().toIso8601String(),
            if (to != null) 'created_to': to.toUtc().toIso8601String(),
            'limit': '$listLimit',
          },
        ),
      ),
    ),
    TransferView.fromJson,
  );

  /// Newest first: the branch's large transfers for its manager, otherwise the
  /// employee's own ones. [beforeId] continues after the last one of a page.
  Future<List<TransferApproval>> approvals({
    String? status,
    int? beforeId,
  }) async => _list(
    await _read(
      () => _api.get(
        Uri.parse('${ApiConfig.transfersEndpoint}/approvals').replace(
          queryParameters: {
            'status': ?status,
            if (beforeId != null) 'before_id': '$beforeId',
            'limit': '$listLimit',
          },
        ),
      ),
    ),
    TransferApproval.fromJson,
  );

  /// Moves no money, and the backend accepts one decision only: no key needed.
  Future<TransferApproval> decideApproval(
    int transactionId, {
    required bool approve,
    String? reason,
  }) async => TransferApproval.fromJson(
    Map<String, dynamic>.from(
      await _read(
            () => _api.post(
              Uri.parse(
                '${ApiConfig.transfersEndpoint}/$transactionId/decision',
              ),
              body: {
                'decision': approve ? 'approve' : 'reject',
                'reason': ?reason,
              },
            ),
          )
          as Map,
    ),
  );

  /// Nothing is deleted: what was collected leaves the cashbox again. The server
  /// does it once, so repeating a request whose answer was lost is harmless.
  Future<TransferView> cancel(int transactionId, String reason) async => _view(
    await _read(
      () => _api.post(
        Uri.parse(
          '${ApiConfig.transfersEndpoint}/$transactionId/cancellation',
        ),
        body: {'reason': reason},
      ),
    ),
  );

  /// The one that a notification is about, or null if it is not of this branch.
  Future<TransferView?> findById(int id) async {
    final found = _list(
      await _read(
        () => _api.get(
          Uri.parse(
            ApiConfig.transfersEndpoint,
          ).replace(queryParameters: {'transaction_id': '$id'}),
        ),
      ),
      TransferView.fromJson,
    );
    return found.where((transfer) => transfer.transactionId == id).firstOrNull;
  }

  Future<TransferView> findByReference(String reference) async {
    final trimmed = reference.trim();
    // Issued numbers are "FX-" followed by lower-case hexadecimal digits.
    final number = trimmed.toUpperCase().startsWith('FX-')
        ? 'FX-${trimmed.substring(3).toLowerCase()}'
        : trimmed;
    return _view(
      await _read(
        () => _api.get(
          Uri.parse(
            '${ApiConfig.transfersEndpoint}/reference/'
            '${Uri.encodeComponent(number)}',
          ),
        ),
      ),
    );
  }

  Future<TransferView> findByQr(String token) async => _view(
    await _read(
      () => _api.post(
        Uri.parse('${ApiConfig.transfersEndpoint}/qr/lookup'),
        body: {'qr_token': token},
      ),
    ),
  );

  Future<dynamic> _read(Future<http.Response> Function() request) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw TransferRejected(describeApiError(error));
    }
    if (response.statusCode != 200) throw TransferRejected(_detail(response));
    try {
      return _decode(response);
    } on FormatException {
      throw const TransferRejected('استجابة غير صالحة من الخادم.');
    }
  }

  static TransferView _view(dynamic data) =>
      TransferView.fromJson(Map<String, dynamic>.from(data as Map));

  static List<T> _list<T>(
    dynamic data,
    T Function(Map<String, dynamic>) parse,
  ) => (data as List)
      .map((item) => parse(Map<String, dynamic>.from(item as Map)))
      .toList();
}

dynamic _decode(http.Response response) =>
    jsonDecode(utf8.decode(response.bodyBytes));

String _detail(http.Response response) {
  Object? body;
  try {
    body = _decode(response);
  } catch (_) {
    body = null;
  }
  return ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message;
}

/// Money as whole cents, or null when [value] is not a valid amount.
int? parseCents(String value) {
  final match = RegExp(r'^(\d{1,16})(?:\.(\d{0,2}))?$')
      .firstMatch(value.trim());
  if (match == null) return null;
  return int.parse(match[1]!) * 100 +
      int.parse((match[2] ?? '').padRight(2, '0'));
}

String formatCents(int cents) =>
    '${cents ~/ 100}.${(cents % 100).toString().padLeft(2, '0')}';

String _money(Object? value) {
  final cents = parseCents('$value');
  if (cents == null) throw FormatException('Invalid amount: $value');
  return formatCents(cents);
}
