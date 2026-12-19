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

  static const String cashboxBalancesEndpoint = '$baseUrl/cashboxes/balances';
}
