import 'dart:convert';

import 'package:http/http.dart' as http;

import '../session_context.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'exchange_service.dart' show trimDecimal;
import 'pending_operation_store.dart';
import 'transfer_service.dart'
    show
        PendingOperationExists,
        TransferException,
        TransferKeyConflict,
        TransferOutcomeUnknown,
        TransferRejected;

export 'transfer_service.dart' show TransferException, TransferRejected;

class ExpenseCategory {
  ExpenseCategory.fromJson(Map<String, dynamic> json)
    : code = json['category_code'] as String,
      name = json['category_name'] as String,
      isTax = json['is_tax'] as bool;

  final String code, name;
  final bool isTax;
}

/// What the own cashbox holds in one currency.
class ExpenseBalance {
  ExpenseBalance.fromJson(Map<String, dynamic> json)
    : currencyId = json['currency_id'] as int,
      currency = json['currency_code'] as String,
      amount = trimDecimal(json['balance'] as String),
      enabled = json['accounting_enabled'] as bool;

  final int currencyId;
  final String currency, amount;

  /// False: there is no official rate, and the server refuses payments.
  final bool enabled;
}

class ExpenseOptions {
  ExpenseOptions.fromJson(Map<String, dynamic> json)
    : categories = [
        for (final item in json['categories'] as List)
          ExpenseCategory.fromJson(_map(item)),
      ],
      balances = [
        for (final item in json['balances'] as List)
          ExpenseBalance.fromJson(_map(item)),
      ];

  final List<ExpenseCategory> categories;
  final List<ExpenseBalance> balances;
}

/// Every kind the server knows, with its label.
const voucherKinds = {
  'expense': 'دفع مصاريف',
  'tax': 'دفع ضرائب',
  'capital': 'إيداع رأس مال',
  'exchange': 'شراء / بيع عملات',
  'transfer_collect': 'قبض حوالة',
  'transfer_payout': 'صرف حوالة',
  'customer_voucher': 'سند زبون',
  'expense_void': 'إلغاء مصروف',
  'opening_balance': 'رصيد افتتاحي',
  'opening_void': 'إلغاء رصيد افتتاحي',
  'vault': 'حركة خزنة',
  'closing_difference': 'فرق إغلاق صندوق',
  'customer_transfer': 'سند قيد بين زبونين',
  'customer_transfer_void': 'إلغاء سند قيد',
  'capital_void': 'إلغاء إيداع رأس مال',
  'transfer_cancel': 'إلغاء حوالة',
  'exchange_cancel': 'إلغاء شراء / بيع عملات',
};

/// A posted entry; one without [movements] moved no cash. Amounts stay
/// decimal strings.
class Voucher {
  Voucher.fromJson(Map<String, dynamic> json)
    : id = json['entry_id'] as int,
      kind = json['kind'] as String,
      createdAt = DateTime.parse(json['created_at'] as String),
      movements = [
        for (final item in json['movements'] as List)
          (
            isDeposit: (item as Map)['is_deposit'] as bool,
            text:
                '${trimDecimal(item['amount'] as String)} '
                '${item['currency_code']}',
          ),
      ],
      category = json['category_name'] as String?,
      description = json['description'] as String?,
      transferReference = json['transfer_reference'] as String?,
      performedBy = json['performed_by'] as String,
      voidReason = json['void_reason'] as String?,
      voidsId = json['voids_entry_id'] as int?;

  final int id;
  final String kind, performedBy;
  final DateTime createdAt;
  final List<({bool isDeposit, String text})> movements;
  final String? category, description, transferReference;

  /// Why this voucher was voided; null if it was not.
  final String? voidReason;

  /// The voucher that this one voids.
  final int? voidsId;

  bool get canBeVoided =>
      (kind == 'expense' || kind == 'tax' || isCustomerTransfer) &&
      voidReason == null;

  bool get isCustomerTransfer => kind == 'customer_transfer';

  String get label => voucherKinds[kind] ?? kind;
}

