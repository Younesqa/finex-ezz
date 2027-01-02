import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/audit_logs_screen.dart';
import 'package:mobile/cash_archive_screen.dart';
import 'package:mobile/cashboxes_screen.dart';
import 'package:mobile/directory_report_screen.dart';
import 'package:mobile/financial_statement_screen.dart';
import 'package:mobile/reports_screen.dart';
import 'package:mobile/services/exchange_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/transfers_archive_screen.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _record(
  int id, {
  String operation = 'buy',
  String category = 'quick',
}) => {
  'transaction_id': id,
  'operation': operation,
  'category': category,
  'status': 'completed',
  'base_currency_code': 'USD',
  'quote_currency_code': 'ILS',
  'base_amount': '10.00',
  'quote_amount': '35.00',
  'rate': '3.500000',
  'current_rate': null,
  'customer_name': null,
  'employee_id': 7,
  'employee_name': 'موظف',
  'branch_name': 'الخليل',
  'notes': null,
  'review_notes': null,
  'reviewed_by_name': null,
  'created_at': '2026-12-01T10:00:00Z',
};

void main() {
  tearDown(FinExSession.clear);

  Future<RecordingApi> connect(http.Response Function() answer) =>
      RecordingApi.signIn((_) => answer());

  void employee(Map<String, bool> grants) => FinExSession.setVerifiedSession(
    user: 'sami',
    branch: '1',
    branchLabel: 'الخليل',
    manager: false,
    grants: grants,
  );

  Future<void> tap(WidgetTester tester, String label) async {
    await tester.tap(find.text(label));
    await tester.pumpAndSettle();
  }

  Finder card(int id) => find.textContaining('#$id •');

  const ready = <(String, String, Type)>[
    ('الحوالات', 'أرشيف الحوالات', TransfersArchiveScreen),
    ('حركات الصرافة', 'سجل البيع والشراء', ExchangeReportScreen),
    ('حركات الصرافة', 'العمليات السريعة', ExchangeReportScreen),
    ('حركات الصرافة', 'العمليات النقدية', ExchangeReportScreen),
    ('التقارير المالية', 'قائمة المركز المالي', FinancialStatementScreen),
    ('التقارير المالية', 'قائمة الدخل', FinancialStatementScreen),
    ('التقارير المالية', 'أرصدة الصناديق حسب العملة', CashboxesScreen),
    ('الموظفون والفروع', 'أسماء الموظفين', DirectoryReportScreen),
    ('الموظفون والفروع', 'عناوين المراكز والفروع', DirectoryReportScreen),
    ('الأرشيف والرقابة', 'سجل التدقيق', AuditLogsScreen),
    ('الأرشيف والرقابة', 'أرشيف جميع الحركات المالية', CashArchiveScreen),
  ];

  for (final (group, report, screen) in ready) {
    testWidgets('a manager opens the report $report', (tester) async {
      final api = await connect(() => jsonReply([]));
      await showScreen(
        tester,
        ReportsScreen(exchangeService: ExchangeService(apiClient: api.client)),
      );
      expect(find.textContaining('ربط التطبيق'), findsNothing);
      await tap(tester, group);
      await tester.tap(find.text(report));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byType(screen), findsOneWidget);
    });
  }

  const missing = <(String, String)>[
    ('الموظفون والفروع', 'حركات الموظفين'),
  ];

  for (final (group, report) in missing) {
    testWidgets('$report is marked as not ready and does not open', (
      tester,
    ) async {
      await connect(() => jsonReply([]));
      await showScreen(tester, const ReportsScreen());
      await tap(tester, group);
      final tile = find.widgetWithText(ListTile, report);
      expect(
        find.descendant(of: tile, matching: find.text('قيد التطوير')),
        findsOneWidget,
      );
      await tester.tap(tile);
      await tester.pumpAndSettle();
      expect(find.widgetWithText(AppBar, 'التقارير'), findsOneWidget);
    });
  }

  testWidgets('an employee sees only the reports the server allows', (
    tester,
  ) async {
    employee({'view_financial_reports': true});
    await showScreen(tester, const ReportsScreen());
    expect(find.text('حركات الصرافة'), findsOneWidget);
    for (final group in [
      'الحوالات',
      'الموظفون والفروع',
      'الأرشيف والرقابة',
    ]) {
      expect(find.text(group), findsNothing);
    }
    await tap(tester, 'التقارير المالية');
    expect(find.text('قائمة المركز المالي'), findsOneWidget);
    expect(find.text('قائمة الدخل'), findsOneWidget);
    expect(find.text('أرصدة الصناديق حسب العملة'), findsNothing);
  });

  testWidgets('either transfer permission shows the transfers', (tester) async {
    employee({'view_financial_reports': true, 'payout_transfers': true});
    await showScreen(tester, const ReportsScreen());
    expect(find.text('الحوالات'), findsOneWidget);
  });

  testWidgets('without the permission there are no reports', (tester) async {
    employee({'payout_transfers': true});
    await showScreen(tester, const ReportsScreen());
    expect(find.text('لا تملك صلاحية عرض التقارير'), findsOneWidget);
    expect(find.byType(ListTile), findsNothing);
  });

  group('the exchange report', () {
    final records = [
      _record(1),
      _record(2, operation: 'sell'),
      _record(3, category: 'cash'),
    ];

    Future<void> open(WidgetTester tester, RecordingApi api, {bool? quick}) =>
        showScreen(
          tester,
          ExchangeReportScreen(
            title: 'تقرير',
            quick: quick,
            service: ExchangeService(apiClient: api.client),
          ),
        );

    for (final (quick, ids) in [
      (null, [1, 2, 3]),
      (true, [1, 2]),
      (false, [3]),
    ]) {
      testWidgets('quick=$quick shows operations $ids', (tester) async {
        final api = await connect(() => jsonReply(records));
        await open(tester, api, quick: quick);
        for (final id in [1, 2, 3]) {
          expect(card(id), ids.contains(id) ? findsOneWidget : findsNothing);
        }
        expect(find.textContaining('وقد توجد عمليات أقدم'), findsNothing);
        expect(
          api.requests.last.url.queryParameters['limit'],
          '${ExchangeReportScreen.listLimit}',
        );
      });
    }

    testWidgets('purchases and sales can be told apart', (tester) async {
      final api = await connect(() => jsonReply(records));
      await open(tester, api, quick: true);
      await tap(tester, 'بيع');
      expect(card(1), findsNothing);
      expect(card(2), findsOneWidget);
      await tap(tester, 'شراء');
      expect(card(1), findsOneWidget);
      expect(card(2), findsNothing);
    });

    testWidgets('a full answer warns that older operations may be missing', (
      tester,
    ) async {
      final api = await connect(
        () => jsonReply([for (var id = 1; id <= 100; id++) _record(id)]),
      );
      await open(tester, api, quick: false);
      expect(find.textContaining('وقد توجد عمليات أقدم'), findsOneWidget);
      expect(find.text('لا توجد عمليات مطابقة.'), findsOneWidget);
    });

    testWidgets('a failure is not shown as an empty report', (tester) async {
      var fail = true;
      final api = await connect(
        () => fail ? jsonReply({'detail': 'x'}, 500) : jsonReply(records),
      );
      await open(tester, api);
      expect(find.text('لا توجد عمليات مطابقة.'), findsNothing);
      fail = false;
      await tap(tester, 'إعادة المحاولة');
      expect(card(1), findsOneWidget);
    });
  });
}
