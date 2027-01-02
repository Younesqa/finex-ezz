import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'exchange_service.dart' show trimDecimal;

/// One account and its amount in USD, as the text that the server sent.
class AccountAmount {
  AccountAmount.fromJson(Map<String, dynamic> json)
    : code = json['account_code'] as String,
      name = json['account_name'] as String,
      amount = _amount(json['amount_usd']);

  final String code, name, amount;
}

class BalanceSheet {
  BalanceSheet.fromJson(Map<String, dynamic> json)
    : branchName = json['branch_name'] as String,
      assets = _accounts(json['assets']),
      liabilities = _accounts(json['liabilities']),
      equity = _accounts(json['equity']),
      accumulatedResult = _amount(json['accumulated_result']),
      totalAssets = _amount(json['total_assets']),
      totalLiabilities = _amount(json['total_liabilities']),
      totalEquity = _amount(json['total_equity']),
      difference = _amount(json['difference']);

  final String branchName;
  final List<AccountAmount> assets, liabilities, equity;
  final String accumulatedResult, totalAssets, totalLiabilities, totalEquity;

  /// Zero, unless the books are wrong.
  final String difference;

  bool get isBalanced => difference == '0.00';

  /// The branch paid out more for other branches than it owes for its own.
  bool get isOwedTransfers => liabilities.any(
    (account) => account.code == '2100' && account.amount.startsWith('-'),
  );
}

class IncomeStatement {
  IncomeStatement.fromJson(Map<String, dynamic> json)
    : branchName = json['branch_name'] as String,
      revenue = _accounts(json['revenue']),
      expenses = _accounts(json['expenses']),
      totalRevenue = _amount(json['total_revenue']),
      totalExpenses = _amount(json['total_expenses']),
      netResult = _amount(json['net_result']);

  final String branchName;
  final List<AccountAmount> revenue, expenses;
  final String totalRevenue, totalExpenses, netResult;
}

/// What the hours of a month or a year cost. All amounts are in ILS.
class Payroll {
  Payroll.fromJson(Map<String, dynamic> json)
    : approvedPay = _amount(json['approved_pay']),
      pendingPay = _amount(json['pending_pay']),
      totalPay = _amount(json['total_pay']),
      employees = [
        for (final item in json['employees'] as List)
          EmployeePayroll.fromJson(Map<String, dynamic>.from(item as Map)),
      ];

  /// Pending is what no manager has approved yet.
  final String approvedPay, pendingPay, totalPay;
  final List<EmployeePayroll> employees;
}

class EmployeePayroll {
  EmployeePayroll.fromJson(Map<String, dynamic> json)
    : userId = json['user_id'] as int,
      name = json['full_name'] as String,
      isActive = json['is_active'] as bool,
      hourlyWage = json['hourly_wage_ils'] == null
          ? null
          : _amount(json['hourly_wage_ils']),
      sessions = json['sessions'] as int,
      underReview = json['under_review'] as int,
      withoutWage = json['without_wage'] as int,
      isWorking = json['is_working'] as bool,
      approvedHours = _amount(json['approved_hours']),
      pendingHours = _amount(json['pending_hours']),
      approvedPay = _amount(json['approved_pay']),
      pendingPay = _amount(json['pending_pay']),
      totalPay = _amount(json['total_pay']);

  final int userId, sessions;
  final String name;
  final bool isActive, isWorking;

  /// The wage of today; null for somebody who works in another branch now.
  final String? hourlyWage;

  /// Sessions that are not in the sums: without a check-out, or without a wage.
  final int underReview, withoutWage;
  final String approvedHours, pendingHours, approvedPay, pendingPay, totalPay;
}