/// Every purpose of a customer voucher, with its label.
const customerPurposes = {
  'customer_deposit': 'إيداع في رصيد الزبون',
  'customer_withdrawal': 'سحب من رصيد الزبون',
  'receivable_settlement': 'تسديد دين على الزبون',
  'credit_advance': 'سلفة تصبح ديناً على الزبون',
};

/// Every change of a customer's balance, with its label.
const customerEntries = {
  ...customerPurposes,
  'opening_balance': 'رصيد افتتاحي',
  'opening_void': 'إلغاء رصيد افتتاحي',
  'transfer_out': 'سند قيد: تحويل إلى زبون',
  'transfer_in': 'سند قيد: تحويل من زبون',
  'transfer_void': 'إلغاء سند قيد',
};

/// What a cashbox held, or a customer had or owed, before the system.
class OpeningBalance {
  OpeningBalance.fromJson(Map<String, dynamic> json)
    : id = json['entry_id'] as int,
      isCashbox = json['is_cashbox'] as bool,
      name = json['name'] as String,
      balance = CustomerBalance.fromJson({
        'currency_code': json['currency_code'],
        'balance': json['amount'],
      }),
      description = json['description'] as String?,
      createdAt = DateTime.parse(json['created_at'] as String),
      performedBy = json['performed_by'] as String,
      voidReason = json['void_reason'] as String?;

  final int id;
  final bool isCashbox;
  final String name, performedBy;
  final CustomerBalance balance;
  final String? description, voidReason;
  final DateTime createdAt;

  String get title => isCashbox ? 'صندوق $name' : 'الزبون $name';
  String get amountText =>
      isCashbox ? '${balance.amount} ${balance.currency}' : balance.label;
}

/// The cash movements of the branch that match a filter.
class CashArchive {
  CashArchive.fromJson(Map<String, dynamic> json)
    : owners = [
        for (final item in json['owners'] as List)
          ((item as Map)['user_id'] as int, item['full_name'] as String),
      ],
      totals = [
        for (final item in json['totals'] as List)
          CashArchiveTotal.fromJson(_map(item)),
      ],
      count = json['movement_count'] as int,
      movements = [
        for (final item in json['movements'] as List)
          CashArchiveMovement.fromJson(_map(item)),
      ];

  /// Whoever has or had a cashbox in the branch.
  final List<(int, String)> owners;

  /// [totals] and [count] are of all that match, [movements] is one page.
  final List<CashArchiveTotal> totals;
  final int count;
  final List<CashArchiveMovement> movements;
}

class CashArchiveTotal {
  CashArchiveTotal.fromJson(Map<String, dynamic> json)
    : currency = json['currency_code'] as String,
      totalIn = trimDecimal(json['total_in'] as String),
      totalOut = trimDecimal(json['total_out'] as String);

  final String currency, totalIn, totalOut;
}

class CashArchiveMovement {
  CashArchiveMovement.fromJson(Map<String, dynamic> json)
    : id = json['movement_id'] as int,
      voucherId = json['entry_id'] as int?,
      label = voucherKinds[json['kind']] ?? 'حركة نقدية',
      isDeposit = json['is_deposit'] as bool,
      amount =
          '${trimDecimal(json['amount'] as String)} ${json['currency_code']}',
      balanceAfter =
          '${trimDecimal(json['balance_after'] as String)} '
          '${json['currency_code']}',
      place = json['cashbox_owner'] == null
          ? 'خزنة الفرع'
          : 'صندوق ${json['cashbox_owner']}',
      details = [
        json['category_name'],
        json['transfer_reference'],
        json['description'],
        if (json['voids_entry_id'] != null)
          'السند الملغى #${json['voids_entry_id']}',
      ].nonNulls.join(' — '),
      createdAt = DateTime.parse(json['created_at'] as String),
      performedBy = json['performed_by'] as String,
      voidReason = json['void_reason'] as String?;

  final int id;
  final int? voucherId;
  final bool isDeposit;
  final String label, amount, balanceAfter, place, details, performedBy;
  final DateTime createdAt;
  final String? voidReason;
}

