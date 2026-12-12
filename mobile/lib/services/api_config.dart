class ApiConfig {
  static const String baseUrl = 'http://10.0.2.2:8000';

  static const String loginEndpoint = '$baseUrl/auth/login';
  static const String refreshEndpoint = '$baseUrl/auth/refresh';
  static const String logoutEndpoint = '$baseUrl/auth/logout';
  static const String meEndpoint = '$baseUrl/auth/me';

  static const String cashboxBalancesEndpoint =
    '$baseUrl/cashboxes/balances';
}