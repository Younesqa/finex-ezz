import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

/// Every cashbox holds these currencies, each with its own balance.
const cashboxCurrencies = [
  ('USD', 'دولار أمريكي'),
  ('ILS', 'شيكل إسرائيلي'),
  ('JOD', 'دينار أردني'),
  ('EUR', 'يورو'),
];

/// A read of cashbox data that failed, with a message for the user.
class CashboxException implements Exception {
  const CashboxException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// Amounts stay the decimal text that the backend sent.
class EmployeeCashbox {
  EmployeeCashbox.fromJson(Map<String, dynamic> json)
    : userId = json['user_id'] as int,
      fullName = json['full_name'] as String,
      isActive = json['is_active'] as bool,
      branchName = json['branch_name'] as String,
      balances = {
        for (final item in json['balances'] as List)
          (item as Map)['currency_code'] as String: item['balance'] as String,
      },
      disabledCurrencies = {
        for (final item in json['balances'] as List)
          if ((item as Map)['accounting_enabled'] != true)
            item['currency_code'] as String,
      },
      cashboxIds = {
        for (final item in json['balances'] as List)
          if ((item as Map)['cashbox_id'] != null)
            item['currency_code'] as String: item['cashbox_id'] as int,
      };

  final int userId;
  final String fullName;
  final bool isActive;
  final String branchName;
  final Map<String, String> balances;

  /// Without an official rate: the balance is shown, operations are refused.
  final Set<String> disabledCurrencies;

  /// By currency code.
  final Map<String, int> cashboxIds;
}

class CurrencyStatement {
  CurrencyStatement.fromJson(Map<String, dynamic> json)
    : currencyCode = json['currency_code'] as String,
      opening = json['opening_balance'] as String,
      totalIn = json['total_in'] as String,
      totalOut = json['total_out'] as String,
      closing = json['closing_balance'] as String;

  final String currencyCode, opening, totalIn, totalOut, closing;
}

class CashboxMovement {
  CashboxMovement.fromJson(Map<String, dynamic> json)
    : id = json['cashbox_transaction_id'] as int,
      currencyCode = json['currency_code'] as String,
      isDeposit = json['transaction_type'] == 'deposit',
      amount = json['amount'] as String,
      balanceAfter = json['balance_after'] as String,
      createdAt = DateTime.parse(json['created_at'] as String).toLocal(),
      performedBy = json['performed_by'] as String,
      notes = json['notes'] as String?,
      transferReference = json['transfer_reference'] as String?,
      journalEntryNumber = json['journal_entry_number'] as String?;

  final int id;
  final String currencyCode;
  final bool isDeposit;
  final String amount, balanceAfter;
  final DateTime createdAt;
  final String performedBy;
  final String? notes, transferReference, journalEntryNumber;
}

class CashboxStatement {
  CashboxStatement.fromJson(Map<String, dynamic> json)
    : movementCount = json['movement_count'] as int,
      currencies = [
        for (final item in json['currencies'] as List)
          CurrencyStatement.fromJson(Map<String, dynamic>.from(item as Map)),
      ],
      movements = [
        for (final item in json['movements'] as List)
          CashboxMovement.fromJson(Map<String, dynamic>.from(item as Map)),
      ];

  final int movementCount;
  final List<CurrencyStatement> currencies;
  final List<CashboxMovement> movements;
}

class CashboxService {
  CashboxService({ApiClient? apiClient}) : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  static const int pageSize = 50;

  /// The signed-in employee's balances, one item per currency.
  Future<List<Map<String, dynamic>>> getBalances() => _get(
    ApiConfig.cashboxBalancesEndpoint,
    (data) => [
      for (final item in (data as Map)['balances'] as List)
        Map<String, dynamic>.from(item as Map),
    ],
  );

  /// The signed-in employee's own cashbox.
  Future<EmployeeCashbox> getMine() => _get(
    ApiConfig.cashboxBalancesEndpoint,
    (data) => EmployeeCashbox.fromJson(Map<String, dynamic>.from(data as Map)),
  );

  /// Cashboxes of the employees in the manager's branch.
  Future<List<EmployeeCashbox>> getEmployees() => _get(
    ApiConfig.employeeCashboxesEndpoint,
    (data) => [
      for (final item in data as List)
        EmployeeCashbox.fromJson(Map<String, dynamic>.from(item as Map)),
    ],
  );

  /// Movements before [to]. Without [userId], those of the signed-in employee.
  Future<CashboxStatement> getStatement({
    int? userId,
    String? currencyCode,
    DateTime? from,
    DateTime? to,
    int skip = 0,
  }) => _get(
    ApiConfig.cashboxStatementEndpoint,
    (data) => CashboxStatement.fromJson(Map<String, dynamic>.from(data as Map)),
    {
      if (userId != null) 'user_id': '$userId',
      if (currencyCode != null) 'currency_code': currencyCode,
      if (from != null) 'created_from': from.toUtc().toIso8601String(),
      if (to != null) 'created_to': to.toUtc().toIso8601String(),
      'skip': '$skip',
      'limit': '$pageSize',
    },
  );

  Future<T> _get<T>(
    String endpoint,
    T Function(dynamic data) parse, [
    Map<String, String>? query,
  ]) async {
    final http.Response response;
    try {
      response = await _api.get(
        Uri.parse(endpoint).replace(queryParameters: query),
      );
    } on ApiClientException catch (error) {
      throw CashboxException(describeApiError(error));
    }
    if (response.statusCode == 404) {
      throw const CashboxException('لا يوجد صندوق لهذا الموظف في فرعك.');
    }
    if (response.statusCode != 200) {
      throw CashboxException(
        'تعذر تحميل بيانات الصندوق (${response.statusCode}).',
      );
    }
    try {
      return parse(jsonDecode(utf8.decode(response.bodyBytes)));
    } catch (_) {
      throw const CashboxException('استجابة غير صالحة من الخادم.');
    }
  }
}
