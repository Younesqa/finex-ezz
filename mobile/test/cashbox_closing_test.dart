import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/cashbox_closing_screen.dart';
import 'package:mobile/cashbox_closings_screen.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/services/cashbox_closing_service.dart';
import 'package:mobile/services/notification_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _currency(
  int id,
  String code,
  String expected, [
  String? counted,
  String? difference,
]) => {
  'currency_id': id,
  'currency_code': code,
  'opening_balance': '0.00',
  'total_in': expected,
  'total_out': '0.00',
  'expected': expected,
  'counted': ?counted,
  'difference': ?difference,
};

Map<String, dynamic> _closing(
  String status, {
  String difference = '0.00',
  String? reason,
}) => {
  'closing_id': 7,
  'status': status,
  'employee_id': 9,
  'employee_name': 'علي الموظف',
  'opened_at': null,
  'created_at': '2027-01-01T15:00:00Z',
  'notes': null,
  'decided_by_name': status == 'pending' ? null : 'مدير الفرع',
  'decided_at': status == 'pending' ? null : '2027-01-01T16:00:00Z',
  'decision_reason': reason,
  'journal_entry_id': null,
  'reopened_at': null,
  'currencies': [_currency(3, 'USD', '100.00', '95.00', difference)],
};

Map<String, dynamic> _shift([Map<String, dynamic>? closing]) => {
  'status': closing?['status'] ?? 'open',
  'opened_at': null,
  'currencies': [_currency(3, 'USD', '100.00'), _currency(1, 'ILS', '0.00')],
  'closing': closing,
};

