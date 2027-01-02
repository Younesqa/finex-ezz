import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/attendance_qr_scanner_screen.dart';
import 'package:mobile/my_attendance_screen.dart';
import 'package:mobile/session_context.dart';

import 'attendance_test_support.dart';
import 'form_test_support.dart';
import 'transfer_test_support.dart';

/// Shows the scanner with a button in place of the camera.
Future<void> showScanner(
  WidgetTester tester,
  FakeAttendanceBackend backend, {
  String code = qrPayload,
}) => showScreen(
  tester,
  AttendanceQrScannerScreen(
    attendanceService: backend.service,
    cameraBuilder: (onCode) => TextButton(
      // The camera may report one code several times.
      onPressed: () => [onCode(code), onCode(code)],
      child: const Text('camera'),
    ),
  ),
);

Future<void> tap(WidgetTester tester, String label) async {
  await tester.tap(find.text(label));
  await tester.pumpAndSettle();
}

void main() {
  tearDown(FinExSession.clear);

  group('scanner', () {
    for (final (open, title) in [
      (false, 'تم تسجيل الدخول'),
      (true, 'تم تسجيل الانصراف'),
    ]) {
      testWidgets('shows "$title" as the server answered', (tester) async {
        final backend = await FakeAttendanceBackend.signIn(open: open);
        await showScanner(tester, backend);
        await tap(tester, 'camera');

        expect(find.text(title), findsOneWidget);
        expect(backend.scans, hasLength(1));
      });
    }

    testWidgets('claims nothing until the answer, then sends the same scan', (
      tester,
    ) async {
      final backend = await FakeAttendanceBackend.signIn();
      backend.failures.addAll([TimeoutException('1'), TimeoutException('2')]);
      await showScanner(tester, backend);
      await tap(tester, 'camera');

      expect(find.text('لم تتأكد نتيجة المسح'), findsOneWidget);
      expect(find.textContaining('تم تسجيل'), findsNothing);
      // No way to start another scan while this one is unknown.
      expect(find.text('camera'), findsNothing);
      expect(find.text('مسح جديد'), findsNothing);

      await tap(tester, 'إعادة الإرسال');
      expect(find.text('تم تسجيل الدخول'), findsOneWidget);
      expect({for (final s in backend.scans) s['client_request_id']}.length, 1);
      expect(backend.recorded, hasLength(1));
    });

    testWidgets('a refusal shows its reason and the next scan is a new one', (
      tester,
    ) async {
      const reason = 'انتهت صلاحية رمز QR. امسح الرمز المعروض حالياً.';
      final backend = await FakeAttendanceBackend.signIn();
      backend.failures.add(jsonReply({'detail': reason}, 409));
      await showScanner(tester, backend);
      await tap(tester, 'camera');

      expect(find.text('لم يُسجَّل المسح'), findsOneWidget);
      expect(find.text(reason), findsOneWidget);

      await tap(tester, 'مسح جديد');
      await tap(tester, 'camera');
      expect(find.text('تم تسجيل الدخول'), findsOneWidget);
      expect({for (final s in backend.scans) s['client_request_id']}.length, 2);
    });

    testWidgets('another kind of code is not sent', (tester) async {
      final backend = await FakeAttendanceBackend.signIn();
      await showScanner(tester, backend, code: 'https://example.com');
      await tap(tester, 'camera');

      expect(find.text('هذا الرمز ليس رمز حضور صالحاً.'), findsOneWidget);
      expect(backend.api.requests, isEmpty);
    });
  });

  group('my attendance', () {
    testWidgets('says when the hours stop by themselves', (tester) async {
      final backend = await FakeAttendanceBackend.signIn(open: true);
      backend.endsAt = '2026-12-17T14:30:00Z';
      await showScreen(
        tester,
        MyAttendanceScreen(attendanceService: backend.service),
      );
      expect(find.textContaining('عند ساعة الإغلاق 16:30'), findsOneWidget);
    });

    testWidgets('shows the open session', (tester) async {
      final backend = await FakeAttendanceBackend.signIn(open: true);
      backend.history = [sessionJson()];
      await showScreen(
        tester,
        MyAttendanceScreen(attendanceService: backend.service),
      );

      expect(find.textContaining('المسح التالي يسجّل الانصراف'), findsOneWidget);
      expect(find.text('مفتوح'), findsOneWidget);
      expect(find.text('لديك دوام يحتاج مراجعة'), findsNothing);
    });

    testWidgets('a session under review is flagged and is not the open one', (
      tester,
    ) async {
      final backend = await FakeAttendanceBackend.signIn(underReview: true);
      backend.history = [
        sessionJson(id: 2, status: 'needs_review'),
        sessionJson(id: 1, status: 'closed', approvedHours: '7.50'),
      ];
      await showScreen(
        tester,
        MyAttendanceScreen(attendanceService: backend.service),
      );

      expect(find.text('لديك دوام يحتاج مراجعة'), findsOneWidget);
      expect(find.text('يحتاج مراجعة'), findsOneWidget);
      expect(find.text('مغلق'), findsOneWidget);
      expect(find.textContaining('المسح التالي يسجّل الدخول'), findsOneWidget);
      // Nothing to approve or correct: the scan is the only action on a record.
      expect(find.byType(TextField), findsNothing);
      expect(
        tester
            .widgetList<ListTile>(find.byType(ListTile))
            .every((tile) => tile.onTap == null),
        isTrue,
      );
      expect(find.byIcon(Icons.edit_outlined), findsNothing);
      expect(find.byIcon(Icons.check_circle), findsNothing);
    });

    testWidgets('without an answer the state is unknown, not "no session"', (
      tester,
    ) async {
      final backend = await FakeAttendanceBackend.signIn(open: true);
      backend.failures.add(TimeoutException('slow'));
      await showScreen(
        tester,
        MyAttendanceScreen(attendanceService: backend.service),
      );

      expect(find.text('تعذر معرفة حالتك الحالية.'), findsOneWidget);
      expect(find.textContaining('انتهت مهلة الاتصال'), findsOneWidget);
      expect(find.textContaining('لا يوجد دوام مفتوح'), findsNothing);
      expect(find.textContaining('لا توجد سجلات'), findsNothing);
    });

    testWidgets('a manager gets no attendance functions', (tester) async {
      final backend = await FakeAttendanceBackend.signIn();
      FakeAttendanceBackend.signInAs(manager: true);
      await showScreen(
        tester,
        MyAttendanceScreen(attendanceService: backend.service),
      );
      expect(find.text('هذا القسم للموظفين فقط.'), findsOneWidget);
      expect(find.text('مسح رمز الحضور'), findsNothing);

      await showScanner(tester, backend);
      expect(find.text('camera'), findsNothing);
      expect(backend.api.requests, isEmpty);
    });
  });
}
