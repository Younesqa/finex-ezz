import 'package:flutter/material.dart';

import '../app_theme.dart';
import '../services/api_errors.dart';
import '../services/auth_service.dart';
import '../approvals_screen.dart';
import '../attendance_screen.dart';
import '../audit_logs_screen.dart';
import '../password_reset_requests_screen.dart';
import '../transfer_requests_screen.dart';
import '../transfers_menu.dart';
import '../outgoing_transfer_screen.dart';
import '../incoming_transfer_screen.dart';
import '../employee_transfers_screen.dart';
import '../services/employee_transfer_service.dart';
import '../exchange_screen.dart';
import '../customers_screen.dart';
import '../exchange_records_screen.dart';
import '../exchange_rates_screen.dart';
import '../exchange_rates_store.dart';
import '../login.dart';
import '../navigation_access.dart';
import '../cashbox_closing_screen.dart';
import '../vault_cashboxes_screen.dart';
import '../vault_requests_screen.dart';
import '../cashbox_closings_screen.dart';
import '../cashbox_balances_screen.dart';
import '../my_attendance_screen.dart';
import '../finance_screen.dart';
import '../session_context.dart';
import '../notifications_controller.dart';
import '../notifications_panel.dart';
import '../database_modules_screen.dart';
import '../settings_screen.dart';
import '../reports_screen.dart';
import '../services/transfer_service.dart' show TransferService, TransferView;
import '../services/vault_service.dart' show VaultService;
import '../services/cashbox_closing_service.dart' show CashboxClosingService;
import '../transfer_store.dart';
import '../currency_predictions_screen.dart';
import '../services/cashbox_service.dart';
import '../services/notification_service.dart';
import '../services/payout_authorization_service.dart';
import '../valuation_rates_screen.dart';

@visibleForTesting
String? formatCashboxBalance(Object? balance) {
  if (balance is! num && balance is! String) return null;
  final parsed = double.tryParse(balance.toString());
  if (parsed == null || !parsed.isFinite) return null;
  return parsed.toStringAsFixed(2);
}

class ManagerDashboard extends StatefulWidget {
  const ManagerDashboard({
    super.key,
    this.payoutAuthorizationService,
    this.notificationService,
    this.employeeTransferService,
    this.transferService,
    this.vaultService,
    this.closingService,
  });

  final PayoutAuthorizationService? payoutAuthorizationService;
  final NotificationService? notificationService;
  final TransferService? transferService;
  final VaultService? vaultService;
  final CashboxClosingService? closingService;
  final EmployeeTransferService? employeeTransferService;

  @override
  State<ManagerDashboard> createState() => _ManagerDashboardState();
}

class _ManagerDashboardState extends State<ManagerDashboard> {
  int selectedIndex = 0;
  bool _isLoggingOut = false;
  Map<String, ExchangeRateEntry> currentRates = {};

  final CashboxService _cashboxService = CashboxService();

  List<Map<String, dynamic>> cashboxBalances = [];
  bool isLoadingBalances = true;
  String? balancesError;

  late final PayoutAuthorizationService _payoutAuthorizations =
      widget.payoutAuthorizationService ?? PayoutAuthorizationService();

  /// What the manager has to decide; null until the backend answered.
  List<PayoutAuthorization>? _payoutRequests;
  int _payoutRequestsLoad = 0;

  late final EmployeeTransferService _employeeTransfers =
      widget.employeeTransferService ?? EmployeeTransferService();

  /// Employees that other branches want to move here; null as above.
  int? _transferRequests;
  int _transferRequestsLoad = 0;

  late final TransferService _transfers =
      widget.transferService ?? TransferService();
  int? _vaultRequests;
  int _vaultRequestsLoad = 0;
  late final VaultService _vault = widget.vaultService ?? VaultService();

  /// Closings with differences that wait for a decision; null as above.
  int? _closings;
  int _closingsLoad = 0;
  late final CashboxClosingService _closing =
      widget.closingService ?? CashboxClosingService();

  /// Large transfers of employees that wait for a decision; null as above.
  int? _largeTransfers;
  int _largeTransfersLoad = 0;

  late final NotificationsController _notifications = NotificationsController(
    service: widget.notificationService,
    canPoll: () => mounted && _visible,
  );
  late final AppLifecycleListener _lifecycle;

