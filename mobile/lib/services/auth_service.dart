import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

class LogoutResult {
  const LogoutResult({
    required this.serverAcknowledged,
    required this.localCredentialsCleared,
  });

  final bool serverAcknowledged;
  final bool localCredentialsCleared;
}

enum RefreshOutcome { refreshed, sessionExpired, noRefreshToken, blocked }

class RefreshHttpException implements Exception {
  const RefreshHttpException(this.statusCode);

  final int statusCode;

  @override
  String toString() => 'Refresh request failed with HTTP $statusCode';
}

class AuthTokenSnapshot {
  const AuthTokenSnapshot({
    required this.accessToken,
    required this.sessionGeneration,
  });

  final String? accessToken;
  final int sessionGeneration;
}

class ExpiredSessionCleanupResult {
  const ExpiredSessionCleanupResult({
    required this.sessionWasCurrent,
    required this.localCredentialsCleared,
  });

  final bool sessionWasCurrent;
  final bool localCredentialsCleared;
}

abstract interface class AuthTokenStorage {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

class _FlutterSecureTokenStorage implements AuthTokenStorage {
  const _FlutterSecureTokenStorage();

  static const FlutterSecureStorage _storage = FlutterSecureStorage();

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}

/// The platform secure storage shared by everything that must survive a restart.
const AuthTokenStorage platformSecureStorage = _FlutterSecureTokenStorage();

class AuthService {
  AuthService({
    AuthTokenStorage? storage,
    this.refreshTimeout = const Duration(seconds: 15),
  }) : _storage = storage ?? platformSecureStorage;

  final AuthTokenStorage _storage;
  final Duration refreshTimeout;

  static const String _accessTokenKey = 'access_token';
  static const String _refreshTokenKey = 'refresh_token';

  static Future<void> _operationTail = Future<void>.value();
  static Future<RefreshOutcome>? _refreshInFlight;
  static bool _refreshBlocked = false;
  static int _logoutGeneration = 0;
  static int _authSessionGeneration = 0;
  static String? _memoryAccessToken;
  static String? _memoryRefreshToken;
  static bool? _rememberSession;

  int get currentSessionGeneration => _authSessionGeneration;

  @visibleForTesting
  static void resetForTesting() {
    _operationTail = Future<void>.value();
    _refreshInFlight = null;
    _refreshBlocked = false;
    _logoutGeneration = 0;
    _authSessionGeneration = 0;
    _memoryAccessToken = null;
    _memoryRefreshToken = null;
    _rememberSession = null;
  }

  static Future<T> _enqueue<T>(Future<T> Function() operation) {
    final previous = _operationTail;
    final release = Completer<void>();
    _operationTail = release.future;
    return _runQueued(previous, release, operation);
  }

  static Future<T> _runQueued<T>(
    Future<void> previous,
    Completer<void> release,
    Future<T> Function() operation,
  ) async {
    await previous;
    try {
      return await operation();
    } finally {
      release.complete();
    }
  }

  Future<bool> _clearLocalCredentials() async {
    _memoryAccessToken = null;
    _memoryRefreshToken = null;
    _rememberSession = false;
    var cleared = true;
    try {
      await _storage.delete(_accessTokenKey);
    } catch (_) {
      cleared = false;
    }
    try {
      await _storage.delete(_refreshTokenKey);
    } catch (_) {
      cleared = false;
    }
    return cleared;
  }

