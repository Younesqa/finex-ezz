import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/capital_screen.dart';
import 'package:mobile/finance_screen.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/vault_movement_screen.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _deposit(int id, {String? owner, String? voidReason}) => {
  'entry_id': id,
  'cashbox_owner': owner,
  'currency_code': 'USD',
  'amount': '50000.00',
  'notes': 'بداية العمل',
  'created_at': '2027-01-02T10:00:00Z',
  'performed_by': 'علي',
  'void_reason': voidReason,
};

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, VoucherService)> connect(
    List<Map<String, dynamic>> Function(String skip) deposits, {
    http.Response Function()? post,
  }) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'POST'
          ? post!()
          : request.url.path == '/api/capital'
          ? jsonReply({
              'totals': [
                {'currency_code': 'USD', 'amount': '50000.00'},
                {'currency_code': 'ILS', 'amount': '0.00'},
              ],
              'deposits': deposits(request.url.queryParameters['skip']!),
            })
          : jsonReply({'detail': request.url.path}, 404),
    );
    return (api, VoucherService(apiClient: api.client));
  }

  Future<void> tap(WidgetTester tester, String text) async {
    await tester.tap(find.text(text).last);
    await tester.pumpAndSettle();
  }

  testWidgets('shows the totals and where each deposit went', (tester) async {
    final (_, service) = await connect(
      (_) => [
        _deposit(3),
        _deposit(2, owner: 'عامر'),
        _deposit(1, voidReason: 'مبلغ خطأ'),
      ],
    );
    await showScreen(tester, FinanceScreen(service: service));
    await tap(tester, 'رأس مال الفرع');
    expect(find.byType(CapitalScreen), findsOneWidget);
    expect(find.text('0.00 ILS'), findsOneWidget);
    expect(find.text('إيداع في خزنة الفرع'), findsNWidgets(2));
    expect(find.text('إيداع في صندوق عامر'), findsOneWidget);
    expect(find.text('ملغى — مبلغ خطأ'), findsOneWidget);
    expect(find.text('إلغاء الإيداع'), findsNWidgets(2));
  });

  testWidgets('a deposit goes into the vault', (tester) async {
    final (api, service) = await connect((_) => []);
    await showScreen(tester, CapitalScreen(service: service));
    expect(find.text('لم يُسجَّل أي رأس مال لفرعك بعد.'), findsOneWidget);
    await tap(tester, 'إيداع رأس مال في الخزنة');
    final screen = tester.widget<VaultMovementScreen>(
      find.byType(VaultMovementScreen),
    );
    expect(screen.operation, VaultOperation.capital);
    // The list is read again on the way back.
    final before = api.sent('GET').length;
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(api.sent('GET').length, greaterThan(before));
  });

  testWidgets('voiding needs a reason and shows a refusal', (tester) async {
    var refuse = true;
    final (api, service) = await connect(
      (_) => [_deposit(3)],
      post: () => refuse
          ? jsonReply({'detail': 'استُعمل جزء من المبلغ'}, 409)
          : jsonReply(_deposit(3, voidReason: 'مبلغ خطأ')),
    );
    await showScreen(tester, CapitalScreen(service: service));
    Future<void> send(String reason) async {
      await tap(tester, 'إلغاء الإيداع');
      expect(
        find.textContaining('يخرج 50000.00 USD من خزنة الفرع'),
        findsOneWidget,
      );
      await tester.enterText(find.byType(TextField).last, reason);
      await tester.pumpAndSettle();
      await tap(tester, 'إلغاء الإيداع');
    }

    await send('');
    expect(api.sent('POST'), isEmpty);
    await tap(tester, 'رجوع');
    await send('مبلغ خطأ');
    expect(find.text('استُعمل جزء من المبلغ'), findsOneWidget);
    refuse = false;
    await send('مبلغ خطأ');
    final request = api.sent('POST').last;
    expect(request.url.path, '/api/capital/3/void');
    expect(jsonDecode(request.body), {'reason': 'مبلغ خطأ'});
  });

  testWidgets('further pages are added', (tester) async {
    final (_, service) = await connect(
      (skip) => skip == '0'
          ? [for (var id = 60; id > 10; id--) _deposit(id)]
          : [_deposit(5)],
    );
    await showScreen(tester, CapitalScreen(service: service));
    final list = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(
      find.text('عرض المزيد'),
      800,
      scrollable: list,
    );
    await tap(tester, 'عرض المزيد');
    await tester.scrollUntilVisible(find.text('#5'), 800, scrollable: list);
    expect(find.text('عرض المزيد'), findsNothing);
  });

  testWidgets('is readable in both themes', (tester) async {
    final (_, service) = await connect(
      (_) => [_deposit(3), _deposit(1, voidReason: 'مبلغ خطأ')],
    );
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      ThemeChoice.mode.value = mode;
      await tester.pumpWidget(const SizedBox());
      await showScreen(tester, const SizedBox());
      await tester.pumpWidget(
        themedApp(CapitalScreen(key: UniqueKey(), service: service)),
      );
      await tester.pumpAndSettle();
      expect(find.text('ملغى — مبلغ خطأ'), findsOneWidget);
      expectReadable(auditTheme(), mode.name);
    }
  });
}
