import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/notification_service.dart';
import 'package:mobile/services/pending_operation_store.dart';
import 'package:mobile/services/vault_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/vault_cashboxes_screen.dart';
import 'package:mobile/vault_movement_screen.dart';
import 'package:mobile/vault_requests_screen.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _balance(int id, String code, String amount) => {
  'cashbox_id': id,
  'currency_id': id % 10,
  'currency_code': code,
  'currency_name': code,
  'currency_symbol': null,
  'balance': amount,
  'accounting_enabled': code != 'EUR',
};

Map<String, dynamic> _request(
  int id, {
  String status = 'pending',
  String direction = 'from_vault',
  String? reason,
}) => {
  'request_id': id,
  'direction': direction,
  'currency_code': 'USD',
  'amount': '100.00',
  'notes': 'بداية الوردية',
  'status': status,
  'requested_by': 9,
  'requested_by_name': 'علي الموظف',
  'created_at': '2027-01-01T10:00:00Z',
  'decided_by_name': status == 'pending' ? null : 'مدير الفرع',
  'decided_at': status == 'pending' ? null : '2027-01-01T11:00:00Z',
  'decision_reason': reason,
  'journal_entry_id': status == 'approved' ? 70 : null,
};

final _submit = find.byKey(const ValueKey('vault-submit'));