/// What the owner put into the branch.
class Capital {
  Capital.fromJson(Map<String, dynamic> json)
    : totals = [
        for (final item in json['totals'] as List)
          '${trimDecimal((item as Map)['amount'] as String)} '
              '${item['currency_code']}',
      ],
      deposits = [
        for (final item in json['deposits'] as List)
          CapitalDeposit.fromJson(_map(item)),
      ];

  /// In every currency, without the voided deposits.
  final List<String> totals;

  /// One page, newest first, also the voided ones.
  final List<CapitalDeposit> deposits;
}

class CapitalDeposit {
  CapitalDeposit.fromJson(Map<String, dynamic> json)
    : id = json['entry_id'] as int,
      place = json['cashbox_owner'] == null
          ? 'خزنة الفرع'
          : 'صندوق ${json['cashbox_owner']}',
      amount =
          '${trimDecimal(json['amount'] as String)} ${json['currency_code']}',
      notes = json['notes'] as String?,
      createdAt = DateTime.parse(json['created_at'] as String),
      performedBy = json['performed_by'] as String,
      voidReason = json['void_reason'] as String?;

  final int id;
  final String place, amount, performedBy;
  final String? notes, voidReason;
  final DateTime createdAt;
}

/// The balance of a customer in one currency.
class CustomerBalance {
  CustomerBalance.fromJson(Map<String, dynamic> json)
    : currencyId = json['currency_id'] as int?,
      currency = json['currency_code'] as String,
      isDebt = (json['balance'] as String).startsWith('-'),
      amount = trimDecimal((json['balance'] as String).replaceFirst('-', ''));

  /// Only in the balances of an account.
  final int? currencyId;
  final String currency, amount;

  /// The customer owes [amount]; otherwise the company does.
  final bool isDebt;

  bool get isZero => amount == '0.00';
  String get label => isZero
      ? 'لا رصيد ولا دين'
      : '${isDebt ? 'عليه' : 'له'} $amount $currency';
}

class CustomerAccountEntry {
  CustomerAccountEntry.fromJson(Map<String, dynamic> json)
    : id = json['entry_id'] as int,
      purpose = json['purpose'] as String,
      isDeposit = json['is_deposit'] as bool,
      amount =
          '${trimDecimal(json['amount'] as String)} ${json['currency_code']}',
      after = CustomerBalance.fromJson({
        'currency_code': json['currency_code'],
        'balance': json['balance_after'],
      }),
      description = json['description'] as String?,
      createdAt = DateTime.parse(json['created_at'] as String),
      performedBy = json['performed_by'] as String;

  final int id;
  final String purpose, amount, performedBy;
  final bool isDeposit;
  final CustomerBalance after;
  final String? description;
  final DateTime createdAt;
}

class CustomerAccount {
  CustomerAccount.fromJson(Map<String, dynamic> json)
    : balances = [
        for (final item in json['balances'] as List)
          CustomerBalance.fromJson(_map(item)),
      ],
      entries = [
        for (final item in json['entries'] as List)
          CustomerAccountEntry.fromJson(_map(item)),
      ];

  final List<CustomerBalance> balances;

  /// One page, newest first.
  final List<CustomerAccountEntry> entries;
}

/// Pays expenses, serves customers' accounts and lists the vouchers.

///
/// As with an exchange, a payment whose answer was lost is kept on the device
/// and can only be repeated with its own key, so it is never paid twice.
class VoucherService {
  VoucherService({ApiClient? apiClient, PendingOperationStore? store})
    : _api = apiClient ?? ApiClient(),
      _store =
          store ?? PendingOperationStore(name: 'pending_expense_operations');

  final ApiClient _api;
  final PendingOperationStore _store;

  static const int pageSize = 50;

  /// One payment at a time, whichever screen sends it.
  static bool _sending = false;

  Future<ExpenseOptions> options() => _read(
    Uri.parse('${ApiConfig.expensesEndpoint}/options'),
    (data) => ExpenseOptions.fromJson(_map(data)),
  );

