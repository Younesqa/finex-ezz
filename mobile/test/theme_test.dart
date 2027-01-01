import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/ai_anomalies_screen.dart';
import 'package:mobile/app_theme.dart';
import 'package:mobile/approvals_screen.dart';
import 'package:mobile/attendance_display_devices_screen.dart';
import 'package:mobile/attendance_qr_display_screen.dart';
import 'package:mobile/attendance_qr_scanner_screen.dart';
import 'package:mobile/attendance_screen.dart';
import 'package:mobile/audit_logs_screen.dart';
import 'package:mobile/branches_screen.dart';
import 'package:mobile/cashbox_balances_screen.dart';
import 'package:mobile/cashbox_closing_screen.dart';
import 'package:mobile/cashbox_closings_screen.dart';
import 'package:mobile/cashbox_statement_screen.dart';
import 'package:mobile/cashboxes_screen.dart';
import 'package:mobile/change_password_screen.dart';
import 'package:mobile/currency_predictions_screen.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/dashboards/employee_dashboard.dart';
import 'package:mobile/dashboards/manager_dashboard.dart';
import 'package:mobile/database_modules_screen.dart';
import 'package:mobile/directory_report_screen.dart';
import 'package:mobile/employee_transfers_screen.dart';
import 'package:mobile/exchange_menu.dart';
import 'package:mobile/exchange_rates_screen.dart';
import 'package:mobile/exchange_records_screen.dart';
import 'package:mobile/exchange_screen.dart';
import 'package:mobile/customer_account_screen.dart';
import 'package:mobile/customer_voucher_screen.dart';
import 'package:mobile/expense_screen.dart';
import 'package:mobile/finance_screen.dart';
import 'package:mobile/financial_statement_screen.dart';
import 'package:mobile/incoming_transfer_screen.dart';
import 'package:mobile/login.dart';
import 'package:mobile/main.dart';
import 'package:mobile/my_attendance_screen.dart';
import 'package:mobile/notifications_panel.dart';
import 'package:mobile/opening_balances_screen.dart';
import 'package:mobile/outgoing_transfer_screen.dart';
import 'package:mobile/password_reset_requests_screen.dart';
import 'package:mobile/reports_screen.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/vault_service.dart' show VaultService;
import 'package:mobile/session_context.dart';
import 'package:mobile/settings_screen.dart';
import 'package:mobile/system_settings_screen.dart';
import 'package:mobile/transfer_details_screen.dart';
import 'package:mobile/transfer_qr_scanner_screen.dart';
import 'package:mobile/transfer_fees_screen.dart';
import 'package:mobile/transfer_requests_screen.dart';
import 'package:mobile/transfers_archive_screen.dart';
import 'package:mobile/transfers_menu.dart';
import 'package:mobile/users_screen.dart';
import 'package:mobile/vouchers_screen.dart';
import 'package:mobile/valuation_rates_screen.dart';
import 'package:mobile/vault_cashboxes_screen.dart';
import 'package:mobile/vault_movement_screen.dart';
import 'package:mobile/vault_requests_screen.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'theme_audit.dart';
import 'transfer_test_support.dart';

const _customer = CustomerModel(
  customerId: 1,
  fullNameAr: 'أحمد',
  phone: '+970591234567',
);

const _grants = [
  'issue_transfers',
  'manage_branches',
  'manage_cashboxes',
  'manage_customers',
  'manage_exchange_rates',
  'manage_system_settings',
  'manage_users',
  'payout_transfers',
  'view_customer_documents',
  'view_customers',
  'view_financial_reports',
];

