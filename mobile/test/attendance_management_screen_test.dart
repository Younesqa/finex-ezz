import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/attendance_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/session_context.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'attendance_test_support.dart';
import 'form_test_support.dart';
import 'transfer_test_support.dart';

/// Lists [records] and approves them like the real backend.
class FakeBranch {
  List<Map<String, dynamic>> records = [];

  /// Failures of the next requests, in order. An exception is thrown after an
  /// approval was saved, as when only the answer is lost.
  final List<Object> failures = [];
  late final RecordingApi api;

  static Future<FakeBranch> signIn(List<Map<String, dynamic>> records) async {
    final branch = FakeBranch()..records = records;
    branch.api = await RecordingApi.signIn(branch._answer);
    return branch;
  }

  http.Response _answer(http.Request request) {
    if (request.url.path.endsWith('/closing-time')) {
      return jsonReply({'closes_at': null});
    }
    final failure = failures.isEmpty ? null : failures.removeAt(0);
    if (failure is http.Response) return failure;
    final http.Response response;
    if (request.method == 'GET') {
      response = jsonReply(records);
    } else {
      final id = int.parse(request.url.pathSegments[2]);
      final body = jsonDecode(request.body) as Map;
      final hours = body['approved_hours'];
      final index = records.indexWhere((r) => r['attendance_id'] == id);
      final approvedAt = records[index]['approved_at'];
      if (body['expected_approved_at'] != approvedAt ||
          approvedAt != null && body['reason'] == null) {
        return jsonReply({'detail': staleApproval}, 409);
      }
      records[index] = sessionJson(
        id: id,
        status: 'closed',
        approvedHours: hours as String,
      );
      response = jsonReply(records[index]);
    }
    if (failure != null) throw failure;
    return response;
  }

  Future<void> show(WidgetTester tester) => showScreen(
    tester,
    AttendanceScreen(
      attendanceService: AttendanceService(apiClient: api.client),
    ),
  );
}

/// Answers each list request when the test completes its gate.
class _GatedService extends AttendanceService {
  final List<Completer<List<AttendanceRecord>>> gates = [];
  int calls = 0;

  @override
  Future<List<AttendanceRecord>> getAttendance({DateTime? from, DateTime? to}) {
    calls++;
    gates.add(Completer());
    return gates.last.future;
  }
}

Future<void> tap(WidgetTester tester, String label) async {
  await tester.tap(find.text(label));
  await tester.pumpAndSettle();
}

/// Text inside the card of the record [id].
Finder inCard(int id, String text) => find.descendant(
  of: find.byKey(ValueKey('attendance-$id')),
  matching: find.textContaining(text),
);

const staleApproval =
    'عدّل مدير آخر اعتماد هذا الدوام. حدّث البيانات وراجعها قبل المتابعة.';
const ownAttendance = 'لا يمكنك مراجعة سجل حضورك.';
const seenAt = '2026-12-17T18:00:00.123456Z';

/// Approved with 7.50 of 8.00 hours; the time has microseconds, as the server's.
Map<String, dynamic> approvedJson() =>
    sessionJson(id: 5, status: 'closed', approvedHours: '7.50')
      ..['approved_at'] = seenAt;

const empty = 'لا توجد سجلات دوام للفترة المختارة.';

