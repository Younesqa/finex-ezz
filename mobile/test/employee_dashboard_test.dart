import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/attendance_screen.dart';
import 'package:mobile/cashbox_balances_screen.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/exchange_screen.dart';
import 'package:mobile/my_attendance_screen.dart';
import 'package:mobile/navigation_access.dart';
import 'package:mobile/session_context.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Drawer entries every signed-in user keeps: reading rates, their own
/// cashbox, statement and closing, customers, settings, and signing out.
const _everyoneDrawer = [
  'الإعدادات',
  'العملات',
  'أسعار التقييم المحاسبي',
  'الخزنة والصناديق',
  'الزبائن',
  'المالية',
  'توقع أسعار العملات',
  'إغلاق النظام / إغلاق الصندوق',
  'تسجيل الخروج',
];

/// What every employee has and a manager does not: a manager cannot scan.
const _attendance = 'دوامي';

/// Drawer entries, each with the permission that shows it (null: managers only).
const _guardedDrawer = <String, String?>{
  'وحدات قاعدة البيانات': 'manage_users',
  'طلبات إعادة تعيين كلمات المرور': null,
  'سجل التدقيق': null,
  'موافقات بيع وشراء العملات': null,
  'موافقات إصدار الحوالات': 'issue_transfers',
  'موافقات الصرف في فرع آخر': 'payout_transfers',
  'طلبات نقل الموظفين': null,
};

