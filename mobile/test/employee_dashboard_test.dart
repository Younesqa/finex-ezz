import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/session_context.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FinExSession.clear();
  });

  testWidgets('employee dashboard matches the complete manager interface', (
    tester,
  ) async {
    FinExSession.setVerifiedSession(
      user: 'employee1',
      branch: '4',
      branchLabel: 'فرع الشمال',
    );

    await tester.pumpWidget(const MaterialApp(home: EmployeeDashboard()));
    await tester.pumpAndSettle();

    expect(find.text('أرصدة الصندوق حسب العملة'), findsOneWidget);
    expect(find.text('أسعار العملات'), findsOneWidget);
    expect(find.text('إصدار حوالة'), findsOneWidget);
    expect(find.text('استلام حوالة'), findsOneWidget);
    expect(find.text('شراء / بيع'), findsOneWidget);
    expect(find.text('الصندوق النقدي'), findsOneWidget);
    expect(find.text('الزبائن'), findsOneWidget);
    expect(find.byType(BottomNavigationBar), findsOneWidget);
    expect(find.text('التقارير'), findsOneWidget);

    await tester.tap(find.byTooltip('فتح القائمة'));
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    final drawerScrollable = find
        .descendant(of: drawer, matching: find.byType(Scrollable))
        .first;
    for (final item in [
      'الإعدادات',
      'طلبات إعادة تعيين كلمات المرور',
      'سجل التدقيق',
      'حركات الصرافة',
      'العملات',
      'الخزنة والصناديق',
      'الزبائن',
      'شركات الصرافة',
      'المالية',
      'وحدات قاعدة البيانات',
      'التقارير',
      'توقع أسعار العملات',
      'إغلاق النظام / إغلاق الصندوق',
    ]) {
      await tester.scrollUntilVisible(
        find.descendant(of: drawer, matching: find.text(item)),
        200,
        scrollable: drawerScrollable,
      );
      expect(
        find.descendant(of: drawer, matching: find.text(item)),
        findsOneWidget,
      );
    }
  });

  testWidgets('transfers tab shows its choices when employee has no grants', (
    tester,
  ) async {
    FinExSession.setVerifiedSession(
      user: 'employee1',
      branch: '4',
      branchLabel: 'فرع الشمال',
    );

    await tester.pumpWidget(const MaterialApp(home: EmployeeDashboard()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(
      find.descendant(
        of: find.byType(BottomNavigationBar),
        matching: find.text('الحوالات'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.text('الحوالات المالية'), findsOneWidget);
    expect(find.text('حوالة صادرة'), findsOneWidget);
    expect(find.text('حوالة واردة'), findsOneWidget);
    expect(find.text('أرشيف الحوالات'), findsOneWidget);
    expect(find.text('لا توجد صلاحيات للحوالات.'), findsOneWidget);

    final outgoingTile = tester.widget<ListTile>(
      find.ancestor(
        of: find.text('حوالة صادرة'),
        matching: find.byType(ListTile),
      ),
    );
    final incomingTile = tester.widget<ListTile>(
      find.ancestor(
        of: find.text('حوالة واردة'),
        matching: find.byType(ListTile),
      ),
    );
    expect(outgoingTile.enabled, isFalse);
    expect(outgoingTile.onTap, isNull);
    expect(incomingTile.enabled, isFalse);
    expect(incomingTile.onTap, isNull);
  });

  testWidgets('transfer grants enable outgoing, incoming, and archive items', (
    tester,
  ) async {
    FinExSession.setVerifiedSession(
      user: 'employee1',
      branch: '4',
      branchLabel: 'فرع الشمال',
      grants: const {
        'issue_transfers': true,
        'payout_transfers': true,
      },
    );

    await tester.pumpWidget(const MaterialApp(home: EmployeeDashboard()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(
      find.descendant(
        of: find.byType(BottomNavigationBar),
        matching: find.text('الحوالات'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    for (final label in ['حوالة صادرة', 'حوالة واردة', 'أرشيف الحوالات']) {
      final tile = tester.widget<ListTile>(
        find.ancestor(of: find.text(label), matching: find.byType(ListTile)),
      );
      expect(tile.enabled, isTrue);
      expect(tile.onTap, isNotNull);
    }
  });
}