void main() {
  tearDown(FinExSession.clear);

  void employee() => FinExSession.setVerifiedSession(
    user: 'ali',
    branch: '1',
    branchLabel: 'الخليل',
    manager: false,
  );

  CashboxClosingService serviceOf(RecordingApi api) =>
      CashboxClosingService(apiClient: api.client);

  final close = find.byKey(const ValueKey('close-cashbox'));

  Future<void> count(WidgetTester tester, String usd, String ils) async {
    await tester.enterText(find.byKey(const ValueKey('counted-USD')), usd);
    await tester.enterText(find.byKey(const ValueKey('counted-ILS')), ils);
    await tester.pumpAndSettle();
  }

  testWidgets('cash that agrees is closed, and opened again', (tester) async {
    Map<String, dynamic>? closing;
    final api = await RecordingApi.signIn((request) {
      if (request.url.path.endsWith('/reopen')) {
        closing = null;
        return jsonReply(_shift());
      }
      if (request.method == 'POST') {
        return jsonReply(closing = _closing('closed'), 201);
      }
      return jsonReply(_shift(closing));
    });
    employee();
    await showScreen(tester, CashboxClosingScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(close).onPressed, isNull);
    await count(tester, '100', '');
    expect(tester.widget<FilledButton>(close).onPressed, isNull);
    await count(tester, '100', '0');
    expect(find.text('مطابق'), findsNWidgets(2));
    await tester.tap(close);
    await tester.pumpAndSettle();
    expect(find.textContaining('إلى مدير الفرع'), findsNothing);
    await tester.tap(find.text('تأكيد الإغلاق'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('POST').single.body), {
      'counts': [
        {'currency_id': 3, 'expected': '100.00', 'counted': '100.00'},
        {'currency_id': 1, 'expected': '0.00', 'counted': '0.00'},
      ],
    });
    expect(close, findsNothing);
    await tester.tap(find.text('فتح وردية جديدة'));
    await tester.pumpAndSettle();
    expect(api.sent('POST').last.url.path, endsWith('/closings/7/reopen'));
    expect(close, findsOneWidget);
    expect(find.text('مطابق'), findsNothing);
  });

  testWidgets('a difference needs a reason and the manager', (tester) async {
    Map<String, dynamic>? closing;
    final api = await RecordingApi.signIn((request) {
      if (request.url.path.endsWith('/cancel')) {
        closing = null;
        return jsonReply(_closing('cancelled', difference: '-5.00'));
      }
      if (request.method == 'POST') {
        closing = _closing('pending', difference: '-5.00');
        return jsonReply(closing!, 201);
      }
      return jsonReply(_shift(closing));
    });
    employee();
    await showScreen(tester, CashboxClosingScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    await count(tester, '95', '0.5');
    expect(find.text('عجز 5.00 USD'), findsOneWidget);
    expect(find.text('زيادة 0.50 ILS'), findsOneWidget);
    await tester.tap(close);
    await tester.pumpAndSettle();
    expect(find.textContaining('اكتب سبب العجز'), findsOneWidget);
    await tester.enterText(
      find.byKey(const ValueKey('closing-notes')),
      'خطأ في الصرف',
    );
    await tester.tap(close);
    await tester.pumpAndSettle();
    expect(find.textContaining('عند موافقته'), findsOneWidget);
    await tester.tap(find.text('تأكيد الإغلاق'));
    await tester.pumpAndSettle();
    final sent = jsonDecode(api.sent('POST').single.body) as Map;
    expect(sent['notes'], 'خطأ في الصرف');
    expect((sent['counts'] as List).last['counted'], '0.50');
    expect(find.text('الفروقات: عجز 5.00 USD'), findsOneWidget);
    await tester.tap(find.text('إلغاء الإغلاق وإعادة العد'));
    await tester.pumpAndSettle();
    expect(close, findsOneWidget);
  });

  testWidgets('after a lost answer the state of the server is shown', (
    tester,
  ) async {
    Map<String, dynamic>? closing;
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') {
        closing = _closing('closed');
        throw http.ClientException('lost');
      }
      return jsonReply(_shift(closing));
    });
    await showScreen(tester, CashboxClosingScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    await count(tester, '100', '0');
    await tester.tap(close);
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد الإغلاق'));
    await tester.pumpAndSettle();
    expect(find.text('فتح وردية جديدة'), findsOneWidget);
  });

  testWidgets('a refusal keeps what was counted', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'POST'
          ? jsonReply({'detail': 'تغيّر رصيد صندوقك أثناء العد.'}, 409)
          : jsonReply(_shift()),
    );
    await showScreen(tester, CashboxClosingScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    await count(tester, '100', '0');
    await tester.tap(close);
    await tester.pumpAndSettle();
    await tester.tap(find.text('تأكيد الإغلاق'));
    await tester.pumpAndSettle();
    expect(find.text('تغيّر رصيد صندوقك أثناء العد.'), findsOneWidget);
    expect(find.text('مطابق'), findsNWidgets(2));
  });

  testWidgets('a manager approves or rejects; an employee cannot', (
    tester,
  ) async {
    var status = 'pending';
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') {
        final body = jsonDecode(request.body) as Map;
        status = body['decision'] == 'approve' ? 'closed' : 'rejected';
        return jsonReply(_closing(status, difference: '-5.00'));
      }
      final wanted = request.url.queryParameters['status'];
      return jsonReply([
        if (wanted == null || wanted == status)
          _closing(status, difference: '-5.00'),
      ]);
    });
    await showScreen(tester, CashboxClosingsScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    await tester.tap(find.text('رفض'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, 'أعد العد');
    await tester.tap(find.text('تأكيد الرفض'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('POST').single.body), {
      'decision': 'reject',
      'reason': 'أعد العد',
    });
    expect(find.text('لا توجد إغلاقات.'), findsOneWidget);

    status = 'pending';
    await tester.tap(find.byTooltip('تحديث'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('موافقة'));
    await tester.pumpAndSettle();
    expect(find.textContaining('عجز 5.00 USD. تُرحّل'), findsOneWidget);
    await tester.tap(find.text('تأكيد الموافقة'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('POST').last.body), {'decision': 'approve'});

    status = 'pending';
    employee();
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, CashboxClosingsScreen(service: serviceOf(api)));
    await tester.pumpAndSettle();
    expect(find.text('إغلاق #7 — علي الموظف'), findsOneWidget);
    expect(find.text('موافقة'), findsNothing);
  });

  testWidgets('the notification and the menu lead to it', (tester) async {
    final api = await RecordingApi.signIn((request) {
      final path = request.url.path;
      if (path.endsWith('/unread-count')) return jsonReply({'unread_count': 1});
      if (path.contains('/notifications')) {
        final item = {
          'notification_id': 1,
          'notification_type': 'closing_request',
          'title': 'إغلاق صندوق بفرق',
          'message': 'عجز 5.00 USD',
          'is_read': request.method == 'PATCH',
          'created_at': '2027-01-01T10:00:00Z',
          'read_at': null,
          'action_type': 'cashbox_closing',
          'action_id': 7,
        };
        return jsonReply(
          request.method == 'PATCH'
              ? item
              : {'items': [item], 'has_more': false, 'unread_count': 1},
        );
      }
      return jsonReply([_closing('pending', difference: '-5.00')]);
    });
    tester.view
      ..physicalSize = const Size(1080, 4200)
      ..devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        home: ManagerDashboard(
          closingService: serviceOf(api),
          notificationService: NotificationService(apiClient: api.client),
        ),
      ),
    );
    Future<void> settle() async {
      for (var i = 0; i < 3; i++) {
        await tester.pump(const Duration(milliseconds: 400));
      }
    }

    await settle();
    await tester.tap(find.byTooltip('فتح القائمة'));
    await settle();
    final entry = find.text('إغلاق النظام / إغلاق الصندوق');
    expect(
      find.descendant(
        of: find.ancestor(of: entry, matching: find.byType(ListTile)),
        matching: find.text('1'),
      ),
      findsOneWidget,
    );
    Navigator.pop(tester.element(entry));
    await settle();
    await tester.tap(find.byTooltip('الإشعارات'));
    await settle();
    await tester.tap(find.text('إغلاق صندوق بفرق'));
    await settle();
    expect(find.byType(CashboxClosingsScreen), findsOneWidget);
    expect(find.text('موافقة'), findsOneWidget);
  });
}
