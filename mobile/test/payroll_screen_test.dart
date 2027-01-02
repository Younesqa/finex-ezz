import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/app_theme.dart';
import 'package:mobile/hebron_time.dart';
import 'package:mobile/payroll_screen.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/financial_report_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'theme_audit.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _employee(
  int id,
  String name, {
  int sessions = 2,
  int underReview = 0,
  int withoutWage = 0,
  bool working = false,
  String total = '300.00',
}) => {
  'user_id': id,
  'full_name': name,
  'is_active': true,
  'hourly_wage_ils': '20.00',
  'sessions': sessions,
  'under_review': underReview,
  'without_wage': withoutWage,
  'is_working': working,
  'approved_hours': '7.50',
  'pending_hours': '7.50',
  'approved_pay': '150.00',
  'pending_pay': '150.00',
  'total_pay': total,
};

void main() {
  tearDown(FinExSession.clear);

  String? closesAt;
  var failing = false;

  http.Response answer(http.Request call) {
    if (call.url.path.endsWith('/closing-time')) {
      if (call.method == 'PUT') {
        closesAt = (jsonDecode(call.body) as Map)['closes_at'] as String?;
      }
      return jsonReply({'closes_at': closesAt == null ? null : '$closesAt:00'});
    }
    if (failing) return jsonReply({'detail': 'x'}, 500);
    return jsonReply({
      'year': 2027,
      'month': 1,
      'closes_at': null,
      'approved_hours': '7.50',
      'pending_hours': '7.50',
      'approved_pay': '150.00',
      'pending_pay': '150.00',
      'total_pay': '300.00',
      'employees': [
        _employee(1, 'سامي', underReview: 1, withoutWage: 1, working: true),
        _employee(2, 'ليلى', sessions: 0, total: '0.00'),
      ],
    });
  }

  Future<RecordingApi> open(WidgetTester tester) async {
    closesAt = null;
    failing = false;
    final api = await RecordingApi.signIn(answer);
    await showScreen(
      tester,
      PayrollScreen(
        service: FinancialReportService(apiClient: api.client),
        attendanceService: AttendanceService(apiClient: api.client),
      ),
    );
    return api;
  }

  Map<String, String> asked(RecordingApi api) => api.requests
      .lastWhere((call) => call.url.path.endsWith('/payroll'))
      .url
      .queryParameters;

  testWidgets('shows the expected pay and what is not in it', (tester) async {
    final api = await open(tester);
    final today = hebronToday();
    expect(asked(api), {'year': '${today.year}', 'month': '${today.month}'});
    for (final text in [
      'مجموع الرواتب المتوقعة',
      'الراتب المتوقع',
      'في الدوام الآن، والساعات محسوبة حتى هذه اللحظة.',
      'لا دوام في هذه الفترة.',
    ]) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
    expect(find.text('300.00 ILS'), findsNWidgets(2));
    expect(find.textContaining('دوام بلا انصراف: 1'), findsOneWidget);
    expect(find.textContaining('دوام بلا أجر ساعة: 1'), findsOneWidget);
  });

  testWidgets('another month, then the year', (tester) async {
    final api = await open(tester);
    final today = hebronToday();
    final next = find.widgetWithIcon(IconButton, Icons.chevron_right);
    expect(tester.widget<IconButton>(next).onPressed, isNull);
    await tester.tap(find.byTooltip('الفترة السابقة'));
    await tester.pumpAndSettle();
    final before = DateTime(today.year, today.month - 1);
    expect(asked(api), {'year': '${before.year}', 'month': '${before.month}'});
    await tester.tap(find.byTooltip('الفترة التالية'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('سنوي'));
    await tester.pumpAndSettle();
    expect(asked(api), {'year': '${today.year}'});
    expect(find.text('${today.year}'), findsOneWidget);
  });

  testWidgets('a manager sets and removes the closing time', (tester) async {
    final api = await open(tester);
    expect(find.text('ساعة الإغلاق: غير محددة'), findsOneWidget);
    await tester.tap(find.byTooltip('تحديد ساعة الإغلاق'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(closesAt, '16:00');
    expect(find.text('ساعة الإغلاق: 16:00'), findsOneWidget);
    // The hours may have changed.
    expect(
      api.requests.where((call) => call.url.path.endsWith('/payroll')),
      hasLength(2),
    );
    await tester.tap(find.byTooltip('إلغاء ساعة الإغلاق'));
    await tester.pumpAndSettle();
    expect(closesAt, isNull);
    expect(find.text('ساعة الإغلاق: غير محددة'), findsOneWidget);
  });

  testWidgets('a failure can be tried again', (tester) async {
    await open(tester);
    failing = true;
    await tester.tap(find.text('سنوي'));
    await tester.pumpAndSettle();
    expect(find.text('300.00 ILS'), findsNothing);
    failing = false;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(find.text('300.00 ILS'), findsNWidgets(2));
  });

  testWidgets('is readable in both themes', (tester) async {
    final api = await open(tester);
    addTearDown(() => ThemeChoice.mode.value = ThemeMode.light);
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      ThemeChoice.mode.value = mode;
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(
        themedApp(
          PayrollScreen(
            key: UniqueKey(),
            service: FinancialReportService(apiClient: api.client),
            attendanceService: AttendanceService(apiClient: api.client),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('سامي'), findsOneWidget);
      expectReadable(auditTheme(), mode.name);
    }
  });
}
