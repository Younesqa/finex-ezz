import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'auth_service.dart';

enum TransferOperationType {
  create('create_transfer'),
  collect('collect_transfer'),
  payout('payout_transfer'),
  exchange('create_exchange'),
  expense('pay_expense'),
  customerVoucher('post_customer_voucher'),
  customerTransfer('post_customer_transfer'),
  vaultRequest('request_vault_movement'),
  vaultCapital('deposit_vault_capital');

  const TransferOperationType(this.wireName);

  final String wireName;
}

/// A financial request whose final result this device has not confirmed yet.
///
/// The key and the payload are stored together: a retry must repeat both.
class PendingOperation {
  const PendingOperation({
    required this.key,
    required this.type,
    required this.reference,
    required this.payload,
    required this.summary,
    required this.createdAt,
    this.keyRefused = false,
  });

  final String key;
  final TransferOperationType type;

  /// The transaction id for collect and payout, a local id for create.
  final String reference;
  final Map<String, dynamic> payload;
  final String summary;
  final DateTime createdAt;

  /// The server refused the key itself, so a retry cannot succeed and the
  /// employee must check the transfer before dismissing the operation.
  final bool keyRefused;

  PendingOperation refused() => PendingOperation(
    key: key,
    type: type,
    reference: reference,
    payload: payload,
    summary: summary,
    createdAt: createdAt,
    keyRefused: true,
  );

  factory PendingOperation.fromJson(Map<String, dynamic> json) =>
      PendingOperation(
        key: json['key'] as String,
        type: TransferOperationType.values.firstWhere(
          (type) => type.wireName == json['type'],
        ),
        reference: json['reference'] as String,
        payload: Map<String, dynamic>.from(json['payload'] as Map),
        summary: json['summary'] as String,
        createdAt: DateTime.parse(json['created_at'] as String),
        keyRefused: json['key_refused'] == true,
      );

  Map<String, dynamic> toJson() => {
    'key': key,
    'type': type.wireName,
    'reference': reference,
    'payload': payload,
    'summary': summary,
    'created_at': createdAt.toIso8601String(),
    'key_refused': keyRefused,
  };
}

/// Keeps unconfirmed operations per user in the app's secure storage.
///
/// Unreadable data throws instead of being dropped, because losing a key could
/// lead to paying twice.
class PendingOperationStore {
  PendingOperationStore({
    AuthTokenStorage? storage,
    this.name = 'pending_transfer_operations',
  }) : _storage = storage ?? platformSecureStorage;

  final AuthTokenStorage _storage;

  /// Operations of different kinds are kept apart.
  final String name;

  /// Changes whenever any stored operation changes.
  static final ValueNotifier<int> revision = ValueNotifier<int>(0);
  static Future<void> _tail = Future<void>.value();

  @visibleForTesting
  static void resetForTesting() => _tail = Future<void>.value();

  String _storageKey(String username) => '$name.$username';

  Future<List<PendingOperation>> load(String username) =>
      _serialized(() => _read(username));

  Future<void> save(String username, PendingOperation operation) =>
      _update(username, (operations) {
        operations.removeWhere((item) => item.key == operation.key);
        operations.add(operation);
      });

  Future<void> remove(String username, String key) => _update(
    username,
    (operations) => operations.removeWhere((item) => item.key == key),
  );

  Future<List<PendingOperation>> _read(String username) async {
    final raw = await _storage.read(_storageKey(username));
    if (raw == null || raw.isEmpty) return [];
    return (jsonDecode(raw) as List)
        .map(
          (item) =>
              PendingOperation.fromJson(Map<String, dynamic>.from(item as Map)),
        )
        .toList();
  }

  Future<void> _update(
    String username,
    void Function(List<PendingOperation> operations) change,
  ) async {
    await _serialized(() async {
      final operations = await _read(username);
      change(operations);
      if (operations.isEmpty) {
        await _storage.delete(_storageKey(username));
      } else {
        await _storage.write(_storageKey(username), jsonEncode(operations));
      }
    });
    revision.value++;
  }

  /// Runs one read-modify-write at a time so that no operation is lost.
  static Future<T> _serialized<T>(Future<T> Function() action) {
    final result = _tail.then((_) => action());
    _tail = result.then<void>((_) {}, onError: (_) {});
    return result;
  }
}

/// A random (version 4) UUID.
String newUuid() {
  final random = Random.secure();
  final bytes = List<int>.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-'
      '${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}
