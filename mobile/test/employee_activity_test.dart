import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/employee_activity_screen.dart';
import 'package:mobile/services/financial_report_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _employee(
  int id,
  String name, {
  bool active = true,
  int closings = 0,
  Map<String, Object>? usd,
}) => {
  'user_id': id,
  'full_name': name,
  'is_active': active,
  'closings': closings,
  'currencies': [
    if (usd != null)
      {
        'currency_code': 'USD',
        for (final key in ['issued', 'paid', 'bought', 'sold']) ...{
          '${key}_count': 0,
          key: '0',
        },
        for (final key in [
          'fees',
          'cash_in',
          'cash_out',
          'shortage',
          'surplus',
        ])
          key: '0',
        ...usd,
      },
  ],
};

final _busy = _employee(
  2,
  'عامر',
  closings: 1,
  usd: {
    'issued_count': 3,
    'issued': '1500.00',
    'fees': '12.5',
    'cash_in': '1512.50',
    'shortage': '5.00',
  },
);

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, Widget)> open(http.Response Function() answer) async {
    final api = await RecordingApi.signIn((_) => answer());
    return (
      api,
      EmployeeActivityScreen(
        service: FinancialReportService(apiClient: api.client),
      ),
    );
  }

  testWidgets('shows what each did, and who did nothing last', (tester) async {
    final (api, screen) = await open(
      () => jsonReply([_employee(1, 'أحمد', active: false), _busy]),
    );
    await showScreen(tester, screen);
    for (final text in [
      'حوالات أصدرها (3)',
      '1500.00 + عمولة 12.50',
      '1512.50',
      'عجز عند الإغلاق',
      'مرات إغلاق الصندوق: 1',
      'أحمد (حساب معطّل)',
      'لا حركات في هذه الفترة.',
    ]) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
    for (final text in ['حوالات صرفها', 'شراء عملة', 'دفع الصندوق', 'زيادة']) {
      expect(find.textContaining('$text ('), findsNothing);
    }
    expect(find.text('دفع الصندوق'), findsNothing);
    expect(
      tester.getTopLeft(find.byKey(const ValueKey('employee-2'))).dy,
      lessThan(tester.getTopLeft(find.byKey(const ValueKey('employee-1'))).dy),
    );
    expect(api.requests.single.url.path, '/api/reports/employee-activity');
  });

  testWidgets('the period is today until another is chosen', (tester) async {
    final (api, screen) = await open(() => jsonReply([_busy]));
    await showScreen(tester, screen);
    final now = DateTime.now();
    DateTime sent(String name) =>
        DateTime.parse(api.requests.last.url.queryParameters[name]!);
    void covers(DateTime from) {
      expect(sent('created_from'), from.toUtc());
      expect(
        sent('created_to'),
        DateTime(now.year, now.month, now.day + 1).toUtc(),
      );
    }

    covers(DateTime(now.year, now.month, now.day));
    await tester.tap(find.text('آخر 7 أيام'));
    await tester.pumpAndSettle();
    covers(DateTime(now.year, now.month, now.day - 6));
    await tester.tap(find.text('هذا الشهر'));
    await tester.pumpAndSettle();
    covers(DateTime(now.year, now.month));
  });

  testWidgets('a failure is not shown as no activity', (tester) async {
    var fail = true;
    final (_, screen) = await open(
      () => fail ? jsonReply({'detail': 'x'}, 500) : jsonReply([_busy]),
    );
    await showScreen(tester, screen);
    expect(find.text('عامر'), findsNothing);
    fail = false;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(find.text('عامر'), findsOneWidget);
  });

  testWidgets('is readable in both themes', (tester) async {
    final (_, screen) = await open(
      () => jsonReply([_busy, _employee(1, 'أحمد')]),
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
      expect(find.text('عامر'), findsOneWidget);
      expectReadable(auditTheme(), mode.name);
    }
  });
}
