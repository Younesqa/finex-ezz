import 'dart:async';

import '../session_context.dart';
import 'auth_service.dart';

class SessionExpiredEvent {
  const SessionExpiredEvent({
    required this.sessionGeneration,
    required this.localCredentialsCleared,
  });

  final int sessionGeneration;
  final bool localCredentialsCleared;
}

class SessionExpirationResult {
  const SessionExpirationResult({
    required this.sessionWasCurrent,
    required this.localCredentialsCleared,
    this.event,
  });

  final bool sessionWasCurrent;
  final bool localCredentialsCleared;
  final SessionExpiredEvent? event;
}

class SessionManager {
  SessionManager({required this.authService});

  static final SessionManager instance = SessionManager(
    authService: AuthService(),
  );

  final AuthService authService;
  final StreamController<SessionExpiredEvent> _events =
      StreamController<SessionExpiredEvent>.broadcast(sync: true);
  final Map<int, Future<SessionExpirationResult>> _pending = {};
  final Map<int, SessionExpirationResult> _completed = {};

  Stream<SessionExpiredEvent> get sessionExpiredEvents => _events.stream;

  Future<bool> isCurrentSessionGeneration(int sessionGeneration) async {
    final snapshot = await authService.getAccessTokenSnapshot();
    return snapshot.sessionGeneration == sessionGeneration;
  }

  bool isCurrentSessionGenerationNow(int sessionGeneration) =>
      authService.currentSessionGeneration == sessionGeneration;

  /// Processes a confirmed Refresh 401 after AuthService has left its queue.
  /// Duplicate events for the same generation share one cleanup and one event.
  Future<SessionExpirationResult> handleSessionExpired(int sessionGeneration) {
    final completed = _completed[sessionGeneration];
    if (completed != null) return Future.value(completed);

    final pending = _pending[sessionGeneration];
    if (pending != null) return pending;

    final operation = _processExpiration(sessionGeneration);
    _pending[sessionGeneration] = operation;
    return operation;
  }

  Future<SessionExpirationResult> _processExpiration(
    int sessionGeneration,
  ) async {
    try {
      final cleanup = await authService.clearExpiredSessionIfCurrent(
        sessionGeneration: sessionGeneration,
        clearInMemorySession: FinExSession.clear,
      );

      if (!cleanup.sessionWasCurrent) {
        return const SessionExpirationResult(
          sessionWasCurrent: false,
          localCredentialsCleared: false,
        );
      }

      final event = SessionExpiredEvent(
        sessionGeneration: sessionGeneration,
        localCredentialsCleared: cleanup.localCredentialsCleared,
      );
      final result = SessionExpirationResult(
        sessionWasCurrent: true,
        localCredentialsCleared: cleanup.localCredentialsCleared,
        event: event,
      );
      _events.add(event);
      _completed[sessionGeneration] = result;

      // Keep only a small replay cache; stale generations are rejected by
      // AuthService even after their cached result is evicted.
      if (_completed.length > 32) {
        _completed.remove(_completed.keys.first);
      }
      return result;
    } finally {
      _pending.remove(sessionGeneration);
    }
  }

  Future<void> dispose() => _events.close();
}