  /// Not behind another screen, and the app is in the foreground.
  bool get _visible {
    final app = WidgetsBinding.instance.lifecycleState;
    return (ModalRoute.of(context)?.isCurrent ?? true) &&
        (app == null || app == AppLifecycleState.resumed);
  }

  @override
  void initState() {
    super.initState();
    refreshRates();
    refreshBalances();
    _refreshPayoutRequests();
    _refreshTransferRequests();
    _refreshLargeTransfers();
    _notifications.refresh();
    _lifecycle = AppLifecycleListener(onResume: _notifications.refresh);
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    _notifications.dispose();
    super.dispose();
  }

  /// Marks it as read and opens the screen where its record is handled.
  Future<void> _openNotification(AppNotification item) async {
    final manager = FinExSession.isManager;
    final screen = switch (item.actionType) {
      'payout_authorization' => ApprovalsScreen(
        service: _payoutAuthorizations,
        ownRequests: item.type == 'payout_decision',
      ),
      'attendance' =>
        manager ? const AttendanceScreen() : const MyAttendanceScreen(),
      'password_reset_request' when manager =>
        const PasswordResetRequestsScreen(),
      'transfer' => TransferRequestsScreen(
        service: _transfers,
        allStates: item.type == 'transfer_decision',
      ),
      'vault_request' => VaultRequestsScreen(
        service: _vault,
        allStates: item.type == 'vault_decision',
      ),
      'cashbox_closing' when item.type == 'closing_request' =>
        CashboxClosingsScreen(service: _closing),
      // The own cashbox, to open it or to count again.
      'cashbox_closing' => CashboxClosingScreen(service: _closing),
      // The employee has no screen for it.
      'employee_transfer' when manager => EmployeeTransfersScreen(
        service: _employeeTransfers,
        incoming: item.type == 'employee_transfer_request',
      ),
      _ => null,
    };
    final read = item.isRead
        ? Future<void>.value()
        : _notifications.setRead(item, true);
    if (screen == null) return read;
    Navigator.pop(context);
    await Navigator.push(
      context,
      MaterialPageRoute<void>(builder: (_) => screen),
    );
    if (!mounted) return;
    await Future.wait([
      _notifications.refresh(),
      _refreshPayoutRequests(),
      _refreshTransferRequests(),
      _refreshLargeTransfers(),
    ]);
  }

  Future<void> _refreshPayoutRequests() async {
    if (!FinExSession.isManager) return;
    final load = ++_payoutRequestsLoad;
    List<PayoutAuthorization>? requests;
    try {
      requests = await _payoutAuthorizations.awaitingDecision();
    } catch (_) {
      // After a failure no count is shown rather than an old one.
    }
    if (!mounted || load != _payoutRequestsLoad) return;
    setState(() => _payoutRequests = requests);
  }

  Future<void> _refreshTransferRequests() async {
    if (!FinExSession.isManager) return;
    final load = ++_transferRequestsLoad;
    int? count;
    try {
      count = (await _employeeTransfers.awaitingDecision()).length;
    } catch (_) {
      // As above.
    }
    if (!mounted || load != _transferRequestsLoad) return;
    setState(() => _transferRequests = count);
  }

  Future<void> _refreshLargeTransfers() async {
    if (!FinExSession.isManager) return;
    final load = ++_largeTransfersLoad;
    int? count;
    try {
      count = (await _transfers.approvals(status: 'pending')).length;
    } catch (_) {
      // As above.
    }
    if (!mounted || load != _largeTransfersLoad) return;
    setState(() => _largeTransfers = count);
  }

  Future<void> _refreshVaultRequests() async {
    if (!FinExSession.isManager) return;
    final load = ++_vaultRequestsLoad;
    int? count;
    try {
      count = (await _vault.requests(status: 'pending')).length;
    } catch (_) {
      // As above.
    }
    if (!mounted || load != _vaultRequestsLoad) return;
    setState(() => _vaultRequests = count);
  }

  Future<void> _refreshClosings() async {
    if (!FinExSession.isManager) return;
    final load = ++_closingsLoad;
    int? count;
    try {
      count = (await _closing.closings(status: 'pending')).length;
    } catch (_) {
      // As above.
    }
    if (!mounted || load != _closingsLoad) return;
    setState(() => _closings = count);
  }