/// What one employee did in the branch in a period.
class EmployeeActivity {
  EmployeeActivity.fromJson(Map<String, dynamic> json)
    : userId = json['user_id'] as int,
      name = json['full_name'] as String,
      isActive = json['is_active'] as bool,
      closings = json['closings'] as int,
      currencies = [
        for (final item in json['currencies'] as List)
          CurrencyActivity.fromJson(Map<String, dynamic>.from(item as Map)),
      ];

  final int userId, closings;
  final String name;
  final bool isActive;

  /// Only those in which something happened.
  final List<CurrencyActivity> currencies;

  bool get isIdle => closings == 0 && currencies.isEmpty;
}

class CurrencyActivity {
  CurrencyActivity.fromJson(Map<String, dynamic> json)
    : code = json['currency_code'] as String,
      issuedCount = json['issued_count'] as int,
      paidCount = json['paid_count'] as int,
      boughtCount = json['bought_count'] as int,
      soldCount = json['sold_count'] as int,
      issued = _amount(json['issued']),
      fees = _amount(json['fees']),
      paid = _amount(json['paid']),
      bought = _amount(json['bought']),
      sold = _amount(json['sold']),
      cashIn = _amount(json['cash_in']),
      cashOut = _amount(json['cash_out']),
      shortage = _amount(json['shortage']),
      surplus = _amount(json['surplus']);

  final String code;
  final int issuedCount, paidCount, boughtCount, soldCount;
  final String issued, fees, paid, bought, sold;
  final String cashIn, cashOut, shortage, surplus;
}

/// [trimDecimal] knows positive numbers only, and these may be negative.
String _amount(Object? value) {
  final text = value as String;
  return text.startsWith('-')
      ? '-${trimDecimal(text.substring(1))}'
      : trimDecimal(text);
}

List<AccountAmount> _accounts(Object? rows) => [
  for (final row in rows as List)
    AccountAmount.fromJson(Map<String, dynamic>.from(row as Map)),
];

/// The financial statements of the reader's own branch. The server chooses it.
class FinancialReportService {
  FinancialReportService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  /// Everything posted before [asOf].
  Future<BalanceSheet> balanceSheet(DateTime asOf) => _get(
    ApiConfig.balanceSheetEndpoint,
    {'as_of': asOf.toUtc().toIso8601String()},
    BalanceSheet.fromJson,
  );

  /// What was posted from [from] and before [to].
  Future<IncomeStatement> incomeStatement(DateTime from, DateTime to) =>
      _get(ApiConfig.incomeStatementEndpoint, {
        'created_from': from.toUtc().toIso8601String(),
        'created_to': to.toUtc().toIso8601String(),
      }, IncomeStatement.fromJson);

  /// Of the manager's branch in a month or, without [month], a year.
  Future<Payroll> payroll(int year, int? month) => _get(
    ApiConfig.payrollEndpoint,
    {'year': '$year', if (month != null) 'month': '$month'},
    Payroll.fromJson,
  );

  /// Of every employee, from [from] and before [to]. Only for managers.
  Future<List<EmployeeActivity>> employeeActivity(DateTime from, DateTime to) =>
      _get(
        ApiConfig.employeeActivityEndpoint,
        {
          'created_from': from.toUtc().toIso8601String(),
          'created_to': to.toUtc().toIso8601String(),
        },
        (List<dynamic> json) => [
          for (final item in json)
            EmployeeActivity.fromJson(Map<String, dynamic>.from(item as Map)),
        ],
      );

  Future<T> _get<T, J>(
    String endpoint,
    Map<String, String> query,
    T Function(J json) parse,
  ) async {
    final http.Response response = await _api.get(
      Uri.parse(endpoint).replace(queryParameters: query),
    );
    final text = utf8.decode(response.bodyBytes, allowMalformed: true);
    if (response.statusCode != 200) {
      throw ApiFailure({'detail': detailOf(text)}, 'تعذر تحميل التقرير.');
    }
    try {
      return parse(jsonDecode(text) as J);
    } catch (_) {
      throw const FormatException('Invalid financial statement');
    }
  }
}
