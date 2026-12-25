import 'dart:async';

import 'package:flutter/foundation.dart';

import 'services/notification_service.dart';

/// The user's notifications and their unread count, kept up to date while the
/// app is in use. There is no push channel, so it asks the backend regularly.
class NotificationsController extends ChangeNotifier {
  NotificationsController({
    NotificationService? service,
    this.canPoll = _always,
    this.interval = const Duration(seconds: 30),
  }) : _service = service ?? NotificationService();

  static bool _always() => true;

  final NotificationService _service;
  final Duration interval;

  /// Whether anybody can see the count now.
  final bool Function() canPoll;

  /// Null until the first list arrived.
  List<AppNotification>? items;
  int unread = 0;
  bool hasMore = false;
  bool loadingMore = false;
  String? error;

  bool _panelOpen = false;
  bool _accessLost = false;
  bool _disposed = false;
  Timer? _timer;
  Future<void>? _running;

  /// Changes with every read state set here: an answer that was asked for
  /// before is outdated.
  int _changes = 0;

  set panelOpen(bool open) {
    _panelOpen = open;
    if (open) unawaited(refresh());
  }

  /// Asks now and then every [interval]. Joins a request in progress.
  Future<void> refresh() => _running ??= _refresh();

  Future<void> _refresh() async {
    _timer?.cancel();
    try {
      int changes;
      do {
        changes = _changes;
        // The list is needed only where it is seen; the count is cheaper.
        if (_panelOpen) {
          final page = await _service.list();
          if (_disposed) return;
          if (changes == _changes) _merge(page);
        } else {
          final count = await _service.unreadCount();
          if (_disposed) return;
          if (changes == _changes) unread = count;
        }
      } while (changes != _changes);
      error = null;
      _accessLost = false;
    } on NotificationException catch (failure) {
      _failed(failure.message, failure.accessLost);
    } catch (_) {
      _failed('تعذر تحميل الإشعارات.', false);
    } finally {
      _running = null;
      if (!_disposed) {
        notifyListeners();
        // Opened while only the count was asked for.
        if (_panelOpen && items == null && error == null) {
          unawaited(refresh());
        } else {
          _schedule();
        }
      }
    }
  }

  /// What was loaded stays: it is stored, only the update failed.
  void _failed(String message, bool accessLost) {
    error = message;
    _accessLost = accessLost;
    if (accessLost) {
      items = null;
      unread = 0;
    }
  }

  void _schedule() {
    _timer?.cancel();
    if (_accessLost || _disposed) return;
    _timer = Timer(interval, () => canPoll() ? refresh() : _schedule());
  }

  /// The newest page, followed by the older ones that were loaded before.
  void _merge(NotificationPage page) {
    final older = page.hasMore && items != null
        ? items!.where((item) => item.id < page.items.last.id).toList()
        : const <AppNotification>[];
    if (older.isEmpty) hasMore = page.hasMore;
    items = [...page.items, ...older];
    unread = page.unread;
  }

  Future<void> loadMore() async {
    final last = items?.lastOrNull;
    if (last == null || loadingMore) return;
    loadingMore = true;
    notifyListeners();
    await _change(() async {
      final page = await _service.list(beforeId: last.id);
      final known = {for (final item in items ?? const []) item.id};
      items = [
        ...?items,
        ...page.items.where((item) => !known.contains(item.id)),
      ];
      hasMore = page.hasMore;
      unread = page.unread;
    });
    loadingMore = false;
    if (!_disposed) notifyListeners();
  }

  Future<void> setRead(AppNotification item, bool isRead) => _change(() async {
    final changed = await _service.setRead(item.id, isRead);
    _changes++;
    final before = items?.where((old) => old.id == item.id).firstOrNull;
    if (before != null && before.isRead != changed.isRead) {
      unread += changed.isRead ? -1 : 1;
      if (unread < 0) unread = 0;
    }
    items = [
      for (final old in items ?? const <AppNotification>[])
        old.id == changed.id ? changed : old,
    ];
  });

  Future<void> readAll() async {
    final newest = items?.firstOrNull;
    if (newest == null) return;
    await _change(() async {
      await _service.readAll(newest.id);
      _changes++;
    });
    await refresh();
  }

  Future<void> _change(Future<void> Function() action) async {
    try {
      await action();
      error = null;
    } on NotificationException catch (failure) {
      _failed(failure.message, failure.accessLost);
    } catch (_) {
      _failed('تعذر تحديث الإشعارات.', false);
    }
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    super.dispose();
  }
}