void main() {
  tearDown(FinExSession.clear);

  testWidgets('loads the branch records without naming a branch', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 1, status: 'closed'),
    ]);
    await branch.show(tester);

    final request = branch.api.requests.singleWhere(
      (request) => !request.url.path.endsWith('/closing-time'),
    );
    expect(request.url.path, '/api/attendance');
    expect(request.url.queryParameters.keys, {'from', 'to', 'skip', 'limit'});
    expect(find.text('الفرع: الخليل'), findsOneWidget);
    expect(inCard(1, '29 — عز الموظف'), findsOneWidget);
    expect(inCard(1, 'الدخول: '), findsOneWidget);
    expect(inCard(1, 'الساعات الفعلية: 8.00'), findsOneWidget);
  });

  testWidgets('shows progress, then that there are no records', (tester) async {
    final branch = await FakeBranch.signIn([]);
    await tester.pumpWidget(
      MaterialApp(
        home: AttendanceScreen(
          attendanceService: AttendanceService(apiClient: branch.api.client),
        ),
      ),
    );
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(find.text(empty), findsNothing);

    await tester.pumpAndSettle();
    expect(find.byType(LinearProgressIndicator), findsNothing);
    expect(find.text(empty), findsOneWidget);
  });

  testWidgets('an error is not an empty list, and a retry recovers', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([sessionJson(id: 1)]);
    branch.failures.add(TimeoutException('slow'));
    await branch.show(tester);

    expect(find.textContaining('انتهت مهلة الاتصال'), findsOneWidget);
    expect(find.text(empty), findsNothing);
    expect(find.textContaining('الحاضرون الآن'), findsNothing);

    await tap(tester, 'إعادة المحاولة');
    expect(find.textContaining('انتهت مهلة الاتصال'), findsNothing);
    expect(inCard(1, 'حاضر الآن'), findsOneWidget);
  });

  testWidgets('a failed refresh keeps the records and says they are old', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([sessionJson(id: 1)]);
    await branch.show(tester);
    branch.failures.add(http.Response('error', 500));
    await tester.tap(find.byTooltip('تحديث'));
    await tester.pumpAndSettle();

    expect(find.textContaining('حدث خطأ في الخادم (500)'), findsOneWidget);
    expect(find.textContaining('من آخر تحديث ناجح'), findsOneWidget);
    expect(inCard(1, 'حاضر الآن'), findsOneWidget);
  });

  testWidgets('records disappear when the server withdraws access', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([sessionJson(id: 1)]);
    await branch.show(tester);
    branch.failures.add(jsonReply({'detail': 'Forbidden'}, 403));
    await tester.tap(find.byTooltip('تحديث'));
    await tester.pumpAndSettle();

    expect(find.textContaining('ليست لديك صلاحية'), findsOneWidget);
    expect(find.byKey(const ValueKey('attendance-1')), findsNothing);
  });

  testWidgets('the list refreshes by itself', (tester) async {
    final branch = await FakeBranch.signIn([]);
    await branch.show(tester);
    branch.records = [sessionJson(id: 1)];
    await tester.pump(const Duration(seconds: 15));
    await tester.pumpAndSettle();

    expect(inCard(1, 'حاضر الآن'), findsOneWidget);
  });

  testWidgets('each status is distinct and only closed can be approved', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 1),
      sessionJson(id: 2, status: 'closed'),
      sessionJson(id: 3, status: 'needs_review'),
    ]);
    await branch.show(tester);

    const labels = {1: 'حاضر الآن', 2: 'مكتمل', 3: 'يحتاج مراجعة'};
    for (final id in labels.keys) {
      for (final MapEntry(key: owner, value: label) in labels.entries) {
        expect(
          inCard(id, label),
          id == owner ? findsOneWidget : findsNothing,
          reason: 'record $id, $label',
        );
      }
      expect(
        find.descendant(
          of: find.byKey(ValueKey('attendance-$id')),
          matching: find.bySubtype<ButtonStyleButton>(),
        ),
        id == 2 ? findsOneWidget : findsNothing,
      );
      expect(
        inCard(id, 'بانتظار الاعتماد'),
        id == 2 ? findsOneWidget : findsNothing,
      );
    }
    expect(inCard(3, 'أكثر من 16 ساعة'), findsOneWidget);
    // A session under review does not count as present.
    expect(
      find.text('الحاضرون الآن: 1\nبانتظار الاعتماد: 1\nتحتاج مراجعة: 1'),
      findsOneWidget,
    );
    // This phase only says that a review is needed.
    expect(find.textContaining('تصحيح'), findsNothing);
    expect(find.byType(TextField), findsNothing);
  });

  testWidgets('pending and approved attendance differ', (tester) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 1, status: 'closed'),
      sessionJson(id: 2, status: 'closed', approvedHours: '7.50'),
    ]);
    await branch.show(tester);

    expect(inCard(1, 'بانتظار الاعتماد'), findsOneWidget);
    expect(inCard(1, 'الساعات المعتمدة'), findsNothing);
    expect(inCard(1, 'أجر الساعة: 10.00 ILS'), findsOneWidget);
    // Not calculated here: the server answers it with the approval.
    expect(inCard(1, 'المبلغ المستحق:'), findsNothing);
    expect(inCard(1, '80'), findsNothing);

    expect(inCard(2, 'معتمد'), findsWidgets);
    expect(inCard(2, 'بانتظار الاعتماد'), findsNothing);
    expect(inCard(2, 'الساعات المعتمدة: 7.50'), findsOneWidget);
    expect(inCard(2, 'المبلغ المستحق: 75.00 ILS'), findsOneWidget);
    // Approved hours are changed, not approved again.
    expect(find.textContaining('غير متاح'), findsNothing);
    for (final (id, label) in [
      (1, 'اعتماد الساعات'),
      (2, 'تعديل الساعات المعتمدة'),
    ]) {
      expect(
        find.descendant(
          of: find.byKey(ValueKey('attendance-$id')),
          matching: find.bySubtype<ButtonStyleButton>(),
        ),
        findsOneWidget,
      );
      expect(inCard(id, label), findsOneWidget);
    }
  });

  // The server stores an account opened without a wage as 0.00.
  for (final (name, wage, earned) in [
    ('null', null, null),
    ('omitted', '-', '-'),
    ('zero', '0.00', '0.00'),
  ]) {
    testWidgets('$name wages are not shown as an amount', (tester) async {
      final records = [
        sessionJson(id: 1, status: 'closed'),
        sessionJson(id: 2, status: 'closed', approvedHours: '7.50'),
      ];
      for (final record in records) {
        record['hourly_wage_ils'] = wage;
        if (record['earned_ils'] != null) record['earned_ils'] = earned;
        record.removeWhere((_, value) => value == '-');
      }
      final branch = await FakeBranch.signIn(records);
      await branch.show(tester);

      expect(find.text('أجر الساعة: غير محدد'), findsNWidgets(2));
      expect(inCard(2, 'المبلغ المستحق: غير محدد'), findsOneWidget);
      expect(find.textContaining('ILS'), findsNothing);
      expect(find.textContaining('0.00'), findsNothing);
      expect(find.textContaining('null'), findsNothing);

      await tap(tester, 'اعتماد الساعات');
      expect(find.textContaining('لا يوجد أجر ساعة محدد'), findsOneWidget);
    });
  }

  testWidgets('zero approved hours at a real wage are an amount of 0.00', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 1, status: 'closed', approvedHours: '0.00')
        ..['earned_ils'] = '0.00',
    ]);
    await branch.show(tester);
    expect(inCard(1, 'المبلغ المستحق: 0.00 ILS'), findsOneWidget);
  });

  testWidgets('times are those of Hebron, also around its clock change', (
    tester,
  ) async {
    Map<String, dynamic> at(int id, String start, String end) =>
        sessionJson(id: id, status: 'closed')
          ..['checked_in_at'] = start
          ..['checked_out_at'] = end;
    final branch = await FakeBranch.signIn([
      // Winter, and past midnight in Hebron only.
      at(1, '2026-12-20T22:30:00Z', '2026-12-21T06:30:00Z'),
      // Summer time ended this morning, a day earlier than in Israel.
      at(2, '2026-10-24T08:00:00Z', '2026-10-24T16:00:00Z'),
      at(3, '2026-07-01T08:00:00Z', '2026-07-01T16:00:00Z'),
    ]);
    await branch.show(tester);

    expect(inCard(1, 'الدخول: 21/12/2026 00:30'), findsOneWidget);
    expect(inCard(1, 'الانصراف: 21/12/2026 08:30'), findsOneWidget);
    expect(inCard(2, 'الدخول: 24/10/2026 10:00'), findsOneWidget);
    expect(inCard(3, 'الدخول: 01/07/2026 11:00'), findsOneWidget);
  });

  group('refresh', () {
    late _GatedService service;
    Future<void> show(WidgetTester tester) async {
      await FakeBranch.signIn([]);
      service = _GatedService();
      tester.view
        ..physicalSize = const Size(900, 4000)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        MaterialApp(home: AttendanceScreen(attendanceService: service)),
      );
    }

    Future<void> answer(
      WidgetTester tester,
      List<Map<String, dynamic>> records,
    ) async {
      service.gates.removeAt(0).complete([
        for (final record in records) AttendanceRecord.fromJson(record),
      ]);
      await tester.pumpAndSettle();
    }

    testWidgets('never runs beside another request', (tester) async {
      await show(tester);
      // The first answer takes longer than several intervals.
      await tester.pump(const Duration(seconds: 50));
      expect(service.calls, 1);
      await answer(tester, [sessionJson(id: 1)]);

      await tester.pump(const Duration(seconds: 15));
      expect(service.calls, 2);
      // A manual refresh joins the automatic one.
      await tester.tap(find.byTooltip('تحديث'));
      await tester.pump();
      expect(service.calls, 2);
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      await answer(tester, [sessionJson(id: 2)]);
      expect(inCard(2, 'حاضر الآن'), findsOneWidget);
      expect(find.byType(LinearProgressIndicator), findsNothing);
    });

    testWidgets('a long list is read less often', (tester) async {
      await show(tester);
      await answer(tester, [
        for (var id = 1; id <= 250; id++) sessionJson(id: id, status: 'closed'),
      ]);
      await tester.pump(const Duration(seconds: 29));
      expect(service.calls, 1);
      await tester.pump(const Duration(seconds: 1));
      expect(service.calls, 2);
      await answer(tester, []);
    });

    testWidgets('waits behind a dialog and in the background', (tester) async {
      await show(tester);
      await answer(tester, [sessionJson(id: 1, status: 'closed')]);
      await tap(tester, 'اعتماد الساعات');
      await tester.pump(const Duration(minutes: 2));
      expect(service.calls, 1);
      await tap(tester, 'إلغاء');

      final binding = tester.binding;
      binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      await tester.pump(const Duration(minutes: 2));
      expect(service.calls, 1);
      binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump(const Duration(seconds: 15));
      expect(service.calls, 2);
      await answer(tester, []);
    });

    testWidgets('stops when the server refuses access', (tester) async {
      await show(tester);
      service.gates
          .removeAt(0)
          .completeError(
            const AttendanceException(AttendanceErrorKind.forbidden, 'مرفوض'),
          );
      await tester.pumpAndSettle();
      await tester.pump(const Duration(minutes: 5));
      expect(service.calls, 1);

      await tester.tap(find.text('إعادة المحاولة'));
      await tester.pump();
      expect(service.calls, 2);
      await answer(tester, []);
    });

    testWidgets('keeps the employee filter, even without records', (
      tester,
    ) async {
      Map<String, dynamic> of(int id, int user) => sessionJson(id: id)
        ..['user_id'] = user
        ..['employee_number'] = user;
      await show(tester);
      await answer(tester, [of(1, 29), of(2, 30)]);
      await tap(tester, 'كل الموظفين');
      await tester.tap(find.text('30 — عز الموظف').last);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('attendance-1')), findsNothing);

      await tester.pump(const Duration(seconds: 15));
      await answer(tester, [of(1, 29)]);
      expect(find.byKey(const ValueKey('attendance-1')), findsNothing);
      expect(find.text(empty), findsOneWidget);

      await tester.pump(const Duration(seconds: 15));
      await answer(tester, [of(1, 29), of(3, 30)]);
      expect(find.byKey(const ValueKey('attendance-1')), findsNothing);
      expect(find.byKey(const ValueKey('attendance-3')), findsOneWidget);
    });
  });

  testWidgets('approval is confirmed, sent once and refreshed', (tester) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 5, status: 'closed'),
    ]);
    await branch.show(tester);
    await tap(tester, 'اعتماد الساعات');
    expect(find.text('الساعات الفعلية المسجلة: 8.00'), findsOneWidget);
    // Typed on an Arabic keyboard.
    await tester.enterText(find.byType(TextField), '٧٫٥');
    await tap(tester, 'متابعة');

    expect(find.text('هل تريد اعتماد 7.5 ساعة؟'), findsOneWidget);
    expect(branch.api.sent('PATCH'), isEmpty);

    await tap(tester, 'تأكيد');
    final sent = branch.api.sent('PATCH').single;
    expect(sent.url.path, '/api/attendance/5/approval');
    expect(jsonDecode(sent.body), {'approved_hours': '7.5'});
    expect(branch.api.requests.last.method, 'GET');
    expect(find.text('تم اعتماد ساعات عز الموظف.'), findsOneWidget);
    expect(inCard(5, 'المبلغ المستحق: 75.00 ILS'), findsOneWidget);
    expect(inCard(5, 'بانتظار الاعتماد'), findsNothing);
  });

  testWidgets('cancelling at either step sends nothing', (tester) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 5, status: 'closed'),
    ]);
    await branch.show(tester);
    await tap(tester, 'اعتماد الساعات');
    await tap(tester, 'متابعة');
    await tap(tester, 'رجوع');
    await tap(tester, 'إلغاء');

    expect(find.byType(AlertDialog), findsNothing);
    expect(branch.api.sent('PATCH'), isEmpty);
  });

  testWidgets('hours above the recorded ones or malformed are not sent', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 5, status: 'closed'),
    ]);
    await branch.show(tester);
    await tap(tester, 'اعتماد الساعات');

    for (final (input, message) in [
      ('8.01', 'لا يمكن أن تتجاوز'),
      ('10', 'لا يمكن أن تتجاوز'),
      ('', 'أدخل عدد الساعات'),
      ('-1', 'أدخل عدد الساعات'),
      ('7.555', 'أدخل عدد الساعات'),
    ]) {
      await tester.enterText(find.byType(TextField), input);
      await tap(tester, 'متابعة');
      expect(find.textContaining(message), findsOneWidget, reason: input);
      expect(find.text('تأكيد'), findsNothing, reason: input);
    }
    // Exactly the recorded hours are allowed.
    await tester.enterText(find.byType(TextField), '8');
    await tap(tester, 'متابعة');
    expect(find.text('تأكيد'), findsOneWidget);
    expect(branch.api.sent('PATCH'), isEmpty);
  });

  for (final (name, failure, title, message)
      in <(String, Object, String, String)>[
        (
          'a conflict shows the reason of the server',
          jsonReply({
            'detail': 'لا يوجد أجر ساعة سارٍ للموظف وقت الحضور.',
          }, 409),
          'لم يتم اعتماد الساعات',
          'لا يوجد أجر ساعة سارٍ للموظف وقت الحضور.',
        ),
        (
          "a manager's own attendance is refused with the server's reason",
          jsonReply({'detail': ownAttendance}, 403),
          'لم يتم اعتماد الساعات',
          ownAttendance,
        ),
        (
          'invalid data is reported as refused',
          jsonReply({'detail': []}, 422),
          'لم يتم اعتماد الساعات',
          'غير صالحة',
        ),
      ]) {
    testWidgets(name, (tester) async {
      final branch = await FakeBranch.signIn([
        sessionJson(id: 5, status: 'closed'),
      ]);
      await branch.show(tester);
      await tap(tester, 'اعتماد الساعات');
      await tap(tester, 'متابعة');
      branch.failures.add(failure);
      await tap(tester, 'تأكيد');

      expect(find.text(title), findsOneWidget);
      expect(find.textContaining(message), findsOneWidget);
      expect(find.textContaining('تم اعتماد ساعات'), findsNothing);
      await tap(tester, 'حسناً');
      expect(inCard(5, 'بانتظار الاعتماد'), findsOneWidget);
      expect(inCard(5, 'الساعات المعتمدة: '), findsNothing);
    });
  }

  testWidgets('a lost answer is not called a failure; the refresh tells', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([
      sessionJson(id: 5, status: 'closed'),
    ]);
    await branch.show(tester);
    await tap(tester, 'اعتماد الساعات');
    await tap(tester, 'متابعة');
    branch.failures.add(TimeoutException('slow'));
    await tap(tester, 'تأكيد');

    expect(find.text('لم تتأكد نتيجة الاعتماد'), findsOneWidget);
    expect(branch.api.sent('PATCH'), hasLength(1));
    await tap(tester, 'حسناً');
    expect(inCard(5, 'الساعات المعتمدة: 8.00'), findsOneWidget);
  });

  group('a change of approved hours', () {
    final hoursField = find.byKey(const ValueKey('approved-hours'));
    final reasonField = find.byKey(const ValueKey('change-reason'));

    Future<FakeBranch> open(WidgetTester tester) async {
      final branch = await FakeBranch.signIn([approvedJson()]);
      await branch.show(tester);
      await tap(tester, 'تعديل الساعات المعتمدة');
      return branch;
    }

    Future<void> fill(WidgetTester tester, String hours, String reason) async {
      await tester.enterText(hoursField, hours);
      await tester.enterText(reasonField, reason);
      await tap(tester, 'متابعة');
    }

    testWidgets('shows the current values, is confirmed and refreshed', (
      tester,
    ) async {
      final branch = await open(tester);
      expect(find.text('الساعات الفعلية المسجلة: 8.00'), findsOneWidget);
      expect(find.text('الساعات المعتمدة حالياً: 7.50'), findsOneWidget);
      expect(find.text('المبلغ المستحق حالياً: 75.00 ILS'), findsOneWidget);

      await fill(tester, '٦٫٢٥', '  خطأ في الإدخال ');
      expect(
        find.text('هل تريد تعديل الساعات المعتمدة من 7.50 إلى 6.25 ساعة؟'),
        findsOneWidget,
      );
      expect(find.text('السبب: خطأ في الإدخال'), findsOneWidget);
      expect(branch.api.sent('PATCH'), isEmpty);

      await tap(tester, 'تأكيد');
      final sent = branch.api.sent('PATCH').single;
      expect(sent.url.path, '/api/attendance/5/approval');
      expect(jsonDecode(sent.body), {
        'approved_hours': '6.25',
        'reason': 'خطأ في الإدخال',
        'expected_approved_at': seenAt,
      });
      expect(branch.api.requests.last.method, 'GET');
      expect(find.text('تم تعديل ساعات عز الموظف المعتمدة.'), findsOneWidget);
      expect(inCard(5, 'الساعات المعتمدة: 6.25'), findsOneWidget);
    });

    testWidgets('needs a meaningful reason', (tester) async {
      final branch = await open(tester);
      for (final (reason, message) in [
        ('', 'سبب التعديل مطلوب'),
        ('     \n ', 'سبب التعديل مطلوب'),
        ('خطأ', 'من 5 أحرف على الأقل'),
        ('أ ب ج د', 'من 5 أحرف على الأقل'),
        ('12345', 'من 5 أحرف على الأقل'),
      ]) {
        await fill(tester, '6', reason);
        expect(find.textContaining(message), findsOneWidget, reason: reason);
        expect(find.text('تأكيد'), findsNothing, reason: reason);
      }
      await fill(tester, '6', 'خطأ ما');
      expect(find.text('تأكيد'), findsOneWidget);
      expect(branch.api.sent('PATCH'), isEmpty);
    });

    // The server counts code points; a letter with its vowel sign counts twice.
    testWidgets('refuses a reason over 500 characters, and never cuts it', (
      tester,
    ) async {
      final branch = await open(tester);
      for (final reason in ['ب' * 501, 'بَ' * 251]) {
        await fill(tester, '6', reason);
        expect(find.text('الحد الأقصى للسبب 500 حرف.'), findsOneWidget);
        expect(find.text('تأكيد'), findsNothing);
        expect(find.text(reason), findsOneWidget);
      }
      expect(branch.api.sent('PATCH'), isEmpty);

      await fill(tester, '6', 'ب' * 500);
      await tap(tester, 'تأكيد');
      final sent = jsonDecode(branch.api.sent('PATCH').single.body) as Map;
      expect(sent['reason'], 'ب' * 500);
    });

    testWidgets('refuses invalid and unchanged hours', (tester) async {
      final branch = await open(tester);
      for (final (hours, message) in [
        ('8.01', 'لا يمكن أن تتجاوز'),
        ('', 'أدخل عدد الساعات'),
        ('-1', 'أدخل عدد الساعات'),
        ('6.255', 'أدخل عدد الساعات'),
        ('7.5', 'مطابقة للساعات المعتمدة'),
      ]) {
        await fill(tester, hours, 'خطأ في الإدخال');
        expect(find.textContaining(message), findsOneWidget, reason: hours);
        expect(find.text('تأكيد'), findsNothing, reason: hours);
      }
      expect(branch.api.sent('PATCH'), isEmpty);
    });

    testWidgets('keeps the entries on the way back; cancelling sends nothing', (
      tester,
    ) async {
      final branch = await open(tester);
      await fill(tester, '6', 'خطأ في الإدخال');
      await tap(tester, 'رجوع');
      expect(find.text('خطأ في الإدخال'), findsOneWidget);
      await tap(tester, 'إلغاء');
      expect(branch.api.sent('PATCH'), isEmpty);
      expect(inCard(5, 'الساعات المعتمدة: 7.50'), findsOneWidget);
    });

    testWidgets('does not overwrite the change of another manager', (
      tester,
    ) async {
      final branch = await open(tester);
      branch.records = [
        sessionJson(id: 5, status: 'closed', approvedHours: '7.00'),
      ];
      await fill(tester, '6', 'خطأ في الإدخال');
      await tap(tester, 'تأكيد');
      expect(find.text('لم يتم تعديل الساعات'), findsOneWidget);
      expect(find.text(staleApproval), findsOneWidget);
      await tap(tester, 'حسناً');
      expect(inCard(5, 'الساعات المعتمدة: 7.00'), findsOneWidget);
    });

    for (final (name, failure, title, message)
        in <(String, Object, String, String)>[
          (
            "the refusal of a manager's own attendance",
            jsonReply({'detail': ownAttendance}, 403),
            'لم يتم تعديل الساعات',
            ownAttendance,
          ),
          (
            'the refusal of a manager who lost the permission',
            jsonReply({'detail': 'لا تملك صلاحية تنفيذ هذه العملية.'}, 403),
            'لم يتم تعديل الساعات',
            'لا تملك صلاحية تنفيذ هذه العملية.',
          ),
          (
            'the refused field',
            jsonReply({
              'detail': [
                {
                  'type': 'value_error',
                  'loc': ['body', 'reason'],
                  'msg':
                      'Value error, The reason must be at least 5 characters '
                      'of text',
                },
              ],
            }, 422),
            'لم يتم تعديل الساعات',
            'السبب: اكتب سبباً من 5 أحرف',
          ),
          (
            'a lost answer without calling it a failure',
            TimeoutException('slow'),
            'لم تتأكد نتيجة التعديل',
            'ربما وصل التعديل',
          ),
        ]) {
      testWidgets('shows $name', (tester) async {
        final branch = await open(tester);
        await fill(tester, '6', 'خطأ في الإدخال');
        branch.failures.add(failure);
        await tap(tester, 'تأكيد');
        expect(find.text(title), findsOneWidget);
        expect(find.textContaining(message), findsOneWidget);
        expect(branch.api.sent('PATCH'), hasLength(1));
        expect(find.textContaining('تم تعديل ساعات'), findsNothing);
        if (failure is! http.Response) return;

        // Refused: only the server's reason, and nothing changed.
        expect(find.textContaining('سجلات فرع آخر'), findsNothing);
        await tap(tester, 'حسناً');
        expect(branch.api.requests.last.method, 'GET');
        expect(inCard(5, 'الساعات المعتمدة: 7.50'), findsOneWidget);
        expect(inCard(5, 'المبلغ المستحق: 75.00 ILS'), findsOneWidget);
        expect(inCard(5, 'الساعات المعتمدة: 6'), findsNothing);
        expect(find.textContaining('تم تعديل ساعات'), findsNothing);
      });
    }
  });

  testWidgets('an employee gets the refusal and sends no request', (
    tester,
  ) async {
    final branch = await FakeBranch.signIn([sessionJson(id: 1)]);
    FakeAttendanceBackend.signInAs(manager: false);
    await branch.show(tester);
    await tester.pump(const Duration(seconds: 30));

    expect(find.text('هذا القسم للمدير فقط'), findsOneWidget);
    expect(branch.api.requests, isEmpty);
  });

  testWidgets('a manager opens the screen from the dashboard', (tester) async {
    SharedPreferences.setMockInitialValues({});
    FakeAttendanceBackend.signInAs(manager: true);
    tester.view
      ..physicalSize = const Size(1080, 4200)
      ..devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: ManagerDashboard()));
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(find.text('حضور الموظفين'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.byType(AttendanceScreen), findsOneWidget);
  });
}
