import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/cashbox_balances_screen.dart';
import 'package:mobile/cashbox_statement_screen.dart';
import 'package:mobile/cashboxes_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/cashbox_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart';

const _codes = ['USD', 'ILS', 'JOD', 'EUR'];

Map<String, dynamic> _cashbox(int id, String name, List<String> balances) => {
  'user_id': id,
  'full_name': name,
  'is_active': true,
  'branch_id': 1,
  'branch_name': 'الخليل',
  'balances': [
    for (final (i, code) in _codes.indexed)
      {
        'currency_code': code,
        'balance': balances[i],
        'accounting_enabled': code != 'EUR',
      },
  ],
};

Map<String, dynamic> _movement(int id) => {
  'cashbox_transaction_id': id,
  'currency_code': 'USD',
  'transaction_type': id.isEven ? 'deposit' : 'withdrawal',
  'amount': '$id.00',
  'balance_after': '500.00',
  'created_at': '2026-12-21T10:00:00Z',
  'performed_by': 'علي',
  'transfer_reference': 'FX-$id',
  'journal_entry_number': 'FINEX-$id',
};

void main() {
  late List<Uri> requests;

  Future<CashboxService> serviceFor(
    http.Response Function(Uri uri) answer,
  ) async {
    requests = [];
    AuthService.resetForTesting();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    return CashboxService(
      apiClient: ApiClient(
        authService: auth,
        client: MockClient((request) async {
          requests.add(request.url);
          return answer(request.url);
        }),
      ),
    );
  }

  Future<void> show(WidgetTester tester, Widget screen) async {
    tester.view
      ..physicalSize = const Size(900, 3000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(home: screen));
    await tester.pumpAndSettle();
  }

  Finder balance(int user, String code, String value) => find.descendant(
    of: find.byKey(ValueKey('balance-$user-$code')),
    matching: find.text('$value $code'),
  );

  tearDown(FinExSession.clear);

  testWidgets('shows the four balances separately', (tester) async {
    final service = await serviceFor(
      (_) => jsonReply(
        _cashbox(7, 'علي', ['100.10', '20.20', '0.00', '9999999999999999.99']),
      ),
    );
    await show(tester, CashboxBalancesScreen(service: service));
    expect(balance(7, 'USD', '100.10'), findsOneWidget);
    expect(balance(7, 'ILS', '20.20'), findsOneWidget);
    expect(balance(7, 'JOD', '0.00'), findsOneWidget);
    expect(balance(7, 'EUR', '9999999999999999.99'), findsOneWidget);
    expect(find.textContaining('غير مفعّلة محاسبياً'), findsOneWidget);
    expect(requests.single.path, '/cashboxes/balances');
  });

  testWidgets('shows no balance when loading fails, then retries', (
    tester,
  ) async {
    var fail = true;
    final service = await serviceFor(
      (_) => fail
          ? jsonReply({'detail': 'x'}, 500)
          : jsonReply(_cashbox(7, 'علي', ['1.00', '2.00', '3.00', '4.00'])),
    );
    await show(tester, CashboxBalancesScreen(service: service));
    expect(find.textContaining('تعذر تحميل بيانات الصندوق'), findsOneWidget);
    expect(find.byType(CashboxBalancesList), findsNothing);
    fail = false;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(balance(7, 'EUR', '4.00'), findsOneWidget);
  });

  testWidgets('a manager opens the statement of an employee', (tester) async {
    FinExSession.setVerifiedSession(
      user: 'boss',
      branch: '1',
      branchLabel: '1',
      manager: true,
    );
    final service = await serviceFor(
      (uri) => uri.path.endsWith('/employees')
          ? jsonReply([
              _cashbox(7, 'علي', ['1.00', '2.00', '3.00', '4.00']),
              _cashbox(8, 'سعيد', ['5.00', '6.00', '7.00', '8.00']),
            ])
          : jsonReply({
              'movement_count': 0,
              'currencies': <Object>[],
              'movements': <Object>[],
            }),
    );
    await show(tester, CashboxesScreen(service: service));
    expect(balance(7, 'JOD', '3.00'), findsOneWidget);
    expect(balance(8, 'JOD', '7.00'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('statement-8')));
    await tester.pumpAndSettle();
    expect(find.text('كشف صندوق سعيد'), findsOneWidget);
    expect(requests.last.queryParameters['user_id'], '8');
  });

  testWidgets('an employee cannot list other cashboxes', (tester) async {
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: '1',
      grants: {'manage_cashboxes': true},
    );
    final service = await serviceFor((_) => jsonReply(<Object>[]));
    await show(tester, CashboxesScreen(service: service));
    expect(find.text('صناديق الموظفين متاحة للمدير فقط'), findsOneWidget);
    expect(requests, isEmpty);
  });

  testWidgets('the statement filters by currency and loads pages once', (
    tester,
  ) async {
    final service = await serviceFor((uri) {
      final skip = int.parse(uri.queryParameters['skip']!);
      return jsonReply({
        'movement_count': 3,
        'currencies': [
          {
            'currency_code': 'USD',
            'opening_balance': '10.00',
            'total_in': '6.00',
            'total_out': '4.00',
            'closing_balance': '12.00',
          },
        ],
        // The second page repeats a row, as after a new movement.
        'movements': skip == 0
            ? [_movement(6), _movement(5)]
            : [_movement(5), _movement(4)],
      });
    });
    await show(tester, CashboxStatementScreen(service: service));
    expect(requests.last.queryParameters.containsKey('user_id'), isFalse);
    await tester.tap(find.widgetWithText(ChoiceChip, 'USD'));
    await tester.pumpAndSettle();
    expect(requests.last.queryParameters['currency_code'], 'USD');
    for (final value in ['10.00', '6.00', '4.00', '12.00']) {
      expect(
        find.descendant(
          of: find.byKey(const ValueKey('totals-USD')),
          matching: find.text(value),
        ),
        findsOneWidget,
      );
    }
    await tester.tap(find.text('عرض المزيد'));
    await tester.pumpAndSettle();
    expect(requests.last.queryParameters['skip'], '2');
    expect(find.text('قبض 6.00 USD'), findsOneWidget);
    expect(find.text('صرف 5.00 USD'), findsOneWidget);
    expect(find.text('قبض 4.00 USD'), findsOneWidget);
    expect(find.text('عرض المزيد'), findsNothing);
  });
}
