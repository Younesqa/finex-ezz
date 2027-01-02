class ApiConfig {
  static const bool _isProductionBuild = bool.fromEnvironment(
    'dart.vm.product',
  );
  static const String baseUrl = String.fromEnvironment(
    'FINEX_API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );

  static void validateForProduction() {
    final uri = Uri.tryParse(baseUrl);
    if (_isProductionBuild &&
        (uri == null ||
            uri.scheme != 'https' ||
            !uri.hasAuthority ||
            uri.host.isEmpty)) {
      throw StateError(
        'Production builds require an HTTPS FINEX_API_BASE_URL.',
      );
    }
  }

  static const String loginEndpoint = '$baseUrl/auth/login';
  static const String refreshEndpoint = '$baseUrl/auth/refresh';
  static const String logoutEndpoint = '$baseUrl/auth/logout';
  static const String meEndpoint = '$baseUrl/auth/me';
  static const String passwordResetRequestsEndpoint =
      '$baseUrl/auth/password-reset-requests';
  static const String passwordChangeEndpoint = '$baseUrl/auth/change-password';
  static const String authAuditLogEndpoint = '$baseUrl/auth/audit-log';
  static const String branchesEndpoint = '$baseUrl/api/branches';
  static const String usersEndpoint = '$baseUrl/api/users';
  static const String customersEndpoint = '$baseUrl/api/customers';
  static const String attendanceEndpoint = '$baseUrl/api/attendance';

  static const String employeeTransfersEndpoint =
      '$baseUrl/api/employee-transfers';
  static const String notificationsEndpoint = '$baseUrl/api/notifications';
  static const String transfersEndpoint = '$baseUrl/transfers';
  static const String payoutAuthorizationsEndpoint =
      '$baseUrl/api/payout-authorizations';
  static const String cashboxBalancesEndpoint = '$baseUrl/cashboxes/balances';
  static const String employeeCashboxesEndpoint =
      '$baseUrl/cashboxes/employees';
  static const String vaultEndpoint = '$baseUrl/cashboxes/vault';
  static const String cashboxStatementEndpoint = '$baseUrl/cashboxes/statement';
  static const String balanceSheetEndpoint =
      '$baseUrl/api/reports/balance-sheet';
  static const String incomeStatementEndpoint =
      '$baseUrl/api/reports/income-statement';
  static const String payrollEndpoint = '$baseUrl/api/reports/payroll';
  static const String employeeActivityEndpoint =
      '$baseUrl/api/reports/employee-activity';
  static const String expensesEndpoint = '$baseUrl/api/expenses';
  static const String customerVouchersEndpoint =
      '$baseUrl/api/customer-vouchers';
  static const String customerAccountsEndpoint =
      '$baseUrl/api/customer-accounts';
  static const String customerTransfersEndpoint =
      '$baseUrl/api/customer-transfers';
  static const String cashArchiveEndpoint = '$baseUrl/api/cash-archive';
  static const String capitalEndpoint = '$baseUrl/api/capital';
  static const String openingBalancesEndpoint =
      '$baseUrl/api/opening-balances';
  static const String vouchersEndpoint = '$baseUrl/api/vouchers';
  static const String exchangesEndpoint = '$baseUrl/exchanges';
  static const String exchangeRatesEndpoint = '$baseUrl/exchange-rates';
  static const String currencyPredictionsEndpoint =
      '$baseUrl/currency-predictions';
  static const String valuationRatesEndpoint = '$baseUrl/valuation-rates';
}
