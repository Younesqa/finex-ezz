import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'attendance_service.dart' show AttendanceErrorKind, AttendanceException;
import 'auth_service.dart' show AuthTokenStorage, platformSecureStorage;

/// What a registered branch screen holds. It opens nothing but the attendance
/// code, and it is no user's session. Never show or log [token].
class DisplayCredential {
  const DisplayCredential({
    required this.deviceId,
    required this.deviceName,
    required this.token,
  });

  final int deviceId;
  final String deviceName;
  final String token;
}

/// Keeps the credential of this device in the platform's secure storage, apart
/// from the user's tokens, so that signing out leaves the screen working.
class DisplayCredentialStore {
  const DisplayCredentialStore([this._storage = platformSecureStorage]);

  static const _key = 'attendance_display_credential';

  final AuthTokenStorage _storage;

  /// Null when this device is not registered or its entry is unreadable; a
  /// manager can then register it again.
  Future<DisplayCredential?> read() async {
    try {
      final json = jsonDecode((await _storage.read(_key))!) as Map;
      return DisplayCredential(
        deviceId: json['device_id'] as int,
        deviceName: json['device_name'] as String,
        token: json['token'] as String,
      );
    } catch (_) {
      return null;
    }
  }

  Future<void> save(DisplayCredential credential) => _storage.write(
    _key,
    jsonEncode({
      'device_id': credential.deviceId,
      'device_name': credential.deviceName,
      'token': credential.token,
    }),
  );

  Future<void> clear() => _storage.delete(_key);
}

class AttendanceQrCode {
  const AttendanceQrCode({required this.payload, required this.remaining});

  final String payload;

  /// How long the code was still valid when the server answered. Both times are
  /// the server's, so the clock of this device does not matter.
  final Duration remaining;

  factory AttendanceQrCode.fromJson(Map<String, dynamic> json) {
    final payload = json['qr_payload'] as String;
    final remaining = DateTime.parse(
      json['expires_at'] as String,
    ).difference(DateTime.parse(json['server_time'] as String));
    if (payload.isEmpty || remaining <= Duration.zero) {
      throw const FormatException('استجابة رمز QR غير صالحة.');
    }
    return AttendanceQrCode(payload: payload, remaining: remaining);
  }
}

/// Reads the current code with the credential of the screen. It does not use
/// ApiClient, which would send a user's token and end that user's session when
/// the screen itself is refused.
class AttendanceDisplayClient {
  AttendanceDisplayClient({http.Client? client})
    : _client = client ?? http.Client();

  static const _timeout = Duration(seconds: 10);

  final http.Client _client;

  Future<AttendanceQrCode> currentCode(DisplayCredential credential) async {
    final http.Response response;
    try {
      response = await _client
          .get(
            Uri.parse('${ApiConfig.attendanceEndpoint}/qr'),
            headers: {
              'Accept': 'application/json',
              'X-Display-Token': credential.token,
            },
          )
          .timeout(_timeout);
    } on TimeoutException {
      throw const AttendanceException(
        AttendanceErrorKind.unconfirmed,
        'انتهت مهلة الاتصال بالخادم.',
      );
    } catch (_) {
      throw const AttendanceException(
        AttendanceErrorKind.unconfirmed,
        'تعذر الاتصال بالخادم.',
      );
    }
    switch (response.statusCode) {
      case 200:
        break;
      case 401:
        throw const AttendanceException(
          AttendanceErrorKind.session,
          'هذا الجهاز غير مصرّح له بعرض الرمز: أُلغي تسجيله أو أن فرعه غير نشط. '
          'راجع مدير الفرع.',
        );
      case 403 || 404 || 409 || 422:
        throw AttendanceException(
          AttendanceErrorKind.forbidden,
          'رفض الخادم طلب الرمز (${response.statusCode}). راجع مدير الفرع.',
        );
      default:
        throw AttendanceException(
          AttendanceErrorKind.unconfirmed,
          'حدث خطأ في الخادم (${response.statusCode}).',
        );
    }
    try {
      return AttendanceQrCode.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
      );
    } catch (_) {
      throw const AttendanceException(
        AttendanceErrorKind.unconfirmed,
        'وصل رد غير مفهوم من الخادم.',
      );
    }
  }

  void close() => _client.close();
}