  /// Newest first: for a manager those of the branch, else the own ones.
  Future<List<Voucher>> list({
    String? kind,
    DateTime? from,
    DateTime? to,
    int? number,
    int skip = 0,
  }) => _read(
    Uri.parse(ApiConfig.vouchersEndpoint).replace(
      queryParameters: {
        if (kind != null) 'kind': kind,
        if (from != null) 'created_from': from.toUtc().toIso8601String(),
        if (to != null) 'created_to': to.toUtc().toIso8601String(),
        if (number != null) 'entry_id': '$number',
        'skip': '$skip',
        'limit': '$pageSize',
      },
    ),
    (data) => [for (final item in data as List) Voucher.fromJson(_map(item))],
  );

  /// Only for managers. The server voids an expense once, so repeating a request
  /// whose answer was lost, with the same reason, is harmless.
  Future<Voucher> voidExpense(int id, String reason) => _answer(
    () => _api.post(
      Uri.parse('${ApiConfig.expensesEndpoint}/$id/void'),
      body: {'reason': reason},
    ),
    (data) => Voucher.fromJson(_map(data)),
  );

  /// As [voidExpense]: the amount returns to the customer who gave it.
  Future<Voucher> voidCustomerTransfer(int id, String reason) => _answer(
    () => _api.post(
      Uri.parse('${ApiConfig.customerTransfersEndpoint}/$id/void'),
      body: {'reason': reason},
    ),
    (data) => Voucher.fromJson(_map(data)),
  );

  /// Only for managers, of the own branch: one cashbox, the [vault], or all.
  Future<CashArchive> cashArchive({
    int? userId,
    bool vault = false,
    String? currency,
    bool? deposits,
    DateTime? from,
    DateTime? to,
    int skip = 0,
  }) => _read(
    Uri.parse(ApiConfig.cashArchiveEndpoint).replace(
      queryParameters: {
        if (userId != null) 'user_id': '$userId',
        if (vault) 'vault': 'true',
        if (currency != null) 'currency_code': currency,
        if (deposits != null) 'type': deposits ? 'deposit' : 'withdrawal',
        if (from != null) 'created_from': from.toUtc().toIso8601String(),
        if (to != null) 'created_to': to.toUtc().toIso8601String(),
        'skip': '$skip',
        'limit': '$pageSize',
      },
    ),
    (data) => CashArchive.fromJson(_map(data)),
  );

  /// Only for managers, of the own branch.
  Future<Capital> capital({int skip = 0}) => _read(
    Uri.parse(ApiConfig.capitalEndpoint)
        .replace(queryParameters: {'skip': '$skip', 'limit': '$pageSize'}),
    (data) => Capital.fromJson(_map(data)),
  );

  /// As [voidExpense]: the cash leaves the cashbox that received it.
  Future<CapitalDeposit> voidCapital(int id, String reason) => _answer(
    () => _api.post(
      Uri.parse('${ApiConfig.capitalEndpoint}/$id/void'),
      body: {'reason': reason},
    ),
    (data) => CapitalDeposit.fromJson(_map(data)),
  );

  Future<List<OpeningBalance>> openingBalances({int skip = 0}) => _read(
    Uri.parse(ApiConfig.openingBalancesEndpoint)
        .replace(queryParameters: {'skip': '$skip', 'limit': '$pageSize'}),
    (data) => [
      for (final item in data as List) OpeningBalance.fromJson(_map(item)),
    ],
  );

  /// Needs no stored key: the server records each opening balance only once.
  Future<OpeningBalance> postOpeningBalance(Map<String, dynamic> payload) =>
      _answer(
        () => _api.post(
          Uri.parse(ApiConfig.openingBalancesEndpoint),
          body: payload,
        ),
        (data) => OpeningBalance.fromJson(_map(data)),
      );

  Future<OpeningBalance> voidOpeningBalance(int id, String reason) => _answer(
    () => _api.post(
      Uri.parse('${ApiConfig.openingBalancesEndpoint}/$id/void'),
      body: {'reason': reason},
    ),
    (data) => OpeningBalance.fromJson(_map(data)),
  );

  /// The payment whose result is unknown, if there is one.
  Future<PendingOperation?> unconfirmed() async {
    final user = FinExSession.username;
    if (user == null || _sending) return null;
    final operations = await _store.load(user);
    return operations.isEmpty ? null : operations.first;
  }