/// Every screen, as it stands without a server: forms, menus and errors.
final _screens = <String, Widget Function()>{
  'login': () => const LoginScreen(),
  'change password': () => const ChangePasswordScreen(),
  'manager dashboard': () => const ManagerDashboard(),
  'employee dashboard': () => const EmployeeDashboard(),
  'settings': () => const SettingsScreen(),
  'system settings': () => const SystemSettingsScreen(),
  'users': () => const UsersScreen(),
  'user form': () => const UsersScreen(),
  'branches': () => const BranchesScreen(),
  'employee directory': () => const DirectoryReportScreen.employees(),
  'branch directory': () => const DirectoryReportScreen.branches(),
  'password requests': () => const PasswordResetRequestsScreen(),
  'approvals': () => const ApprovalsScreen(),
  'audit log': () => const AuditLogsScreen(),
  'AI anomalies': () => const AiAnomaliesScreen(),
  'predictions': () => const CurrencyPredictionsScreen(),
  'database modules': () => const DatabaseModulesScreen(),
  'notifications': () => const Scaffold(body: NotificationsPanel()),
  'attendance': () => const AttendanceScreen(),
  'my attendance': () => const MyAttendanceScreen(),
  'display devices': () => const AttendanceDisplayDevicesScreen(),
  'attendance code': () => const AttendanceQrDisplayScreen(),
  'attendance scanner': () => AttendanceQrScannerScreen(
    attendanceService: AttendanceService(),
    cameraBuilder: (_) => const SizedBox(),
  ),
  'customers menu': () => const CustomersMenuScreen(),
  'customers': () => const CustomersListScreen(),
  'customer form': () => const AddCustomerScreen(),
  'customer details': () =>
      CustomerDetailScreen(customer: _customer, service: CustomerService()),
  'customer statement': () => const CustomerStatementScreen(),
  'issue transfer': () => const OutgoingTransferScreen(),
  'pay transfer': () => const IncomingTransferScreen(),
  'transfer details': () =>
      TransferDetailsScreen(transfer: transferView(status: 'pending')),
  'paid transfer': () =>
      TransferDetailsScreen(transfer: transferView(status: 'completed')),
  'transfer scanner': () => const TransferQrScannerScreen(),
  'transfers archive': () => const TransfersArchiveScreen(),
  'transfer fees': () => const TransferFeesScreen(),
  'transfer requests': () => const TransferRequestsScreen(),
  'employee transfers': () => const EmployeeTransfersScreen(),
  'exchange menu': () => const ExchangeMenu(),
  'quick exchange': () => const ExchangeScreen(),
  'cash exchange': () => const ExchangeScreen(isQuick: false),
  'exchange records': () => const ExchangeRecordsScreen(),
  'exchange rates': () => const ExchangeRatesScreen(),
  'valuation rates': () => const ValuationRatesScreen(),
  'cashboxes': () => const CashboxesScreen(),
  'cashbox balances': () => const CashboxBalancesScreen(),
  'cashbox statement': () => const CashboxStatementScreen(),
  'cashbox closing': () => const CashboxClosingScreen(),
  'cashbox closings': () => const CashboxClosingsScreen(),
  'vault': () => const VaultCashboxesScreen(),
  'vault balances': () => const VaultBalancesScreen(),
  'vault movement': () =>
      const VaultMovementScreen(operation: VaultOperation.issue),
  'vault requests': () => const VaultRequestsScreen(),
  'vault statement': () => CashboxStatementScreen(vault: VaultService()),
  'finance': () => const FinanceScreen(),
  'expense': () => const ExpenseScreen(),
  'vouchers': () => const VouchersScreen(),
  'customer receipt': () => const CustomerVoucherScreen(isReceipt: true),
  'customer payment': () => const CustomerVoucherScreen(isReceipt: false),
  'customer account': () => const CustomerAccountScreen(),
  'opening balances': () => const OpeningBalancesScreen(),
  'reports': () => const ReportsScreen(),
  'exchange report': () => const ExchangeReportScreen(title: 'تقرير'),
  'balance sheet': () => const FinancialStatementScreen.balanceSheet(),
  'income statement': () => const FinancialStatementScreen.income(),
  'transfers menu': () => Builder(
    builder: (context) => Scaffold(
      body: TextButton(
        onPressed: () => showTransfersMenu(context),
        child: const Text('open'),
      ),
    ),
  ),
};

/// Dark in both themes, as the brand is.
const _brandScreens = {'login', 'change password'};

Future<void> _settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  await tester.pump(const Duration(seconds: 1));
}

/// The settings cannot be reached while a sheet is open, which takes its colour
/// when it opens.
Future<void> _open(WidgetTester tester, {bool again = false}) async {
  if (again) {
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await _settle(tester);
  }
  await tester.tap(find.text('open'));
  await _settle(tester);
}

