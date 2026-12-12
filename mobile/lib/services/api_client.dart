
import 'package:http/http.dart' as http;

import 'auth_service.dart';

class ApiClient {
  final AuthService _authService = AuthService();

  Future<http.Response> get(
    Uri uri, {
    Map<String, String>? headers,
  }) async {
    var token = await _authService.getAccessToken();

    if (token == null || token.isEmpty) {
      throw Exception('يرجى تسجيل الدخول مجدداً.');
    }

    var response = await _sendGet(uri, token, headers);

    if (response.statusCode != 401) {
      return response;
    }

    final refreshed = await _authService.refreshAccessToken();

    if (!refreshed) {
      throw Exception('انتهت جلسة الدخول، يرجى تسجيل الدخول مجدداً.');
    }

    token = await _authService.getAccessToken();

    if (token == null || token.isEmpty) {
      throw Exception('تعذر الحصول على رمز دخول جديد.');
    }

    // إعادة الطلب مرة واحدة فقط بعد التجديد.
    response = await _sendGet(uri, token, headers);

    return response;
  }

  Future<http.Response> _sendGet(
    Uri uri,
    String token,
    Map<String, String>? headers,
  ) {
    return http
        .get(
          uri,
          headers: {
            'Accept': 'application/json',
            ...?headers,
            'Authorization': 'Bearer $token',
          },
        )
        .timeout(const Duration(seconds: 15));
  }
}