void main() {
  late MemoryStorage storage;

  setUp(() => storage = MemoryStorage());
  tearDown(FinExSession.clear);

  void become({required bool manager, Map<String, bool> grants = const {}}) =>
      FinExSession.setVerifiedSession(
        user: 'ali',
        branch: '1',
        branchLabel: 'الخليل',
        manager: manager,
        grants: grants,
      );

  /// Called inside the test, where the futures of the store belong to the fake
  /// clock.
  VaultService serviceOf(RecordingApi api) {
    PendingOperationStore.resetForTesting();
    return VaultService(
      apiClient: api.client,
      store: PendingOperationStore(
        storage: storage,
        name: 'pending_vault_operations',
      ),
    );
  }

  http.Response balances(http.Request request) => jsonReply(
    request.url.path.endsWith('/vault')
        ? {
            'branch_id': 1,
            'branch_name': 'الخليل',
            'balances': [_balance(13, 'USD', '900.00'), _balance(12, 'EUR', '0.00')],
          }
        : {
            'balances': [_balance(23, 'USD', '50.00'), _balance(22, 'EUR', '0.00')],
          },
  );

  Future<void> fill(WidgetTester tester, String amount) async {
    await tester.tap(find.byKey(const ValueKey('vault-currency')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('USD').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('vault-amount')), amount);
    await tester.tap(_submit);
    await tester.pumpAndSettle();
  }

  Future<void> confirm(WidgetTester tester) async {
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
  }

  testWidgets('an employee asks the manager for cash', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'POST'
          ? jsonReply(_request(5), 201)
          : balances(request),
    );
    become(manager: false);
    await showScreen(
      tester,
      VaultMovementScreen(
        operation: VaultOperation.issue,
        service: serviceOf(api),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('إرسال الطلب إلى المدير'), findsOneWidget);
    await fill(tester, '100');
    expect(find.textContaining('عند موافقته'), findsOneWidget);
    await confirm(tester);
    final sent = api.sent('POST').single;
    expect(sent.url.path, endsWith('/cashboxes/vault/requests'));
    expect(sent.headers['Idempotency-Key'], isNotEmpty);
    expect(jsonDecode(sent.body), {
      'direction': 'from_vault',
      'currency_id': 3,
      'amount': '100.00',
    });
    expect(find.textContaining('أُرسل الطلب #5'), findsOneWidget);
    expect(storage.values.values.join(), isNot(contains('100.00')));
  });

  testWidgets('no more goes back than the cashbox holds', (tester) async {
    final api = await RecordingApi.signIn(balances);
    await showScreen(
      tester,
      VaultMovementScreen(
        operation: VaultOperation.giveBack,
        service: serviceOf(api),
      ),
    );
    await tester.pumpAndSettle();
    await fill(tester, '50.01');
    expect(find.text('رصيد صندوقك غير كافٍ'), findsOneWidget);
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('a lost answer is repeated with the same key', (tester) async {
    var lose = true;
    final api = await RecordingApi.signIn((request) {
      if (request.method != 'POST') return balances(request);
      if (lose) throw http.ClientException('lost');
      return jsonReply({'status': 'posted'});
    });
    await showScreen(
      tester,
      VaultMovementScreen(
        operation: VaultOperation.capital,
        service: serviceOf(api),
      ),
    );
    await tester.pumpAndSettle();
    await fill(tester, '100');
    await confirm(tester);
    expect(find.text('عملية غير مؤكدة النتيجة'), findsOneWidget);
    expect(tester.widget<FilledButton>(_submit).onPressed, isNull);
    lose = false;
    await tester.tap(find.textContaining('إعادة المحاولة (لا'));
    await tester.pumpAndSettle();
    expect(find.text('عملية غير مؤكدة النتيجة'), findsNothing);

    final bodies = [
      for (final sent in api.sent('POST')) jsonDecode(sent.body) as Map,
    ];
    expect(bodies, hasLength(2));
    expect(bodies.first, bodies.last);
    expect(bodies.first['cashbox_id'], 13);
    expect(bodies.first['idempotency_key'], isNotEmpty);
    expect(api.sent('POST').first.url.path, endsWith('/owner-capital'));
  });

  testWidgets('a refusal is final and shown', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'POST'
          ? jsonReply({'detail': 'رصيد الخزنة غير كافٍ.'}, 409)
          : balances(request),
    );
    await showScreen(
      tester,
      VaultMovementScreen(
        operation: VaultOperation.issue,
        service: serviceOf(api),
      ),
    );
    await tester.pumpAndSettle();
    await fill(tester, '100');
    expect(find.textContaining('وتُرحّل محاسبياً فوراً'), findsOneWidget);
    await confirm(tester);
    expect(find.text('رصيد الخزنة غير كافٍ.'), findsOneWidget);
    expect(tester.widget<FilledButton>(_submit).onPressed, isNotNull);
  });

  testWidgets('a manager approves and rejects', (tester) async {
    final requests = {
      1: _request(1),
      2: _request(2, direction: 'to_vault'),
    };
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') {
        final id = int.parse(request.url.pathSegments[3]);
        final body = jsonDecode(request.body) as Map;
        return jsonReply(
          requests[id] = _request(
            id,
            status: body['decision'] == 'approve' ? 'approved' : 'rejected',
            reason: body['reason'] as String?,
          ),
        );
      }
      final status = request.url.queryParameters['status'];
      return jsonReply([
        for (final item in requests.values)
          if (status == null || item['status'] == status) item,
      ]);
    });
    await showScreen(tester, VaultRequestsScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    expect(find.text('تغذية من الخزنة بقيمة 100.00 USD'), findsOneWidget);
    Finder inCard(int id, String label) => find.descendant(
      of: find.byKey(ValueKey('vault-request-$id')),
      matching: find.text(label),
    );

    await tester.tap(inCard(1, 'موافقة'));
    await tester.pumpAndSettle();
    expect(find.textContaining('سلّمه المبلغ نقداً'), findsOneWidget);
    await tester.tap(find.text('تأكيد الموافقة'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('POST').single.body), {'decision': 'approve'});
    expect(find.byKey(const ValueKey('vault-request-1')), findsNothing);

    await tester.tap(inCard(2, 'رفض'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, 'المبلغ ناقص');
    await tester.tap(find.text('تأكيد الرفض'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('POST').last.body), {
      'decision': 'reject',
      'reason': 'المبلغ ناقص',
    });
    expect(find.text('لا توجد طلبات.'), findsOneWidget);
  });

  testWidgets('an employee may only cancel', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'POST'
          ? jsonReply(_request(1, status: 'cancelled'))
          : jsonReply([_request(1)]),
    );
    become(manager: false);
    await showScreen(tester, VaultRequestsScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    expect(find.text('موافقة'), findsNothing);
    await tester.tap(find.text('إلغاء الطلب'));
    await tester.pumpAndSettle();
    expect(
      api.sent('POST').single.url.path,
      endsWith('/vault/requests/1/cancel'),
    );
  });

  testWidgets('only who may sees what the vault holds', (tester) async {
    final api = await RecordingApi.signIn(balances);
    final service = serviceOf(api);
    become(manager: false);
    await showScreen(tester, VaultCashboxesScreen(service: service));
    expect(find.text('أرصدة الخزنة'), findsNothing);
    expect(find.text('كشف حساب الخزنة'), findsNothing);
    expect(find.text('إضافة مبالغ من الخزنة'), findsOneWidget);

    become(manager: false, grants: {'manage_cashboxes': true});
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, VaultCashboxesScreen(service: service));
    await tester.tap(find.text('أرصدة الخزنة'));
    await tester.pumpAndSettle();
    expect(find.text('900.00 USD'), findsOneWidget);
  });

  testWidgets('the statement of the vault', (tester) async {
    final api = await RecordingApi.signIn(
      (_) => jsonReply({
        'movement_count': 1,
        'currencies': [
          {
            'currency_code': 'USD',
            'opening_balance': '0.00',
            'total_in': '900.00',
            'total_out': '0.00',
            'closing_balance': '900.00',
            'movement_count': 1,
          },
        ],
        'movements': [
          {
            'cashbox_transaction_id': 4,
            'currency_code': 'USD',
            'transaction_type': 'deposit',
            'amount': '900.00',
            'balance_after': '900.00',
            'created_at': '2027-01-01T10:00:00Z',
            'performed_by': 'المدير',
            'notes': 'إعادة إلى الخزنة — علي',
          },
        ],
      }),
    );
    await showScreen(tester, VaultCashboxesScreen(service: serviceOf(api)));
    await tester.tap(find.text('كشف حساب الخزنة'));
    await tester.pumpAndSettle();
    expect(api.requests.single.url.path, endsWith('/vault/statement'));
    expect(find.textContaining('البيان: إعادة إلى الخزنة'), findsOneWidget);
    expect(find.text('الحركات (1)'), findsOneWidget);
  });

  testWidgets('the notification and the menu lead to the requests', (
    tester,
  ) async {
    final api = await RecordingApi.signIn((request) {
      final path = request.url.path;
      if (path.endsWith('/unread-count')) return jsonReply({'unread_count': 1});
      if (path.contains('/notifications')) {
        final item = {
          'notification_id': 1,
          'notification_type': 'vault_request',
          'title': 'طلب خزنة يحتاج موافقتك',
          'message': 'هناك طلب تغذية بقيمة 100.00 USD',
          'is_read': request.method == 'PATCH',
          'created_at': '2027-01-01T10:00:00Z',
          'read_at': null,
          'action_type': 'vault_request',
          'action_id': 1,
        };
        return jsonReply(
          request.method == 'PATCH'
              ? item
              : {'items': [item], 'has_more': false, 'unread_count': 1},
        );
      }
      return jsonReply([_request(1)]);
    });
    tester.view
      ..physicalSize = const Size(1080, 4200)
      ..devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        home: ManagerDashboard(
          vaultService: serviceOf(api),
          notificationService: NotificationService(apiClient: api.client),
        ),
      ),
    );
    Future<void> settle() async {
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pump(const Duration(milliseconds: 500));
    }

    await settle();
    await tester.tap(find.byTooltip('فتح القائمة'));
    await settle();
    expect(
      find.descendant(
        of: find.ancestor(
          of: find.text('الخزنة والصناديق'),
          matching: find.byType(ListTile),
        ),
        matching: find.text('1'),
      ),
      findsOneWidget,
    );
    Navigator.pop(tester.element(find.text('الخزنة والصناديق')));
    await settle();
    await tester.tap(find.byTooltip('الإشعارات'));
    await settle();
    await tester.tap(find.text('طلب خزنة يحتاج موافقتك'));
    await settle();
    expect(find.byType(VaultRequestsScreen), findsOneWidget);
    expect(find.text('موافقة'), findsOneWidget);
  });
}
