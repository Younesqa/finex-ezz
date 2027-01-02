import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/cash_archive_screen.dart';
import 'package:mobile/services/voucher_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _movement(
  int id, {
  bool deposit = true,
  String? owner = 'عامر',
  String? kind = 'exchange',
  String? voidReason,
}) => {
  'movement_id': id,
  'is_deposit': deposit,
  'amount': '40.00',
  'currency_code': 'USD',
  'balance_after': '90.00',
  'cashbox_owner': owner,
  'performed_by': 'علي',
  'created_at': '2027-01-02T10:00:00Z',
  'entry_id': 500 + id,
  'kind': kind,
  'category_name': null,
  'description': 'بيان $id',
  'transfer_reference': null,
  'void_reason': voidReason,
  'voids_entry_id': null,
};

http.Response _answer(List<Map<String, dynamic>> movements, {int? count}) =>
    jsonReply({
      'owners': [
        {'user_id': 5, 'full_name': 'عامر'},
      ],
      'totals': movements.isEmpty
          ? <Object>[]
          : [
              {
                'currency_code': 'USD',
                'total_in': '1240.00',
                'total_out': '35.50',
              },
            ],
      'movement_count': count ?? movements.length,
      'movements': movements,
    });

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, Widget)> open(
    http.Response Function(Map<String, String> query) answer,
  ) async {
    final api = await RecordingApi.signIn(
      (request) => answer(request.url.queryParameters),
    );
    return (
      api,
      CashArchiveScreen(service: VoucherService(apiClient: api.client)),
    );
  }

  Future<void> choose(WidgetTester tester, String key, String item) async {
    await tester.tap(find.byKey(ValueKey(key)));
    await tester.pumpAndSettle();
    await tester.tap(find.text(item).last);
    await tester.pumpAndSettle();
  }

  testWidgets('shows the movements, where, and the totals', (tester) async {
    final (_, screen) = await open(
      (_) => _answer([
        _movement(3, deposit: false, kind: 'expense', voidReason: 'خطأ'),
        _movement(2, owner: null, kind: 'capital'),
        _movement(1, kind: 'not known here'),
      ]),
    );
    await showScreen(tester, screen);
    for (final text in [
      'عدد الحركات: 3',
      'مجموع القبض: 1240.00',
      'مجموع الدفع: 35.50',
      'دفع: 40.00 USD',
      'خزنة الفرع — الرصيد بعدها: 90.00 USD',
      'سند #503',
      'إيداع رأس مال',
      'بيان 2',
      'ملغى — خطأ',
      'حركة نقدية',
    ]) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
  });

  testWidgets('the filters are sent', (tester) async {
    final (api, screen) = await open((_) => _answer([]));
    await showScreen(tester, screen);
    expect(find.text('لا توجد حركات بهذه الشروط.'), findsOneWidget);
    expect(api.requests.last.url.path, '/api/cash-archive');
    Map<String, String> sent() => {...api.requests.last.url.queryParameters}
      ..remove('skip')
      ..remove('limit');
    expect(sent(), isEmpty);
    await choose(tester, 'archive-cashbox', 'صندوق عامر');
    expect(sent(), {'user_id': '5'});
    await choose(tester, 'archive-currency', 'ILS');
    await choose(tester, 'archive-type', 'دفع');
    await choose(tester, 'archive-cashbox', 'خزنة الفرع');
    expect(sent(), {
      'vault': 'true',
      'currency_code': 'ILS',
      'type': 'withdrawal',
    });
  });

  testWidgets('further pages follow, also after a failure', (tester) async {
    var fail = true;
    final (_, screen) = await open((query) {
      if (query['skip'] == '0') {
        return _answer([
          for (var id = 60; id > 10; id--) _movement(id),
        ], count: 51);
      }
      if (fail) return jsonReply({'detail': 'x'}, 500);
      return _answer([_movement(11), _movement(5)], count: 51);
    });
    await showScreen(tester, screen);
    final list = find.byType(Scrollable).first;
    Future<void> press(String text) async {
      await tester.scrollUntilVisible(find.text(text), 800, scrollable: list);
      await tester.tap(find.text(text));
      await tester.pumpAndSettle();
    }

    await press('عرض المزيد');
    fail = false;
    await press('إعادة المحاولة');
    await tester.scrollUntilVisible(
      find.text('سند #505'),
      800,
      scrollable: list,
    );
    expect(find.text('سند #511'), findsOneWidget);
    expect(find.text('عرض المزيد'), findsNothing);
  });

  testWidgets('is readable in both themes', (tester) async {
    final (_, screen) = await open(
      (_) => _answer([
        _movement(2, deposit: false, voidReason: 'خطأ'),
        _movement(1),
      ]),
    );
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      ThemeChoice.mode.value = mode;
      await tester.pumpWidget(const SizedBox());
      await showScreen(tester, const SizedBox());
      await tester.pumpWidget(
        themedApp(KeyedSubtree(key: UniqueKey(), child: screen)),
      );
      await tester.pumpAndSettle();
      expect(find.text('ملغى — خطأ'), findsOneWidget);
      expectReadable(auditTheme(), mode.name);
    }
  });
}