  Future<CustomerAccount> customerAccount(
    int customerId, {
    String? currency,
    DateTime? from,
    DateTime? to,
    int skip = 0,
  }) => _read(
    Uri.parse('${ApiConfig.customerAccountsEndpoint}/$customerId').replace(
      queryParameters: {
        if (currency != null) 'currency_code': currency,
        if (from != null) 'created_from': from.toUtc().toIso8601String(),
        if (to != null) 'created_to': to.toUtc().toIso8601String(),
        'skip': '$skip',
        'limit': '$pageSize',
      },
    ),
    (data) => CustomerAccount.fromJson(_map(data)),
  );

  Future<Voucher> pay(
    Map<String, dynamic> payload, {
    required String summary,
  }) => _create(TransferOperationType.expense, payload, summary);

  Future<Voucher> postCustomerVoucher(
    Map<String, dynamic> payload, {
    required String summary,
  }) => _create(TransferOperationType.customerVoucher, payload, summary);

  /// From the account of a customer to another one.
  Future<Voucher> postCustomerTransfer(
    Map<String, dynamic> payload, {
    required String summary,
  }) => _create(TransferOperationType.customerTransfer, payload, summary);

  Future<Voucher> _create(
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
        payload: payload,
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

  /// Repeats a stored payment with its original key and data.
  Future<Voucher> retry(PendingOperation operation) =>
      _exclusively((user) => _send(user, operation, firstAttempt: false));

  /// Drops a payment whose key was refused, after the employee checked it.
  Future<void> dismissRefused(PendingOperation operation) async {
    if (!operation.keyRefused) {
      throw StateError('Only an operation with a refused key can be dismissed');
    }
    await _store.remove(FinExSession.username!, operation.key);
  }

  static Future<Voucher> _exclusively(
    Future<Voucher> Function(String user) action,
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

  Future<Voucher> _send(
    String user,
    PendingOperation operation, {
    required bool firstAttempt,
  }) async {
    Never unknown(String message) =>
        throw TransferOutcomeUnknown(operation, message);

    // A leftover operation is harmless: a retry only replays it.
    Future<void> forget() async {
      try {
        await _store.remove(user, operation.key);
      } catch (_) {}
    }

    // Refusals issued before the server looks at the key say nothing about an
    // earlier attempt, so they are final only for the first one.
    Future<Never> refusedEarly(String message) async {
      if (!firstAttempt) unknown(message);
      await forget();
      throw TransferRejected(message);
    }

    final http.Response response;
    try {
      response = await _api.post(
        Uri.parse(switch (operation.type) {
          TransferOperationType.expense => ApiConfig.expensesEndpoint,
          TransferOperationType.customerTransfer =>
            ApiConfig.customerTransfersEndpoint,
          _ => ApiConfig.customerVouchersEndpoint,
        }),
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
      final Voucher voucher;
      try {
        voucher = Voucher.fromJson(_map(_decode(response)));
      } catch (_) {
        unknown('وصل رد غير مكتمل من الخادم. نتيجة العملية غير مؤكدة.');
      }
      await forget();
      return voucher;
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
      // The server checked the key first and then rolled the payment back.
      await forget();
      throw TransferRejected(_detail(response));
    }
    if (const {400, 401, 403, 404, 405, 422}.contains(status)) {
      return refusedEarly(_detail(response));
    }
    unknown('تعذر على الخادم إكمال الطلب ($status). نتيجة العملية غير مؤكدة.');
  }

  Future<T> _read<T>(Uri uri, T Function(dynamic data) parse) =>
      _answer(() => _api.get(uri), parse);

  Future<T> _answer<T>(
    Future<http.Response> Function() request,
    T Function(dynamic data) parse,
  ) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw TransferRejected(describeApiError(error));
    }
    if (response.statusCode != 200 && response.statusCode != 201) {
      throw TransferRejected(_detail(response));
    }
    try {
      return parse(_decode(response));
    } catch (_) {
      throw const TransferRejected('استجابة غير صالحة من الخادم.');
    }
  }
}

Map<String, dynamic> _map(dynamic data) =>
    Map<String, dynamic>.from(data as Map);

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