  Future<Map<String, dynamic>> login({
    required String username,
    required String password,
    bool rememberMe = false,
  }) {
    final generationAtStart = _logoutGeneration;
    return _enqueue(() async {
      final response = await http
          .post(
            Uri.parse(ApiConfig.loginEndpoint),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'username': username,
              'password': password,
              'remember_me': rememberMe,
            }),
          )
          .timeout(const Duration(seconds: 15));

      final data = jsonDecode(response.body);
      if (response.statusCode != 200 || data is! Map<String, dynamic>) {
        final detail = data is Map ? data['detail'] : null;
        throw Exception(detail is String ? detail : 'Login failed');
      }

      final accessToken = data['access_token'];
      final refreshToken = data['refresh_token'];
      final user = data['user'];
      if (accessToken is! String ||
          accessToken.isEmpty ||
          refreshToken is! String ||
          refreshToken.isEmpty ||
          user is! Map<String, dynamic>) {
        throw const FormatException('Invalid login response');
      }
      final verifiedUser = validateUserProfile(Map<String, dynamic>.from(user));

      try {
        await _storage.write(_accessTokenKey, accessToken);
        if (rememberMe) {
          await _storage.write(_refreshTokenKey, refreshToken);
        } else {
          await _storage.delete(_refreshTokenKey);
        }
      } catch (_) {
        await _clearLocalCredentials();
        rethrow;
      }

      _memoryAccessToken = accessToken;
      _memoryRefreshToken = refreshToken;
      _rememberSession = rememberMe;

      if (generationAtStart == _logoutGeneration) {
        _refreshBlocked = false;
      }
      _authSessionGeneration++;

      return verifiedUser;
    });
  }

  Future<void> requestPasswordReset({required String username}) async {
    final response = await http
        .post(
          Uri.parse(ApiConfig.passwordResetRequestsEndpoint),
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
          },
          body: jsonEncode({'username': username.trim()}),
        )
        .timeout(refreshTimeout);

    if (response.statusCode == 202 || response.statusCode == 200) return;

    final decoded = jsonDecode(response.body);
    final detail = decoded is Map ? decoded['detail'] : null;
    throw Exception(
      detail is String ? detail : 'Password reset request failed',
    );
  }

  Future<String?> getAccessToken() async {
    return _enqueue(_readAccessToken);
  }

  Future<AuthTokenSnapshot> getAccessTokenSnapshot() => _enqueue(() async {
    return AuthTokenSnapshot(
      accessToken: await _readAccessToken(),
      sessionGeneration: _authSessionGeneration,
    );
  });

  Future<String?> _readAccessToken() async {
    if (_memoryAccessToken != null) return _memoryAccessToken;
    if (_rememberSession != true) return null;
    return _storage.read(_accessTokenKey);
  }

  /// Exchanges a remembered refresh token and verifies the resulting session
  /// with the backend profile endpoint. Returns null when no saved session is
  /// available or the backend confirms that it has expired.
  Future<Map<String, dynamic>?> restoreSession() async {
    final logoutGenerationAtStart = _logoutGeneration;
    final refreshToken = await _storage.read(_refreshTokenKey);
    if (logoutGenerationAtStart != _logoutGeneration) return null;
    if (refreshToken == null || refreshToken.isEmpty) return null;

    _memoryAccessToken = null;
    _memoryRefreshToken = refreshToken;
    _rememberSession = true;
    _refreshBlocked = false;
    final outcome = await refreshAccessTokenWithOutcome();
    if (outcome != RefreshOutcome.refreshed) return null;

    return getCurrentUser();
  }

  /// Reads and validates the authenticated profile from `/auth/me`.
  Future<Map<String, dynamic>?> getCurrentUser() => _enqueue(() async {
    final accessToken = await _readAccessToken();
    if (accessToken == null || accessToken.isEmpty) return null;

    final response = await http
        .get(
          Uri.parse(ApiConfig.meEndpoint),
          headers: {
            'Accept': 'application/json',
            'Authorization': 'Bearer $accessToken',
          },
        )
        .timeout(refreshTimeout);

    if (response.statusCode == 401) {
      await _clearLocalCredentials();
      _refreshBlocked = true;
      return null;
    }
    if (response.statusCode != 200) {
      throw RefreshHttpException(response.statusCode);
    }

    final decoded = jsonDecode(response.body);
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('Invalid user profile response');
    }
    return validateUserProfile(decoded);
  });

  static Map<String, dynamic> validateUserProfile(Map<String, dynamic> user) {
    final username = user['username'];
    final role = user['role'];
    final rawBranchId = user['branch_id'];
    final mustChangePassword = user['must_change_password'];
    final branchId = rawBranchId is int
        ? rawBranchId.toString()
        : rawBranchId is String
        ? rawBranchId
        : '';

    if (username is! String || username.trim().isEmpty) {
      throw const FormatException('Invalid username in user profile');
    }
    if (role != 'manager' && role != 'employee') {
      throw const FormatException('Unknown user role');
    }
    if (mustChangePassword != null && mustChangePassword is! bool) {
      throw const FormatException('Invalid password-change requirement');
    }
    final parsedBranchId = int.tryParse(branchId);
    if (parsedBranchId == null || parsedBranchId <= 0) {
      throw const FormatException('Invalid branch identifier');
    }

    return {
      ...user,
      'username': username.trim(),
      'role': role,
      'branch_id': parsedBranchId,
      'must_change_password': mustChangePassword ?? false,
    };
  }

  Future<ExpiredSessionCleanupResult> clearExpiredSessionIfCurrent({
    required int sessionGeneration,
    required void Function() clearInMemorySession,
  }) => _enqueue(() async {
    if (_authSessionGeneration != sessionGeneration) {
      return const ExpiredSessionCleanupResult(
        sessionWasCurrent: false,
        localCredentialsCleared: false,
      );
    }

    // This method is called after Refresh has left the shared queue. Keeping
    // the generation check, credential deletes, and in-memory clear in one
    // queued operation prevents a newer Login from being wiped by a stale
    // expiration event.
    _refreshBlocked = true;
    final localCredentialsCleared = await _clearLocalCredentials();
    clearInMemorySession();

    return ExpiredSessionCleanupResult(
      sessionWasCurrent: true,
      localCredentialsCleared: localCredentialsCleared,
    );
  });

  Future<String?> getRefreshToken() async {
    return _enqueue(_readRefreshToken);
  }

  Future<String?> _readRefreshToken() async {
    if (_memoryRefreshToken != null) return _memoryRefreshToken;
    final storedToken = await _storage.read(_refreshTokenKey);
    if (storedToken != null && storedToken.isNotEmpty) {
      _rememberSession = true;
    }
    return storedToken;
  }

  Future<LogoutResult> logout() {
    _logoutGeneration++;
    _authSessionGeneration++;
    _refreshBlocked = true;

    return _enqueue(() async {
      var serverAcknowledged = false;
      try {
        final refreshToken = await _readRefreshToken();

        if (refreshToken != null && refreshToken.isNotEmpty) {
          final response = await http
              .post(
                Uri.parse(ApiConfig.logoutEndpoint),
                headers: {'Content-Type': 'application/json'},
                body: jsonEncode({'refresh_token': refreshToken}),
              )
              .timeout(const Duration(seconds: 10));

          if (response.statusCode == 200) {
            final data = jsonDecode(response.body);
            serverAcknowledged =
                data is Map && data['message'] == 'Logged out successfully';
          }
        }
      } catch (_) {
        // Remote logout could not be confirmed; still clear local credentials.
      }

      final localCredentialsCleared = await _clearLocalCredentials();
      return LogoutResult(
        serverAcknowledged: serverAcknowledged,
        localCredentialsCleared: localCredentialsCleared,
      );
    });
  }

  Future<bool> refreshAccessToken() {
    return refreshAccessTokenWithOutcome().then(
      (outcome) => outcome == RefreshOutcome.refreshed,
    );
  }

  Future<RefreshOutcome> refreshAccessTokenWithOutcome() {
    final inFlight = _refreshInFlight;
    if (inFlight != null) {
      return inFlight;
    }

    late final Future<RefreshOutcome> refresh;
    refresh =
        _enqueue(() async {
          if (_refreshBlocked) return RefreshOutcome.blocked;
          return _refreshAccessToken();
        }).whenComplete(() {
          if (identical(_refreshInFlight, refresh)) {
            _refreshInFlight = null;
          }
        });
    _refreshInFlight = refresh;
    return refresh;
  }

  Future<RefreshOutcome> _refreshAccessToken() async {
    final refreshToken = await _readRefreshToken();

    if (refreshToken == null || refreshToken.isEmpty) {
      return RefreshOutcome.noRefreshToken;
    }

    final response = await http
        .post(
          Uri.parse(ApiConfig.refreshEndpoint),
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
          },
          body: jsonEncode({'refresh_token': refreshToken}),
        )
        .timeout(refreshTimeout);

    if (response.statusCode == 401) {
      await _clearLocalCredentials();
      return RefreshOutcome.sessionExpired;
    }

    if (response.statusCode != 200) {
      throw RefreshHttpException(response.statusCode);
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

    try {
      await _storage.write(_accessTokenKey, newAccessToken);
      if (_rememberSession == true) {
        await _storage.write(_refreshTokenKey, newRefreshToken);
      } else {
        await _storage.delete(_refreshTokenKey);
      }
    } catch (_) {
      await _clearLocalCredentials();
      rethrow;
    }

    _memoryAccessToken = newAccessToken;
    _memoryRefreshToken = newRefreshToken;

    return RefreshOutcome.refreshed;
  }
}