void main() {
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    ThemeChoice.mode.value = ThemeMode.light;
    FinExSession.setVerifiedSession(
      user: 'sami',
      branch: '1',
      branchLabel: 'الخليل',
      manager: true,
      grants: {for (final grant in _grants) grant: true},
    );
  });
  tearDown(() {
    FinExSession.clear();
    ThemeChoice.mode.value = ThemeMode.light;
  });

  /// Called inside the test, where its futures belong to the fake clock.
  void prepare(WidgetTester tester) {
    AuthService.resetForTesting();
    tester.view
      ..physicalSize = const Size(900, 5000)
      ..devicePixelRatio = 1;
    addTearDown(tester.view.reset);
  }

  group('changes while it is open, and stays readable:', () {
    for (final MapEntry(key: name, value: screen) in _screens.entries) {
      testWidgets(name, (tester) async {
        prepare(tester);
        await tester.pumpWidget(themedApp(screen()));
        await _settle(tester);
        if (name == 'user form') {
          await tester.tap(find.text('إضافة موظف'));
          await _settle(tester);
        }
        final opens = find.text('open').evaluate().isNotEmpty;
        if (opens) await _open(tester);
        final before = tester.state(find.byType(Navigator).first);
        final light = auditTheme();
        ThemeChoice.mode.value = ThemeMode.dark;
        await _settle(tester);
        if (opens) await _open(tester, again: true);
        final dark = auditTheme();

        expect(tester.state(find.byType(Navigator).first), same(before));
        expect(light.texts, greaterThan(0));
        expectReadable(light, 'light');
        expectReadable(dark, 'dark');
        expect(dark.lightSurfaces, isEmpty);
        // The dark ones are not the light ones.
        expect(dark.backgrounds, isNot(light.backgrounds));
        if (!_brandScreens.contains(name)) {
          expect(light.lightSurfaces, isNotEmpty);
          expect(dark.foregrounds, isNot(light.foregrounds));
        }

        ThemeChoice.mode.value = ThemeMode.light;
        await _settle(tester);
        if (opens) await _open(tester, again: true);
        expect(auditTheme().backgrounds, light.backgrounds);
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(minutes: 1));
      });
    }
  });

  testWidgets('codes stay black on white in the dark theme', (tester) async {
    prepare(tester);
    ThemeChoice.mode.value = ThemeMode.dark;
    await tester.pumpWidget(
      themedApp(
        TransferDetailsScreen(
          transfer: transferView(status: 'pending'),
          qrToken: 'token',
        ),
      ),
    );
    await _settle(tester);
    final code = tester.widget<QrImageView>(find.byType(QrImageView));
    expect(code.backgroundColor, Colors.white);
    expect(code.eyeStyle.color, Colors.black);
    expect(code.dataModuleStyle.color, Colors.black);
    // The space around the code that scanners need.
    expect(code.padding.resolve(TextDirection.ltr).left, greaterThanOrEqualTo(8));
  });

  testWidgets('the settings change the running app, and the next start keeps it', (
    tester,
  ) async {
    await ThemeChoice.load();
    await tester.pumpWidget(themedApp(const SettingsScreen()));
    Brightness shown() =>
        Theme.of(tester.element(find.byType(SettingsScreen))).brightness;
    expect(shown(), Brightness.light);

    await tester.tap(find.text('داكن'));
    await tester.pumpAndSettle();
    expect(shown(), Brightness.dark);

    // A new start knows only what the device kept.
    ThemeChoice.mode.value = ThemeMode.light;
    await ThemeChoice.load();
    await tester.pumpAndSettle();
    expect(shown(), Brightness.dark);

    await tester.tap(find.text('فاتح'));
    await tester.pumpAndSettle();
    expect(shown(), Brightness.light);
    ThemeChoice.mode.value = ThemeMode.dark;
    await ThemeChoice.load();
    expect(ThemeChoice.mode.value, ThemeMode.light);
  });

  test('an unknown kept value starts the light theme', () async {
    SharedPreferences.setMockInitialValues({'app_theme': 'blue'});
    ThemeChoice.mode.value = ThemeMode.dark;
    await ThemeChoice.load();
    expect(ThemeChoice.mode.value, ThemeMode.light);
  });

  testWidgets('the app itself follows the choice', (tester) async {
    prepare(tester);
    await tester.pumpWidget(const FinExApp());
    await _settle(tester);
    Brightness shown() =>
        Theme.of(tester.element(find.byType(Scaffold).first)).brightness;
    expect(shown(), Brightness.light);
    ThemeChoice.mode.value = ThemeMode.dark;
    await _settle(tester);
    expect(shown(), Brightness.dark);
    await tester.pumpWidget(const SizedBox());
  });

  test('screens take their colours from the central file', () {
    final own = RegExp(
      r'Color\(0x|Color\.from|(?<!App)Colors\.(?!white|black|amberAccent)\w+',
    );
    final found = [
      for (final file in Directory('lib').listSync(recursive: true))
        if (file is File &&
            file.path.endsWith('.dart') &&
            !file.path.endsWith('app_theme.dart') &&
            // Not used by the app.
            !file.path.endsWith('${Platform.pathSeparator}dashboard_screen.dart'))
          for (final (i, line) in file.readAsLinesSync().indexed)
            if (own.hasMatch(line)) '${file.path}:${i + 1}: ${line.trim()}',
    ];
    expect(found, isEmpty);
  });
}
