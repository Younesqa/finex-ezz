import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

class NotificationException implements Exception {
  const NotificationException(this.message, {this.accessLost = false});

  final String message;

  /// The session ended or was refused; asking again cannot help.
  final bool accessLost;

  @override
  String toString() => message;
}

/// An event of the system for the signed-in user, stored by the backend.
class AppNotification {
  const AppNotification({
    required this.id,
    required this.type,
    required this.title,
    required this.message,
    required this.isRead,
    required this.createdAt,
    required this.actionType,
    required this.actionId,
  });

  factory AppNotification.fromJson(Map<String, dynamic> json) =>
      AppNotification(
        id: json['notification_id'] as int,
        type: json['notification_type'] as String,
        title: json['title'] as String,
        message: json['message'] as String,
        isRead: json['is_read'] as bool,
        createdAt: DateTime.parse(json['created_at'] as String),
        actionType: json['action_type'] as String?,
        actionId: json['action_id'] as int?,
      );

  final int id;
  final String type, title, message;
  final bool isRead;
  final DateTime createdAt;

  /// The kind and number of the record that the event is about.
  final String? actionType;
  final int? actionId;
}

typedef NotificationPage = ({
  List<AppNotification> items,
  bool hasMore,
  int unread,
});

class NotificationService {
  NotificationService({ApiClient? apiClient}) : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  static Uri _uri([String path = '', Map<String, String>? query]) =>
      Uri.parse('${ApiConfig.notificationsEndpoint}$path')
          .replace(queryParameters: query);

  /// Newest first; [beforeId] continues after the last one of a page.
  Future<NotificationPage> list({int? beforeId}) => _send(
    () => _api.get(
      _uri('', {'limit': '30', if (beforeId != null) 'before_id': '$beforeId'}),
    ),
    (data) => (
      items: [
        for (final item in data['items'] as List)
          AppNotification.fromJson(Map<String, dynamic>.from(item as Map)),
      ],
      hasMore: data['has_more'] as bool,
      unread: data['unread_count'] as int,
    ),
  );

  Future<int> unreadCount() => _send(
    () => _api.get(_uri('/unread-count')),
    (data) => data['unread_count'] as int,
  );

  Future<AppNotification> setRead(int id, bool isRead) => _send(
    () => _api.patch(_uri('/$id'), body: {'is_read': isRead}),
    AppNotification.fromJson,
  );

  /// Everything up to [upToId], the newest one that the user saw. Returns how
  /// many are still unread.
  Future<int> readAll(int upToId) => _send(
    () => _api.post(_uri('/read-all'), body: {'up_to_id': upToId}),
    (data) => data['unread_count'] as int,
  );

  static Future<T> _send<T>(
    Future<http.Response> Function() request,
    T Function(Map<String, dynamic> data) parse,
  ) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw NotificationException(
        describeApiError(error),
        accessLost:
            error is SessionExpired ||
            error is Unauthorized ||
            error is Forbidden,
      );
    }
    try {
      final data = Map<String, dynamic>.from(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map,
      );
      if (response.statusCode == 200) return parse(data);
      final reason = describeDetail(data['detail']);
      if (reason != null) throw NotificationException(reason);
    } on NotificationException {
      rethrow;
    } catch (_) {
      // Neither the expected answer nor a reason.
    }
    throw NotificationException(
      'تعذر تحميل الإشعارات (${response.statusCode}).',
    );
  }
}
