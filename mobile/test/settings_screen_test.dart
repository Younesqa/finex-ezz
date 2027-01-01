import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/attendance_display_devices_screen.dart';
import 'package:mobile/branches_screen.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/settings_screen.dart';
import 'package:mobile/transfer_fees_screen.dart';
import 'package:mobile/users_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'form_test_support.dart';

const _employees = 'إدارة الموظفين والمستخدمين';
const _branches = 'إدارة الفروع';
const _fees = 'عمولة الحوالات';
const _devices = 'أجهزة عرض رمز الحضور';

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  tearDown(FinExSession.clear);

  void signIn({bool manager = true, Map<String, bool> grants = const {}}) =>
      FinExSession.setVerifiedSession(
        user: 'sami',
        branch: '1',
        branchLabel: 'الخليل',
        manager: manager,
        grants: grants,
      );

  Future<void> settle(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
  }

  testWidgets('the drawer opens the settings, not the form of an employee', (
    tester,
  ) async {
    signIn();
    tester.view
      ..physicalSize = const Size(1080, 4200)
      ..devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: ManagerDashboard()));
    await settle(tester);
    await tester.tap(find.byTooltip('فتح القائمة'));
    await settle(tester);
    await tester.tap(find.text('الإعدادات'));
    await settle(tester);
    expect(find.byType(SettingsScreen), findsOneWidget);
    expect(find.byType(UsersScreen), findsNothing);
    expect(find.byType(TextFormField), findsNothing);
  });

  for (final (entry, screen) in [
    (_employees, UsersScreen),
    (_branches, BranchesScreen),
    (_fees, TransferFeesScreen),
    (_devices, AttendanceDisplayDevicesScreen),
  ]) {
    testWidgets('a manager opens $entry', (tester) async {
      signIn();
      await showScreen(tester, const SettingsScreen());
      expect(find.text('sami'), findsOneWidget);
      expect(find.textContaining('مدير — الفرع: الخليل'), findsOneWidget);
      await tester.tap(find.text(entry));
      await settle(tester);
      expect(find.byType(screen), findsOneWidget);
    });
  }

  testWidgets('an employee without grants opens the account and theme only', (
    tester,
  ) async {
    signIn(manager: false);
    tester.view
      ..physicalSize = const Size(1080, 4200)
      ..devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: EmployeeDashboard()));
    await settle(tester);
    await tester.tap(find.byTooltip('فتح القائمة'));
    await settle(tester);
    await tester.tap(find.text('الإعدادات'));
    await settle(tester);
    expect(find.byType(SettingsScreen), findsOneWidget);
    expect(find.textContaining('موظف — الفرع: الخليل'), findsOneWidget);
    expect(find.text('السمة'), findsOneWidget);
    for (final entry in [_employees, _branches, _fees, _devices]) {
      expect(find.text(entry), findsNothing, reason: entry);
    }
  });

  testWidgets('an employee sees only what the server allows', (tester) async {
    signIn(manager: false, grants: {'manage_users': true});
    await showScreen(tester, const SettingsScreen());
    expect(find.text(_employees), findsOneWidget);
    expect(find.text(_branches), findsNothing);
    expect(find.text(_devices), findsNothing);

    signIn(manager: false, grants: {'manage_branches': true});
    await tester.pumpWidget(const SizedBox());
    await showScreen(tester, const SettingsScreen());
    expect(find.text(_employees), findsNothing);
    expect(find.text(_branches), findsOneWidget);
  });
}
