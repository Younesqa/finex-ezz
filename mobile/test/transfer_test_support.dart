import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/transfer_service.dart';

class MemoryStorage implements AuthTokenStorage {
  final Map<String, String> values = {};
  bool failWrites = false;

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    if (failWrites) throw StateError('storage is full');
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async => values.remove(key);
}

/// Executes each key once and replays its result, like the real backend.
class FakeTransferBackend {
  final List<http.Request> requests = [];
  final Map<String, http.Response> _results = {};

  /// Answers this instead of executing the operation.
  http.Response? reply;

  /// Executes this many operations but drops their responses.
  int loseResponses = 0;
  Future<http.Response?> Function(http.Request request)? onRequest;
  Future<void> Function()? onResponse;

  int get executed => _results.length;
  List<String> get keys => [
    for (final request in requests) request.headers['Idempotency-Key']!,
  ];

  late final MockClient client = MockClient((request) async {
    requests.add(request);
    await onRequest?.call(request);
    final fixed = reply;
    if (fixed != null) return fixed;
    final response = _results.putIfAbsent(
      request.headers['Idempotency-Key']!,
      () => _execute(request.url.pathSegments),
    );
    await onResponse?.call();
    if (loseResponses > 0) {
      loseResponses--;
      throw http.ClientException('connection lost');
    }
    return response;
  });

  http.Response _execute(List<String> path) {
    final number = _results.length + 1;
    if (path.length == 1) {
      return jsonReply({
        'transaction_id': number,
        'qr_token': 'qr-$number',
        'already_processed': false,
        'transfer': transferJson(id: number, status: 'pending'),
      }, 201);
    }
    final paid = path.last == 'payout';
    return jsonReply({
      'transaction_id': int.parse(path[1]),
      'journal_entry_id': 500 + number,
      'message': 'ok',
      'transfer': transferJson(
        id: int.parse(path[1]),
        status: paid ? 'completed' : 'approved',
      ),
    });
  }
}

http.Response jsonReply(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

MockClient loginClient() => MockClient(
  (request) async => jsonReply({
    'access_token': 'access',
    'refresh_token': 'refresh',
    'message': 'ok',
    'user': {
      'user_id': 7,
      'username': 'ali',
      'full_name': 'Ali',
      'role': 'employee',
      'branch_id': 1,
      'is_active': true,
      'must_change_password': false,
    },
  }),
);

/// A service with a real ApiClient and AuthService, signed in as "ali".
Future<TransferService> signedInService(
  MemoryStorage storage,
  FakeTransferBackend backend, {
  Duration timeout = const Duration(seconds: 15),
}) async {
  final auth = AuthService(storage: storage);
  await http.runWithClient(
    () => auth.login(username: 'ali', password: 'x', rememberMe: true),
    loginClient,
  );
  return TransferService(
    apiClient: ApiClient(
      authService: auth,
      client: backend.client,
      timeout: timeout,
    ),
    store: PendingOperationStore(storage: storage),
    currentUser: () => 'ali',
  );
}

CreateTransferRequest createRequest({String amount = '100'}) =>
    CreateTransferRequest(
      customerId: 1,
      beneficiaryId: 2,
      currencyId: 3,
      receivingBranchId: 4,
      amount: amount,
      fee: '2.5',
      summary: 'test',
    );

Map<String, dynamic> transferJson({int id = 1, required String status}) => {
  'transaction_id': id,
  'transfer_reference': 'FX-$id',
  'transaction_type': 'outgoing_transfer',
  'transaction_status': status,
  'payout_status': switch (status) {
    'completed' => 'paid',
    'cancelled' => 'cancelled',
    _ => 'pending',
  },
  'amount': '100.00',
  'fee_amount': '2.50',
  'currency_id': 3,
  'currency_code': 'USD',
  'sender_name': 'أحمد',
  'beneficiary_name': 'يزن',
  'beneficiary_phone': '0590000000',
  'beneficiary_city': 'رام الله',
  'beneficiary_document_type': null,
  'beneficiary_document_last4': null,
  'sending_branch_id': 1,
  'sending_branch_name': 'الشمال',
  'receiving_branch_id': 4,
  'receiving_branch_name': 'الجنوب',
  'created_at': '2026-12-21T10:00:00Z',
  'paid_at': status == 'completed' ? '2026-12-21T11:00:00Z' : null,
  'cashbox_ids': [9],
};

TransferView transferView({int id = 1, required String status}) =>
    TransferView.fromJson(transferJson(id: id, status: status));
