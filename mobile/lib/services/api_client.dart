import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'auth_service.dart';
import 'session_manager.dart';

sealed class ApiClientException implements Exception {
  const ApiClientException(this.message, [this.responseBody]);

  final String message;
  final String? responseBody;

  @override
  String toString() => message;
}

/// HTTP 422. [responseBody] holds the server's reasons for the caller to read;
/// [message] never contains it, because messages end up in logs and on screens.
class ValidationError extends ApiClientException {
  const ValidationError(String? responseBody)
    : super('The server rejected the submitted data (HTTP 422).', responseBody);
}

class SessionExpired extends ApiClientException {
  const SessionExpired() : super('The session has expired. Please sign in.');
}

class NetworkError extends ApiClientException {
  const NetworkError()
    : super('The request failed because of a network error.');
}

class TimeoutError extends ApiClientException {
  const TimeoutError() : super('The request timed out.');
}

class Unauthorized extends ApiClientException {
  const Unauthorized() : super('The request remains unauthorized.');
}

/// HTTP 403. [responseBody] holds the server's reason, as for [ValidationError].
class Forbidden extends ApiClientException {
  const Forbidden([String? responseBody])
    : super('The request is forbidden.', responseBody);
}

class ApiClient {
  static final http.Client _sharedClient = http.Client();

  ApiClient({
    AuthService? authService,
    SessionManager? sessionManager,
    http.Client? client,
    this.timeout = const Duration(seconds: 15),
  }) : _authService = authService ?? AuthService(),
       _sessionManager = sessionManager ?? SessionManager.instance,
       _client = client ?? _sharedClient;

  final AuthService _authService;
  final SessionManager _sessionManager;
  final http.Client _client;
  final Duration timeout;

  Future<http.Response> get(Uri uri, {Map<String, String>? headers}) =>
      request('GET', uri, headers: headers);

  Future<http.Response> post(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? requestTimeout,
  }) => request(
    'POST',
    uri,
    headers: headers,
    body: body,
    requestTimeout: requestTimeout,
  );

  Future<http.Response> put(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) => request('PUT', uri, headers: headers, body: body);

  Future<http.Response> patch(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) => request('PATCH', uri, headers: headers, body: body);

  Future<http.Response> delete(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) => request('DELETE', uri, headers: headers, body: body);

  Future<http.Response> request(
    String method,
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? requestTimeout,
  }) async {
    final effectiveTimeout = requestTimeout ?? timeout;
    final originalSnapshot = await _authService.getAccessTokenSnapshot();
    var token = originalSnapshot.accessToken;
    if (token == null || token.isEmpty) throw const SessionExpired();

    var response = await _send(
      method,
      uri,
      token,
      headers,
      body,
      effectiveTimeout,
    );
    if (response.statusCode == 403) throw Forbidden(response.body);
    if (response.statusCode != 401) return response;

    // A different request may already have rotated the token while this
    // request was in flight. Retry with that token without rotating again.
    final currentSnapshot = await _authService.getAccessTokenSnapshot();
    final currentToken = currentSnapshot.accessToken;
    if (currentSnapshot.sessionGeneration !=
        originalSnapshot.sessionGeneration) {
      if (currentToken == null || currentToken.isEmpty) {
        throw const SessionExpired();
      }
      throw const Unauthorized();
    }
    if (currentToken != null &&
        currentToken.isNotEmpty &&
        currentToken != token) {
      response = await _send(
        method,
        uri,
        currentToken,
        headers,
        body,
        effectiveTimeout,
      );
      return _checkRetriedResponse(response);
    }

    final refreshOutcome = await _refreshWithMappedTransportErrors();
    if (refreshOutcome == RefreshOutcome.sessionExpired) {
      await _sessionManager.handleSessionExpired(
        originalSnapshot.sessionGeneration,
      );
      throw const SessionExpired();
    }
    if (refreshOutcome != RefreshOutcome.refreshed) {
      throw const SessionExpired();
    }

    token = await _authService.getAccessToken() ?? '';
    if (token.isEmpty) throw const SessionExpired();

    response = await _send(method, uri, token, headers, body, effectiveTimeout);
    return _checkRetriedResponse(response);
  }

  Future<RefreshOutcome> _refreshWithMappedTransportErrors() async {
    try {
      return await _authService.refreshAccessTokenWithOutcome();
    } on TimeoutException {
      throw const TimeoutError();
    } on IOException {
      throw const NetworkError();
    } on http.ClientException {
      throw const NetworkError();
    }
  }

  http.Response _checkRetriedResponse(http.Response response) {
    if (response.statusCode == 401) throw const Unauthorized();
    if (response.statusCode == 403) throw Forbidden(response.body);
    if (response.statusCode == 422) {
      throw ValidationError(response.body);
    }
    return response;
  }

  Future<http.Response> _send(
    String method,
    Uri uri,
    String token,
    Map<String, String>? headers,
    Object? body,
    Duration requestTimeout,
  ) async {
    final request = http.Request(method, uri);
    request.headers.addAll({
      'Accept': 'application/json',
      ...?headers,
      'Authorization': 'Bearer $token',
    });
    _setBody(request, body);

    try {
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(requestTimeout);
      _log('$method ${uri.path} -> ${response.statusCode}');
      if (response.statusCode == 422) throw ValidationError(response.body);
      return response;
    } on TimeoutException {
      throw const TimeoutError();
    } on IOException {
      throw const NetworkError();
    } on http.ClientException {
      throw const NetworkError();
    }
  }

  void _setBody(http.Request request, Object? body) {
    if (body == null) return;
    if (body is String) {
      request.body = body;
      return;
    }
    if (body is List<int>) {
      request.bodyBytes = body;
      return;
    }

    final encoded = jsonEncode(body);
    // Set the type first: assigning the body would default it to text/plain.
    if (!_hasHeader(request.headers, 'content-type')) {
      request.headers['content-type'] = 'application/json; charset=utf-8';
    }
    request.body = encoded;
  }

  /// Debug builds only. Never pass bodies, headers or tokens: they carry
  /// passwords and credentials.
  static void _log(String line) {
    assert(() {
      // ignore: avoid_print
      print('[API Client] $line');
      return true;
    }());
  }

  bool _hasHeader(Map<String, String> headers, String name) =>
      headers.keys.any((key) => key.toLowerCase() == name);
}