const _guardedQuickActions = <String, String>{
  'إصدار حوالة': 'issue_transfers',
  'استلام حوالة': 'payout_transfers',
};

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FinExSession.clear();
  });
  tearDown(FinExSession.clear);

  void signIn({bool manager = false, Map<String, bool> grants = const {}}) {
    FinExSession.setVerifiedSession(
      user: manager ? 'manager1' : 'employee1',
      branch: '4',
      branchLabel: 'فرع الشمال',
      manager: manager,
      grants: grants,
    );
  }

  testWidgets('an employee without grants keeps the core functions only', (
    tester,
  ) async {
    signIn();
    await _pumpDashboard(tester);

    expect(find.text('أرصدة الصندوق حسب العملة'), findsOneWidget);
    expect(find.text('أسعار العملات'), findsOneWidget);
    expect(_quickActions(tester), [
      _attendance,
      'شراء / بيع',
      'الصندوق النقدي',
      'الزبائن',
    ]);
    expect(_tabs(tester), ['الرئيسية', 'الحوالات', 'شراء / بيع', _attendance]);

    expect(await _drawerEntries(tester), [_attendance, ..._everyoneDrawer]);
  });

  testWidgets('no administrative entry is shown to an unauthorised employee', (
    tester,
  ) async {
    signIn(
      grants: const {
        // Unrelated grants must not reveal administrative entries.
        'issue_transfers': true,
        'payout_transfers': true,
        'manage_exchange_rates': true,
      },
    );
    await _pumpDashboard(tester);

    final drawer = await _drawerEntries(tester);
    for (final entry in [
      'طلبات إعادة تعيين كلمات المرور',
      'سجل التدقيق',
      'حضور الموظفين',
      'وحدات قاعدة البيانات',
      'التقارير',
    ]) {
      expect(drawer, isNot(contains(entry)), reason: entry);
    }
    expect(_tabs(tester), isNot(contains('التقارير')));
  });

  for (final MapEntry(key: entry, value: permission)
      in _guardedDrawer.entries) {
    testWidgets('drawer entry "$entry" follows its permission', (tester) async {
      signIn(grants: {if (permission != null) permission: true});
      await _pumpDashboard(tester);

      final drawer = await _drawerEntries(tester);
      if (permission == null) {
        expect(drawer, isNot(contains(entry)), reason: 'managers only');
      } else {
        expect(drawer, contains(entry));
        // Exactly what this grant allows is added to the core entries.
        final added = drawer.where(
          (e) => e != _attendance && !_everyoneDrawer.contains(e),
        );
        expect(
          added.every((e) => _guardedDrawer[e] == permission),
          isTrue,
          reason: '$permission revealed $added',
        );
      }
    });
  }

  for (final MapEntry(key: action, value: permission)
      in _guardedQuickActions.entries) {
    testWidgets('quick action "$action" follows its permission', (
      tester,
    ) async {
      signIn();
      await _pumpDashboard(tester);
      expect(_quickActions(tester), isNot(contains(action)));

      signIn(grants: {permission: true});
      await _pumpDashboard(tester);
      expect(_quickActions(tester), contains(action));
    });
  }

  testWidgets('an employee has the whole customer menu', (
    tester,
  ) async {
    // What the server grants every employee.
    signIn(
      grants: const {
        'view_customers': true,
        'manage_customers': true,
        'view_customer_documents': true,
      },
    );
    await _pumpDashboard(tester);
    await tester.tap(find.text('الزبائن'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.text('إضافة زبون جديد'), findsOneWidget);
    expect(find.text('قائمة الزبائن'), findsOneWidget);
    expect(find.text('كشف تعاملات الزبون'), findsOneWidget);

    await tester.tap(find.text('إضافة زبون جديد'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(AddCustomerScreen), findsOneWidget);
  });

  testWidgets('financial reports reveal the reports tab', (
    tester,
  ) async {
    signIn(grants: const {'view_financial_reports': true});
    await _pumpDashboard(tester);

    expect(_tabs(tester), [
      'الرئيسية',
      'الحوالات',
      'شراء / بيع',
      'التقارير',
      _attendance,
    ]);
    final drawer = await _drawerEntries(tester);
    expect(drawer, isNot(contains('التقارير')));
  });

  testWidgets('a manager sees every entry of the branch dashboard', (
    tester,
  ) async {
    signIn(manager: true);
    await tester.pumpWidget(const MaterialApp(home: ManagerDashboard()));
    await _settle(tester);

    expect(_quickActions(tester), [
      'إصدار حوالة',
      'استلام حوالة',
      'حضور الموظفين',
      'الصندوق النقدي',
      'الزبائن',
    ]);
    expect(_tabs(tester), [
      'الرئيسية',
      'الحوالات',
      'العملات',
      'التقارير',
      'شراء / بيع',
    ]);
    final drawer = await _drawerEntries(tester);
    expect(drawer, containsAll([..._everyoneDrawer, ..._guardedDrawer.keys]));
    expect(drawer, isNot(contains(_attendance)));
    // On the dashboard itself, or not part of the app.
    for (final entry in [
      'التقارير',
      'حضور الموظفين',
      'حركات الصرافة',
      'شركات الصرافة',
    ]) {
      expect(drawer, isNot(contains(entry)), reason: entry);
    }
  });

  testWidgets('the rates table reads from right to left', (tester) async {
    signIn(manager: true);
    await tester.pumpWidget(const MaterialApp(home: ManagerDashboard()));
    await _settle(tester);

    double x(String label) =>
        tester.getCenter(find.text(label, skipOffstage: false).first).dx;
    final columns = [x('زوج العملات'), x('شراء'), x('بيع'), x('التوقع')];
    expect(columns, [...columns]..sort((a, b) => b.compareTo(a)));
    // The rows follow their heading.
    final pair = find.textContaining(' / ', skipOffstage: false).first;
    expect(tester.getCenter(pair).dx, greaterThan(x('شراء')));
  });

  testWidgets('a manager opens the attendance from the quick actions', (
    tester,
  ) async {
    signIn(manager: true);
    await _pumpDashboard(tester);
    await tester.tap(
      find.descendant(
        of: find.byType(SingleChildScrollView),
        matching: find.text('حضور الموظفين'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(AttendanceScreen), findsOneWidget);
  });

  for (final manager in [false, true]) {
    testWidgets('the exchange tab of ${manager ? 'a manager' : 'an employee'} '
        'opens buying and selling', (tester) async {
      signIn(manager: manager);
      if (manager) {
        await tester.pumpWidget(const MaterialApp(home: ManagerDashboard()));
        await _settle(tester);
      } else {
        await _pumpDashboard(tester);
      }

      await tester.tap(
        find.descendant(
          of: find.byType(BottomNavigationBar),
          matching: find.text('شراء / بيع'),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));

      expect(find.byType(ExchangeScreen), findsOneWidget);
    });
  }

  testWidgets('an employee opens their own attendance', (tester) async {
    signIn();
    await _pumpDashboard(tester);

    // From the quick actions and from the bottom bar.
    for (final area in [SingleChildScrollView, BottomNavigationBar]) {
      await tester.tap(
        find.descendant(of: find.byType(area), matching: find.text(_attendance)),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byType(MyAttendanceScreen), findsOneWidget);

      Navigator.of(tester.element(find.byType(MyAttendanceScreen))).pop();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byType(MyAttendanceScreen), findsNothing);
    }
  });

  testWidgets('the cashbox quick action opens the user\'s own balances', (
    tester,
  ) async {
    signIn();
    await _pumpDashboard(tester);

    await tester.tap(find.text('الصندوق النقدي'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.byType(CashboxBalancesScreen), findsOneWidget);
  });

  testWidgets('transfers tab shows its choices when employee has no grants', (
    tester,
  ) async {
    signIn();
    await _pumpDashboard(tester);
    await _openTransfersTab(tester);

    expect(find.text('الحوالات المالية'), findsOneWidget);
    expect(find.text('حوالة صادرة'), findsOneWidget);
    expect(find.text('حوالة واردة'), findsOneWidget);
    expect(find.text('أرشيف الحوالات'), findsOneWidget);
    expect(find.text('لا توجد صلاحيات للحوالات.'), findsOneWidget);

    for (final label in ['حوالة صادرة', 'حوالة واردة']) {
      final tile = tester.widget<ListTile>(
        find.ancestor(of: find.text(label), matching: find.byType(ListTile)),
      );
      expect(tile.enabled, isFalse);
      expect(tile.onTap, isNull);
    }
  });

  testWidgets('transfer grants enable outgoing, incoming, and archive items', (
    tester,
  ) async {
    signIn(grants: const {'issue_transfers': true, 'payout_transfers': true});
    await _pumpDashboard(tester);
    await _openTransfersTab(tester);

    for (final label in ['حوالة صادرة', 'حوالة واردة', 'أرشيف الحوالات']) {
      final tile = tester.widget<ListTile>(
        find.ancestor(of: find.text(label), matching: find.byType(ListTile)),
      );
      expect(tile.enabled, isTrue);
      expect(tile.onTap, isNotNull);
    }
  });

  group('canSeeMenuEntry', () {
    test('an employee without grants sees only the open entries', () {
      signIn();
      expect(MenuEntry.values.where(canSeeMenuEntry).toSet(), {
        MenuEntry.exchangeRates,
        MenuEntry.valuationRates,
        MenuEntry.vaultCashboxes,
        MenuEntry.currencyPredictions,
        MenuEntry.cashboxClosing,
        MenuEntry.transfersMenu,
        MenuEntry.ownCashbox,
        MenuEntry.myAttendance,
        MenuEntry.customers,
        MenuEntry.finance,
        MenuEntry.exchangeOperations,
        MenuEntry.settings,
      });
    });

    test('a manager sees every entry but the employee attendance', () {
      signIn(manager: true);
      expect(
        MenuEntry.values.where((entry) => !canSeeMenuEntry(entry)),
        [MenuEntry.myAttendance],
      );
    });

    test('manager-only entries stay hidden whatever the grants', () {
      signIn(grants: {for (final p in _allPermissions) p: true});
      for (final entry in [
        MenuEntry.passwordResetRequests,
        MenuEntry.auditLog,
        MenuEntry.attendanceManagement,
        MenuEntry.employeeTransfers,
      ]) {
        expect(canSeeMenuEntry(entry), isFalse, reason: '$entry');
      }
    });

    test('a signed-out session sees no guarded entry', () {
      FinExSession.clear();
      for (final entry in MenuEntry.values) {
        if (canSeeMenuEntry(entry)) {
          expect({
            MenuEntry.exchangeRates,
            MenuEntry.valuationRates,
            MenuEntry.vaultCashboxes,
            MenuEntry.currencyPredictions,
            MenuEntry.cashboxClosing,
            MenuEntry.transfersMenu,
            MenuEntry.ownCashbox,
          }, contains(entry));
        }
      }
    });
  });
}

const _allPermissions = [
  'manage_branches',
  'manage_users',
  'manage_system_settings',
  'manage_exchange_rates',
  'trade_currency',
  'issue_transfers',
  'payout_transfers',
  'view_financial_reports',
  'manage_cashboxes',
  'view_customer_documents',
  'view_customers',
  'manage_customers',
];

Future<void> _pumpDashboard(WidgetTester tester) async {
  // Tall enough for every drawer entry to be built without scrolling.
  tester.view.physicalSize = const Size(1080, 4200);
  tester.view.devicePixelRatio = 1.5;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(const SizedBox());
  await tester.pumpWidget(const MaterialApp(home: EmployeeDashboard()));
  await _settle(tester);
}

Future<void> _settle(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1080, 4200);
  tester.view.devicePixelRatio = 1.5;
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

List<String> _tabs(WidgetTester tester) => [
  for (final item
      in tester
          .widget<BottomNavigationBar>(find.byType(BottomNavigationBar))
          .items)
    item.label!,
];

/// Titles of the quick-action cards, in order.
List<String> _quickActions(WidgetTester tester) {
  final heading = find.text('إجراءات سريعة');
  expect(heading, findsOneWidget);
  final cards = find.descendant(
    of: find.byType(SingleChildScrollView),
    matching: find.byWidgetPredicate(
      (widget) => widget is InkWell && widget.borderRadius != null,
    ),
  );
  return [
    for (final card in cards.evaluate())
      tester
          .widgetList<Text>(
            find.descendant(
              of: find.byWidget(card.widget),
              matching: find.byType(Text),
            ),
          )
          .single
          .data!,
  ];
}

/// Titles of the drawer entries, in order.
Future<List<String>> _drawerEntries(WidgetTester tester) async {
  await tester.tap(find.byTooltip('فتح القائمة'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
  final drawer = find.byType(Drawer);
  final titles = [
    for (final tile in tester.widgetList<ListTile>(
      find.descendant(of: drawer, matching: find.byType(ListTile)),
    ))
      (tile.title! as Text).data!,
  ];
  Navigator.of(tester.element(drawer)).pop();
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
  return titles;
}

Future<void> _openTransfersTab(WidgetTester tester) async {
  await tester.tap(
    find.descendant(
      of: find.byType(BottomNavigationBar),
      matching: find.text('الحوالات'),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}