  Future<void> _openTransferRequests() async {
    Navigator.pop(context);
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => TransferRequestsScreen(service: _transfers),
      ),
    );
    if (mounted) await _refreshLargeTransfers();
  }

  Future<void> _openEmployeeTransfers() async {
    Navigator.pop(context);
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => EmployeeTransfersScreen(service: _employeeTransfers),
      ),
    );
    if (mounted) await _refreshTransferRequests();
  }

  /// Closes the open drawer, and counts again after the decisions.
  Future<void> _openPayoutApprovals() async {
    Navigator.pop(context);
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => ApprovalsScreen(service: _payoutAuthorizations),
      ),
    );
    if (mounted) await _refreshPayoutRequests();
  }

  Future<void> refreshRates() async {
    final loaded = await ExchangeRatesStore.load();
    if (mounted) setState(() => currentRates = loaded);
  }

  Future<void> refreshBalances() async {
    if (mounted) {
      setState(() {
        isLoadingBalances = true;
        balancesError = null;
      });
    }

    try {
      final balances = await _cashboxService.getBalances();

      if (!mounted) return;

      setState(() {
        cashboxBalances = balances;
        isLoadingBalances = false;
      });
    } catch (e) {
      if (!mounted) return;

      setState(() {
        balancesError = errorMessage(e);
        isLoadingBalances = false;
      });
    }
  }

  Future<void> openRates() async {
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const ExchangeRatesScreen()),
    );
    if (mounted) await refreshRates();
  }

  void openOutgoingTransfer() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const OutgoingTransferScreen()),
    );
  }

  void openIncomingTransfer() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const IncomingTransferScreen()),
    );
  }

  Future<void> openExchangeMenu() async {
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const ExchangeScreen(isQuick: true)),
    );
    if (mounted) await Future.wait([refreshBalances(), refreshRates()]);
  }

  void openCustomersMenu() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const CustomersMenuScreen()),
    );
  }

  void openMyAttendance() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const MyAttendanceScreen()),
    );
  }

  void openAttendanceManagement() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const AttendanceScreen()),
    );
  }

  void _drawerOpen(Widget screen) {
    Navigator.pop(context);
    Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
  }

  Future<void> _logout() async {
    if (_isLoggingOut) return;
    setState(() => _isLoggingOut = true);
    final messenger = ScaffoldMessenger.of(context);
    Navigator.pop(context);

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد تسجيل الخروج'),
        content: const Text(
          'هل تريد تسجيل الخروج والعودة إلى شاشة اسم المستخدم وكلمة المرور؟',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تسجيل الخروج'),
          ),
        ],
      ),
    );

    if (!mounted) return;
    if (confirmed != true) {
      setState(() => _isLoggingOut = false);
      return;
    }

    var result = const LogoutResult(
      serverAcknowledged: false,
      localCredentialsCleared: false,
    );
    try {
      result = await AuthService().logout();
    } catch (_) {
      // مسح الجلسة المحلية حتى لو تعذر الاتصال بالخادم.
    }

    FinExSession.clear();

    if (!mounted) return;

    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(
        settings: const RouteSettings(name: LoginScreen.routeName),
        builder: (_) => const LoginScreen(),
      ),
      (_) => false,
    );

    final message = result.serverAcknowledged
        ? 'Signed out locally; the server acknowledged the logout request.'
        : 'Signed out locally; server logout could not be confirmed.';
    messenger.showSnackBar(
      SnackBar(
        content: Text(
          result.localCredentialsCleared
              ? message
              : '$message Local credentials could not all be cleared.',
        ),
      ),
    );
  }

  void _openCashboxClosing() {
    _drawerOpen(CashboxClosingScreen(service: _closing));
  }

  Widget _drawerTile(
    String title,
    IconData icon,
    VoidCallback onTap, {
    bool danger = false,
    int count = 0,
  }) => ListTile(
    leading: Icon(icon, color: danger ? context.colors.danger : context.colors.ink),
    title: Text(
      title,
      style: TextStyle(
        fontWeight: FontWeight.w600,
        color: danger ? context.colors.danger : context.colors.ink,
      ),
    ),
    trailing: count > 0
        ? Badge(label: Text('$count'))
        : Icon(Icons.chevron_right, size: 18, color: context.colors.faint),
    onTap: onTap,
  );

  Widget _buildDrawer() => Drawer(
    backgroundColor: context.colors.background,
    child: SafeArea(
      child: Column(
        children: [
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 27),
            color: context.colors.bar,
            child: const Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.currency_exchange, color: AppColors.gold, size: 43),
                SizedBox(height: 10),
                Text(
                  'FinEx',
                  style: TextStyle(
                    color: Colors.white,
                    fontWeight: FontWeight.bold,
                    fontSize: 25,
                  ),
                ),
                Text(
                  'القائمة الرئيسية',
                  style: TextStyle(color: Colors.white70),
                ),
              ],
            ),
          ),
          Expanded(
            child: ListView(
              // Reports, employee attendance and currency exchange are on the
              // dashboard itself.
              children: [
                if (canSeeMenuEntry(MenuEntry.myAttendance))
                  _drawerTile(
                    'دوامي',
                    Icons.access_time,
                    () => _drawerOpen(const MyAttendanceScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.settings))
                  _drawerTile(
                    'الإعدادات',
                    Icons.settings_outlined,
                    () => _drawerOpen(const SettingsScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.passwordResetRequests))
                  _drawerTile(
                    'طلبات إعادة تعيين كلمات المرور',
                    Icons.lock_reset,
                    () => _drawerOpen(const PasswordResetRequestsScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.auditLog))
                  _drawerTile(
                    'سجل التدقيق',
                    Icons.history,
                    () => _drawerOpen(const AuditLogsScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.exchangeApprovals))
                  _drawerTile(
                    'موافقات بيع وشراء العملات',
                    Icons.rule,
                    () => _drawerOpen(
                      const ExchangeRecordsScreen(pendingOnly: true),
                    ),
                  ),
                if (canSeeMenuEntry(MenuEntry.transferRequests))
                  _drawerTile(
                    'موافقات إصدار الحوالات',
                    Icons.send_outlined,
                    _openTransferRequests,
                    count: _largeTransfers ?? 0,
                  ),
                if (canSeeMenuEntry(MenuEntry.payoutAuthorizations))
                  _drawerTile(
                    'موافقات الصرف في فرع آخر',
                    Icons.verified_user_outlined,
                    _openPayoutApprovals,
                    count: _payoutRequests?.length ?? 0,
                  ),
                if (canSeeMenuEntry(MenuEntry.employeeTransfers))
                  _drawerTile(
                    'طلبات نقل الموظفين',
                    Icons.transfer_within_a_station,
                    _openEmployeeTransfers,
                    count: _transferRequests ?? 0,
                  ),
                if (canSeeMenuEntry(MenuEntry.exchangeRates))
                  _drawerTile('العملات', Icons.monetization_on_outlined, () {
                    Navigator.pop(context);
                    openRates();
                  }),
                if (canSeeMenuEntry(MenuEntry.valuationRates))
                  _drawerTile(
                    'أسعار التقييم المحاسبي',
                    Icons.fact_check_outlined,
                    () => _drawerOpen(const ValuationRatesScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.vaultCashboxes))
                  _drawerTile(
                    'الخزنة والصناديق',
                    Icons.account_balance_wallet_outlined,
                    () => _drawerOpen(VaultCashboxesScreen(service: _vault)),
                    count: _vaultRequests ?? 0,
                  ),
                if (canSeeMenuEntry(MenuEntry.customers))
                  _drawerTile(
                    'الزبائن',
                    Icons.people_outline,
                    () => _drawerOpen(const CustomersMenuScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.finance))
                  _drawerTile(
                    'المالية',
                    Icons.account_balance_outlined,
                    () => _drawerOpen(const FinanceScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.databaseModules))
                  _drawerTile(
                    'وحدات قاعدة البيانات',
                    Icons.account_tree_outlined,
                    () => _drawerOpen(const DatabaseModulesScreen()),
                  ),
                if (canSeeMenuEntry(MenuEntry.currencyPredictions))
                  _drawerTile(
                    'توقع أسعار العملات',
                    Icons.trending_up,
                    () => _drawerOpen(const CurrencyPredictionsScreen()),
                  ),
                const Divider(height: 24),
                if (canSeeMenuEntry(MenuEntry.cashboxClosing))
                  _drawerTile(
                    'إغلاق النظام / إغلاق الصندوق',
                    Icons.lock_outline,
                    _openCashboxClosing,
                    count: _closings ?? 0,
                    danger: true,
                  ),
                _drawerTile(
                  'تسجيل الخروج',
                  Icons.logout,
                  _logout,
                  danger: true,
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );

  void openOwnCashbox() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const CashboxBalancesScreen()),
    );
  }

  /// Bottom bar tabs: an action opens a screen, a null action selects the tab.
  List<(String, IconData, VoidCallback?)> get _tabs => [
    ('الرئيسية', Icons.home, null),
    if (canSeeMenuEntry(MenuEntry.transfersMenu))
      ('الحوالات', Icons.swap_horiz, () => showTransfersMenu(context)),
    // Employees reach their cashbox from the quick actions.
    if (!FinExSession.isManager)
      ('شراء / بيع', Icons.currency_exchange, openExchangeMenu)
    else if (canSeeMenuEntry(MenuEntry.ownCashbox))
      ('العملات', Icons.monetization_on_outlined, openOwnCashbox),
    if (canSeeMenuEntry(MenuEntry.reports))
      (
        'التقارير',
        Icons.bar_chart,
        () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const ReportsScreen()),
        ),
      ),
    if (canSeeMenuEntry(MenuEntry.myAttendance))
      ('دوامي', Icons.access_time, openMyAttendance)
    else if (FinExSession.isManager)
      ('شراء / بيع', Icons.currency_exchange, openExchangeMenu),
  ];

  void handleNavigation(int index) {
    final action = _tabs[index].$3;
    if (action != null) {
      action();
      return;
    }

    setState(() {
      selectedIndex = index;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: context.colors.background,
      drawer: _buildDrawer(),
      endDrawer: NotificationsPanel(
        controller: _notifications,
        onOpen: _openNotification,
      ),
      onDrawerChanged: (open) {
        if (!open) return;
        _refreshPayoutRequests();
        _refreshTransferRequests();
        _refreshLargeTransfers();
        _refreshVaultRequests();
        _refreshClosings();
      },
      onEndDrawerChanged: (open) => _notifications.panelOpen = open,

      appBar: AppBar(
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        centerTitle: true,
        title: const Text(
          'الرئيسية',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        leading: Builder(
          builder: (drawerContext) => IconButton(
            tooltip: 'فتح القائمة',
            icon: const Icon(Icons.menu),
            onPressed: () => Scaffold.of(drawerContext).openDrawer(),
          ),
        ),
        actions: [
          Builder(
            builder: (notificationContext) => IconButton(
              tooltip: 'الإشعارات',
              icon: ListenableBuilder(
                listenable: _notifications,
                builder: (_, child) => Badge(
                  key: const ValueKey('unread-notifications'),
                  isLabelVisible: _notifications.unread > 0,
                  label: Text('${_notifications.unread}'),
                  child: child,
                ),
                child: const Icon(Icons.notifications_outlined),
              ),
              onPressed: () => Scaffold.of(notificationContext).openEndDrawer(),
            ),
          ),
        ],
      ),

      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'أرصدة الصندوق حسب العملة',
              textAlign: TextAlign.right,
              style: TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.bold,
                color: context.colors.ink,
              ),
            ),
            const SizedBox(height: 10),

            if (isLoadingBalances)
              const Center(
                child: Padding(
                  padding: EdgeInsets.all(20),
                  child: CircularProgressIndicator(),
                ),
              )
            else if (balancesError != null)
              Column(
                children: [
                  Text(
                    balancesError!,
                    textAlign: TextAlign.center,
                    style: TextStyle(color: context.colors.danger),
                  ),
                  TextButton.icon(
                    onPressed: refreshBalances,
                    icon: const Icon(Icons.refresh),
                    label: const Text('إعادة المحاولة'),
                  ),
                ],
              )
            else
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final currency in [
                    ('USD', 'دولار'),
                    ('JOD', 'دينار أردني'),
                    ('ILS', 'شيكل'),
                    ('EUR', 'يورو'),
                  ])
                    SizedBox(
                      width: (MediaQuery.of(context).size.width - 48) / 2,
                      child: _currencyBalanceCard(currency.$1, currency.$2),
                    ),
                ],
              ),

            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: refreshBalances,
                icon: const Icon(Icons.refresh, size: 18),
                label: const Text('تحديث الأرصدة'),
              ),
            ),

            const SizedBox(height: 26),

            const SizedBox(height: 26),

            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                TextButton(
                  onPressed: openRates,
                  child: Text(
                    'عرض الكل',
                    style: TextStyle(
                      color: context.colors.brandGreen,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
                const Text(
                  'أسعار العملات',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Card(
              color: context.colors.surface,
              elevation: 3,
              child: Column(
                children: [
                  Padding(
                    padding: EdgeInsets.symmetric(horizontal: 12, vertical: 14),
                    child: Row(
                      children: [
                        Expanded(
                          flex: 3,
                          child: Text(
                            'زوج العملات',
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              color: context.colors.ink,
                            ),
                          ),
                        ),
                        Expanded(
                          flex: 2,
                          child: Text(
                            'شراء',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              color: context.colors.ink,
                            ),
                          ),
                        ),
                        Expanded(
                          flex: 2,
                          child: Text(
                            'بيع',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              color: context.colors.ink,
                            ),
                          ),
                        ),
                        Expanded(
                          flex: 2,
                          child: Text(
                            'التوقع',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              color: context.colors.ink,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  for (final pair in exchangeRatePairs) ...[
                    const Divider(height: 1),
                    rateRow(pair, currentRates[pair]),
                  ],
                ],
              ),
            ),

            const SizedBox(height: 28),

            const Align(
              alignment: Alignment.centerRight,
              child: Text(
                'إجراءات سريعة',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
              ),
            ),

            const SizedBox(height: 16),

            ..._quickActionRows(),
            const SizedBox(height: 20),
            ValueListenableBuilder<List<TransferView>>(
              valueListenable: issuedTransfers,
              builder: (context, records, _) {
                final now = DateTime.now();
                final count = records
                    .where(
                      (record) =>
                          record.createdAt.year == now.year &&
                          record.createdAt.month == now.month &&
                          record.createdAt.day == now.day,
                    )
                    .length;
                return Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 18,
                    vertical: 17,
                  ),
                  decoration: BoxDecoration(
                    color: context.colors.blueFill,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        '$count',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 30,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const Expanded(
                        child: Text(
                          'إجمالي الحوالات اليوم',
                          textAlign: TextAlign.right,
                          style: TextStyle(
                            color: Colors.white,
                            fontSize: 17,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      const Icon(Icons.swap_horiz, color: Colors.white),
                    ],
                  ),
                );
              },
            ),
            const SizedBox(height: 8),
            Text(
              'الحوالات التي أصدرتها في هذه الجلسة.',
              textAlign: TextAlign.right,
              style: TextStyle(fontSize: 11, color: context.colors.muted),
            ),
          ],
        ),
      ),

      bottomNavigationBar: BottomNavigationBar(
        currentIndex: selectedIndex.clamp(0, _tabs.length - 1),
        onTap: handleNavigation,
        type: BottomNavigationBarType.fixed,
        backgroundColor: context.colors.bar,
        selectedItemColor: AppColors.gold,
        unselectedItemColor: Colors.white60,
        selectedFontSize: 11,
        unselectedFontSize: 11,
        items: [
          for (final tab in _tabs)
            BottomNavigationBarItem(icon: Icon(tab.$2), label: tab.$1),
        ],
      ),
    );
  }

  Widget _currencyBalanceCard(String code, String label) {
    final currency = cashboxBalances.firstWhere(
      (item) => item['currency_code'] == code,
      orElse: () => <String, dynamic>{},
    );

    final formattedBalance = formatCashboxBalance(currency['balance']);
    final symbol = currency['currency_symbol']?.toString() ?? '';
    final hasValidBalance = formattedBalance != null;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 8),
      decoration: BoxDecoration(
        color: context.colors.greenFill,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Column(
        children: [
          Text(
            code,
            style: const TextStyle(
              color: Colors.white,
              fontSize: 14,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 7),
          FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              '${formattedBalance ?? 'غير متاح'} $symbol',
              style: const TextStyle(
                color: Colors.white,
                fontSize: 19,
                fontWeight: FontWeight.bold,
              ),
            ),
          ),
          if (!hasValidBalance) ...[
            const SizedBox(height: 4),
            const Text(
              'تعذر التحقق من الرصيد',
              style: TextStyle(color: Colors.amberAccent, fontSize: 11),
            ),
          ],
          const SizedBox(height: 4),
          Text(
            label,
            style: const TextStyle(color: Colors.white70, fontSize: 11),
          ),
        ],
      ),
    );
  }

  Widget summaryCard(
    String title,
    String value,
    String currency,
    IconData icon,
    Color color,
  ) {
    return Container(
      height: 115,
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(12),
        boxShadow: const [
          BoxShadow(color: Colors.black12, blurRadius: 7, offset: Offset(0, 3)),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            maxLines: 2,
            style: const TextStyle(
              color: Colors.white,
              fontSize: 12,
              fontWeight: FontWeight.bold,
            ),
          ),
          const Spacer(),
          Text(
            value,
            style: const TextStyle(
              color: Colors.white,
              fontSize: 21,
              fontWeight: FontWeight.bold,
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(currency, style: const TextStyle(color: Colors.white70)),
              Icon(icon, color: Colors.white70, size: 23),
            ],
          ),
        ],
      ),
    );
  }

  Widget rateRow(String pair, ExchangeRateEntry? entry) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 16),
      child: Row(
        children: [
          Expanded(
            flex: 3,
            child: Text(
              pair.replaceAll('/', ' / '),
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ),
          Expanded(
            flex: 2,
            child: Text(
              entry?.buy.toStringAsFixed(4) ?? '—',
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ),
          Expanded(
            flex: 2,
            child: Text(
              entry?.sell.toStringAsFixed(4) ?? '—',
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ),
          Expanded(
            flex: 2,
            child: ValueListenableBuilder<Map<String, CurrencyPrediction>>(
              valueListenable: CurrencyPredictionsStore.predictions,
              builder: (context, _, _) {
                final p = CurrencyPredictionsStore.get(pair, 1);
                if (p == null) {
                  return const Text('—', textAlign: TextAlign.center);
                }
                final icon = p.direction == 'up'
                    ? Icons.arrow_upward
                    : p.direction == 'down'
                    ? Icons.arrow_downward
                    : Icons.trending_flat;
                final color = p.direction == 'up'
                    ? context.colors.success
                    : p.direction == 'down'
                    ? context.colors.danger
                    : context.colors.neutral;
                return Icon(icon, color: color, size: 20);
              },
            ),
          ),
        ],
      ),
    );
  }

  /// Quick actions the user may use, three to a row.
  List<Widget> _quickActionRows() {
    final cards = [
      if (canSeeMenuEntry(MenuEntry.myAttendance))
        actionCard(
          'دوامي',
          Icons.access_time_filled_outlined,
          context.colors.accent,
          onTap: openMyAttendance,
        ),
      if (canSeeMenuEntry(MenuEntry.issueTransfer))
        actionCard(
          'إصدار حوالة',
          Icons.north_east,
          context.colors.success,
          onTap: openOutgoingTransfer,
        ),
      if (canSeeMenuEntry(MenuEntry.payoutTransfer))
        actionCard(
          'استلام حوالة',
          Icons.south_west,
          context.colors.info,
          onTap: openIncomingTransfer,
        ),
      // Managers buy and sell from the bottom bar.
      if (canSeeMenuEntry(MenuEntry.attendanceManagement))
        actionCard(
          'حضور الموظفين',
          Icons.how_to_reg_outlined,
          context.colors.accent,
          onTap: openAttendanceManagement,
        )
      else if (canSeeMenuEntry(MenuEntry.exchangeOperations))
        actionCard(
          'شراء / بيع',
          Icons.currency_exchange,
          context.colors.info,
          onTap: openExchangeMenu,
        ),
      if (canSeeMenuEntry(MenuEntry.ownCashbox))
        actionCard(
          'الصندوق النقدي',
          Icons.account_balance_wallet_outlined,
          context.colors.danger,
          onTap: openOwnCashbox,
        ),
      if (canSeeMenuEntry(MenuEntry.customers))
        actionCard(
          'الزبائن',
          Icons.people_alt_outlined,
          context.colors.muted,
          onTap: openCustomersMenu,
        ),
    ];
    return [
      for (var start = 0; start < cards.length; start += 3) ...[
        if (start > 0) const SizedBox(height: 10),
        Row(children: cards.sublist(start, (start + 3).clamp(0, cards.length))),
      ],
    ];
  }

  Widget actionCard(
    String title,
    IconData icon,
    Color color, {
    VoidCallback? onTap,
  }) {
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Container(
          margin: const EdgeInsets.symmetric(horizontal: 4),
          height: 84,
          decoration: BoxDecoration(
            color: context.colors.surface,
            borderRadius: BorderRadius.circular(12),
            boxShadow: const [
              BoxShadow(
                color: Colors.black12,
                blurRadius: 5,
                offset: Offset(0, 2),
              ),
            ],
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, color: color, size: 27),
              const SizedBox(height: 8),
              Text(
                title,
                textAlign: TextAlign.center,
                maxLines: 2,
                style: const TextStyle(
                  fontSize: 10,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
