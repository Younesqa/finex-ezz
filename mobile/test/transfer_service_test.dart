import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfer_store.dart';

import 'transfer_test_support.dart';

void main() {
  late MemoryStorage storage;
  late FakeTransferBackend backend;
  late TransferService service;

  setUp(() async {
    AuthService.resetForTesting();
    FinExSession.clear();
    storage = MemoryStorage();
    backend = FakeTransferBackend();
    service = await signedInService(storage, backend);
  });

  Future<List<PendingOperation>> pending() => service.pending();

  test('the key is stored before the request and cleared by success', () async {
    late List<PendingOperation> duringRequest;
    late List<PendingOperation> shownAsUnknown;
    backend.onRequest = (request) async {
      duringRequest = await PendingOperationStore(storage: storage).load('ali');
      shownAsUnknown = await pending();
      return null;
    };

    final outcome = await service.create(createRequest());

    expect(duringRequest.single.key, backend.keys.single);
    expect(duringRequest.single.type, TransferOperationType.create);
    expect(shownAsUnknown, isEmpty);
    expect(outcome.transfer.reference, 'FX-1');
    expect(outcome.qrToken, 'qr-1');
    expect(await pending(), isEmpty);
    expect(issuedTransfers.value.single.reference, 'FX-1');
  });

  test('keys are version 4 UUIDs sent only in the header', () async {
    await service.create(createRequest());
    expect(
      backend.keys.single,
      matches(
        RegExp(
          r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
        ),
      ),
    );
    expect(
      backend.requests.single.headers['content-type'],
      startsWith('application/json'),
    );
    expect(jsonDecode(backend.requests.single.body), {
      'customer_id': 1,
      'beneficiary_id': 2,
      'currency_id': 3,
      'receiving_branch_id': 4,
      'amount': '100.00',
      'fee_amount': '2.50',
    });
  });

  test('nothing is sent when the key cannot be stored', () async {
    storage.failWrites = true;
    await expectLater(
      service.create(createRequest()),
      throwsA(isA<TransferRejected>()),
    );
    expect(backend.requests, isEmpty);
  });

  test('unreadable stored operations block new requests', () async {
    storage.values['pending_transfer_operations.ali'] = '{broken';
    await expectLater(
      service.create(createRequest()),
      throwsA(isA<TransferRejected>()),
    );
    expect(backend.requests, isEmpty);
    expect(storage.values['pending_transfer_operations.ali'], '{broken');
  });

  test('a lost response is retried with the same key and payload', () async {
    backend.loseResponses = 1;
    await expectLater(
      service.create(createRequest()),
      throwsA(isA<TransferOutcomeUnknown>()),
    );
    expect(issuedTransfers.value, isEmpty);

    final outcome = await service.retry((await pending()).single);

    expect(backend.keys.toSet(), hasLength(1));
    expect(backend.requests.map((r) => r.body).toSet(), hasLength(1));
    expect(backend.executed, 1);
    expect(outcome.qrToken, 'qr-1');
    expect(await pending(), isEmpty);
  });

  test('a timeout keeps the key and causes one financial operation', () async {
    service = await signedInService(
      storage,
      backend,
      timeout: const Duration(milliseconds: 30),
    );
    backend.onResponse = () => Future.delayed(const Duration(milliseconds: 80));
    await expectLater(
      service.create(createRequest()),
      throwsA(isA<TransferOutcomeUnknown>()),
    );
    backend.onResponse = null;
    await service.retry((await pending()).single);
    expect(backend.keys.toSet(), hasLength(1));
    expect(backend.executed, 1);
  });

  test('pending keys survive an application restart', () async {
    backend.loseResponses = 1;
    await expectLater(
      service.payout(transferView(status: 'approved'), 9),
      throwsA(isA<TransferOutcomeUnknown>()),
    );
    final key = backend.keys.single;

    AuthService.resetForTesting();
    final restarted = await signedInService(storage, backend);
    final restored = (await restarted.pending()).single;
    expect(restored.key, key);
    expect(restored.payload, {'cashbox_id': 9});
    await restarted.retry(restored);

    expect(backend.keys, [key, key]);
    expect(backend.executed, 1);
    expect(await restarted.pending(), isEmpty);
  });

  test(
    'pressing the action again after a restart resumes the old key',
    () async {
      backend.loseResponses = 1;
      final transfer = transferView(status: 'pending');
      await expectLater(service.collect(transfer, 9), throwsA(anything));
      await service.collect(transfer, 9);
      expect(backend.keys.toSet(), hasLength(1));
    },
  );

  test('an unresolved operation never reuses its key for other data', () async {
    backend.loseResponses = 1;
    await expectLater(service.create(createRequest()), throwsA(anything));
    await expectLater(
      service.create(createRequest(amount: '200')),
      throwsA(isA<PendingOperationExists>()),
    );
    expect(backend.requests, hasLength(1));
  });

  test('a settled operation is not sent again from a stale list', () async {
    backend.loseResponses = 1;
    await expectLater(service.create(createRequest()), throwsA(anything));
    final stale = (await pending()).single;
    await service.retry(stale);
    await expectLater(service.retry(stale), throwsA(isA<TransferRejected>()));
    expect(backend.requests, hasLength(2));
  });

  test('each operation gets its own key', () async {
    await service.create(createRequest());
    await service.create(createRequest());
    await service.collect(transferView(id: 1, status: 'pending'), 9);
    await service.payout(transferView(id: 1, status: 'approved'), 9);
    await service.payout(transferView(id: 2, status: 'approved'), 9);
    expect(backend.keys.toSet(), hasLength(5));
  });

  test('repeated taps share one request, even from another screen', () async {
    final gate = Completer<void>();
    backend.onResponse = () => gate.future;
    final other = TransferService(
      apiClient: service.apiClientForTesting,
      store: PendingOperationStore(storage: storage),
      currentUser: () => 'ali',
    );
    final transfer = transferView(status: 'approved');
    final results = [
      service.payout(transfer, 9),
      service.payout(transfer, 9),
      other.payout(transfer, 9),
    ];
    gate.complete();
    final outcomes = await Future.wait(results);
    expect(backend.requests, hasLength(1));
    expect(outcomes.map((o) => o.journalEntryId).toSet(), hasLength(1));
  });

  test('a business refusal is final and releases the key', () async {
    backend.reply = http.Response(
      jsonEncode({'detail': 'Insufficient payout cashbox balance'}),
      400,
    );
    await expectLater(
      service.payout(transferView(status: 'approved'), 9),
      throwsA(
        isA<TransferRejected>().having(
          (e) => e.message,
          'message',
          'رصيد الصندوق لا يكفي لصرف الحوالة.',
        ),
      ),
    );
    expect(await pending(), isEmpty);

    backend.reply = null;
    await service.payout(transferView(status: 'approved'), 9);
    expect(backend.keys.toSet(), hasLength(2));
  });

  for (final status in [403, 422, 404]) {
    test('$status is final at first but not after an unknown result', () async {
      final refusal = http.Response(jsonEncode({'detail': 'no'}), status);
      backend.reply = refusal;
      await expectLater(
        service.create(createRequest()),
        throwsA(isA<TransferRejected>()),
      );
      expect(await pending(), isEmpty);

      backend
        ..reply = null
        ..loseResponses = 1;
      await expectLater(service.create(createRequest()), throwsA(anything));
      backend.reply = refusal;
      final operation = (await pending()).single;
      await expectLater(
        service.retry(operation),
        throwsA(isA<TransferOutcomeUnknown>()),
      );
      expect((await pending()).single.key, operation.key);
    });
  }

  for (final reply in [
    http.Response('Internal Server Error', 500),
    http.Response('<html>', 201),
    http.Response('{"transaction_id": 1}', 201),
  ]) {
    test('an unclear ${reply.statusCode} reply keeps the key', () async {
      backend.reply = reply;
      await expectLater(
        service.create(createRequest()),
        throwsA(isA<TransferOutcomeUnknown>()),
      );
      expect(await pending(), hasLength(1));
      expect(issuedTransfers.value, isEmpty);
    });
  }

  test(
    'a refused key is reported, never retried and needs a decision',
    () async {
      backend.reply = http.Response(
        jsonEncode({
          'detail': 'Idempotency key reused with different request data',
        }),
        409,
        headers: {'idempotency-status': 'conflict'},
      );
      await expectLater(
        service.create(createRequest()),
        throwsA(isA<TransferKeyConflict>()),
      );
      final refused = (await pending()).single;
      expect(refused.keyRefused, isTrue);
      await expectLater(
        service.retry(refused),
        throwsA(isA<TransferKeyConflict>()),
      );
      expect(backend.requests, hasLength(1));

      await service.dismissRefused(refused);
      expect(await pending(), isEmpty);
    },
  );

  test('an operation with an unknown result cannot be dismissed', () async {
    backend.loseResponses = 1;
    await expectLater(service.create(createRequest()), throwsA(anything));
    final operation = (await pending()).single;
    await expectLater(service.dismissRefused(operation), throwsStateError);
    expect(await pending(), hasLength(1));
  });

  test('another user on the device does not see the operation', () async {
    backend.loseResponses = 1;
    await expectLater(service.create(createRequest()), throwsA(anything));
    final other = TransferService(
      apiClient: service.apiClientForTesting,
      store: PendingOperationStore(storage: storage),
      currentUser: () => 'sara',
    );
    expect(await other.pending(), isEmpty);
    expect(await pending(), hasLength(1));
  });

  test('logout keeps pending operations', () async {
    backend.loseResponses = 1;
    await expectLater(service.create(createRequest()), throwsA(anything));
    await http.runWithClient(
      () => AuthService(storage: storage).logout(),
      () => loginClient(),
    );
    expect(
      await PendingOperationStore(storage: storage).load('ali'),
      hasLength(1),
    );
  });

  test(
    'concurrent operations do not overwrite each other in storage',
    () async {
      backend.loseResponses = 3;
      await Future.wait([
        for (var id = 1; id <= 3; id++)
          expectLater(
            service.payout(transferView(id: id, status: 'approved'), 9),
            throwsA(anything),
          ),
      ]);
      expect((await pending()).map((o) => o.reference).toSet(), {
        '1',
        '2',
        '3',
      });
    },
  );

  test('money is handled as exact decimals', () {
    expect(parseCents('100'), 10000);
    expect(parseCents('0.1'), 10);
    expect(parseCents('1234567890123456.78'), 123456789012345678);
    for (final bad in ['', '.', '1.234', '-1', '1e3', 'NaN', '1,000']) {
      expect(parseCents(bad), isNull, reason: bad);
    }
    expect(formatCents(5), '0.05');
    expect(transferView(status: 'pending').total, '102.50');
  });
}
