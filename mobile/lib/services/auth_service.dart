
import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

class AuthService {
  static const FlutterSecureStorage _storage =
      FlutterSecureStorage();

  static const String _accessTokenKey = 'access_token';
  static const String _refreshTokenKey = 'refresh_token';

  static Future<bool>? _refreshInFlight;

  Future<Map<String, dynamic>> login({
    required String username,
    required String password,
  }) async {
    final response = await http
        .post(
          Uri.parse(ApiConfig.loginEndpoint),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'username': username,
            'password': password,
          }),
        )
        .timeout(const Duration(seconds: 15));

    final data = jsonDecode(response.body);

    if (response.statusCode != 200) {
      throw Exception(
        data['detail'] ?? 'فشل تسجيل الدخول',
      );
    }

    await _storage.write(
      key: _accessTokenKey,
      value: data['access_token'],
    );

    await _storage.write(
      key: _refreshTokenKey,
      value: data['refresh_token'],
    );

    return Map<String, dynamic>.from(data['user']);
  }

  Future<String?> getAccessToken() async {
    return _storage.read(key: _accessTokenKey);
  }

  Future<String?> getRefreshToken() async {
    return _storage.read(key: _refreshTokenKey);
  }

  Future<void> logout() async {
    final refreshToken = await getRefreshToken();

    if (refreshToken != null) {
      try {
        await http.post(
          Uri.parse(ApiConfig.logoutEndpoint),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'refresh_token': refreshToken,
          }),
        ).timeout(const Duration(seconds: 10));
      } catch (_) {
        // Clear local credentials even if the server is unreachable.
      }
    }

    await _storage.delete(key: _accessTokenKey);
    await _storage.delete(key: _refreshTokenKey);
  }


Future<bool> refreshAccessToken() {
  final inFlight = _refreshInFlight;
  if (inFlight != null) {
    return inFlight;
  }

  final refresh = _refreshAccessToken();
  _refreshInFlight = refresh;
  return refresh.whenComplete(() {
    if (identical(_refreshInFlight, refresh)) {
      _refreshInFlight = null;
    }
  });
}

Future<bool> _refreshAccessToken() async {
  final refreshToken = await getRefreshToken();

  if (refreshToken == null || refreshToken.isEmpty) {
    return false;
  }

  final response = await http
      .post(
        Uri.parse(ApiConfig.refreshEndpoint),
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
        body: jsonEncode({
          'refresh_token': refreshToken,
        }),
      )
      .timeout(const Duration(seconds: 15));

  if (response.statusCode == 401) {
    await _storage.delete(key: _accessTokenKey);
    await _storage.delete(key: _refreshTokenKey);
    return false;
  }

  if (response.statusCode != 200) {
    throw Exception('فشل تجديد جلسة المستخدم.');
  }

  final data = jsonDecode(response.body);

  final newAccessToken = data['access_token'];
  final newRefreshToken = data['refresh_token'];

  if (newAccessToken is! String ||
      newRefreshToken is! String ||
      newAccessToken.isEmpty ||
      newRefreshToken.isEmpty) {
    throw Exception('استجابة تجديد الرموز غير صحيحة.');
  }

  await _storage.write(
    key: _accessTokenKey,
    value: newAccessToken,
  );

  await _storage.write(
    key: _refreshTokenKey,
    value: newRefreshToken,
  );

  return true;
}

}
