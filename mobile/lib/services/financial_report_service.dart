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
  Future<IncomeStatement> incomeStatement(DateTime from, DateTime to) => _get(
    ApiConfig.incomeStatementEndpoint,
    {
      'created_from': from.toUtc().toIso8601String(),
      'created_to': to.toUtc().toIso8601String(),
    },
    IncomeStatement.fromJson,
  );

  Future<T> _get<T>(
    String endpoint,
    Map<String, String> query,
    T Function(Map<String, dynamic> json) parse,
  ) async {
    final http.Response response = await _api.get(
      Uri.parse(endpoint).replace(queryParameters: query),
    );
    final text = utf8.decode(response.bodyBytes, allowMalformed: true);
    if (response.statusCode != 200) {
      throw ApiFailure({'detail': detailOf(text)}, 'تعذر تحميل التقرير.');
    }
    try {
      return parse(jsonDecode(text) as Map<String, dynamic>);
    } catch (_) {
      throw const FormatException('Invalid financial statement');
    }
  }
}
