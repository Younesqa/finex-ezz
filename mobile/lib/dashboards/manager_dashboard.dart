import 'package:flutter/material.dart';

import '../services/auth_service.dart';
import '../audit_logs_screen.dart';
import '../password_reset_requests_screen.dart';
import '../transfers_menu.dart';
import '../outgoing_transfer_screen.dart';
import '../incoming_transfer_screen.dart';
import '../exchange_screen.dart';
import '../customers_screen.dart';
import '../exchange_rates_screen.dart';
import '../exchange_rates_store.dart';
import '../login.dart';
import '../cashbox_closing_screen.dart';
import '../vault_cashboxes_screen.dart';
import '../cashbox_balances_screen.dart';
import '../finance_screen.dart';
import '../session_context.dart';
import '../notifications_panel.dart';
import '../database_modules_screen.dart';
import '../users_screen.dart';
import '../reports_screen.dart';
import '../transfer_store.dart';
import '../currency_predictions_screen.dart';
import '../services/cashbox_service.dart';

const navy = Color(0xFF001329);
const gold = Color(0xFFFFB900);

@visibleForTesting
String? formatCashboxBalance(Object? balance) {
  if (balance is! num && balance is! String) return null;
  final parsed = double.tryParse(balance.toString());
  if (parsed == null || !parsed.isFinite) return null;
  return parsed.toStringAsFixed(2);
}

class ManagerDashboard extends StatefulWidget {
  const ManagerDashboard({super.key});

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

  @override
  void initState() {
    super.initState();
    refreshRates();
    refreshBalances();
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
        balancesError = e.toString().replaceFirst('Exception: ', '');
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

  void openExchangeMenu() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const ExchangeScreen(isQuick: true)),
    );
  }

  void openCustomersMenu() {
    if (!FinExSession.hasPermission('view_customers') &&
        !FinExSession.hasPermission('manage_customers')) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('ليس لديك صلاحية لعرض الزبائن.')),
      );
      return;
    }
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const CustomersMenuScreen()),
    );
  }

  void _drawerOpen(Widget screen) {
    Navigator.pop(context);
    Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
  }

  void _drawerComingSoon(String section) {
    Navigator.pop(context);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          'قسم $section سيتم تفعيله بعد تجهيز شاشته وربطه بالنظام.',
        ),
      ),
    );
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
    _drawerOpen(const CashboxClosingScreen());
  }

  Widget _drawerTile(
    String title,
    IconData icon,
    VoidCallback onTap, {
    bool danger = false,
  }) => ListTile(
    leading: Icon(icon, color: danger ? Colors.red.shade700 : navy),
    title: Text(
      title,
      style: TextStyle(
        fontWeight: FontWeight.w600,
        color: danger ? Colors.red.shade700 : navy,
      ),
    ),
    trailing: const Icon(Icons.chevron_right, size: 18, color: Colors.black38),
    onTap: onTap,
  );

  Widget _buildDrawer() => Drawer(
    backgroundColor: const Color(0xFFF8F9FB),
    child: SafeArea(
      child: Column(
        children: [
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 27),
            color: navy,
            child: const Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.currency_exchange, color: gold, size: 43),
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
              children: [
                _drawerTile(
                  'الإعدادات',
                  Icons.settings_outlined,
                  () => _drawerOpen(const UsersScreen()),
                ),
                _drawerTile(
                  'طلبات إعادة تعيين كلمات المرور',
                  Icons.lock_reset,
                  () => _drawerOpen(const PasswordResetRequestsScreen()),
                ),
                _drawerTile(
                  'سجل التدقيق',
                  Icons.history,
                  () => _drawerOpen(const AuditLogsScreen()),
                ),
                _drawerTile(
                  'حركات الصرافة',
                  Icons.currency_exchange,
                  () => _drawerOpen(const ExchangeScreen(isQuick: true)),
                ),
                _drawerTile('العملات', Icons.monetization_on_outlined, () {
                  Navigator.pop(context);
                  openRates();
                }),
                _drawerTile(
                  'الخزنة والصناديق',
                  Icons.account_balance_wallet_outlined,
                  () => _drawerOpen(const VaultCashboxesScreen()),
                ),
                if (FinExSession.hasPermission('view_customers') ||
                    FinExSession.hasPermission('manage_customers'))
                  _drawerTile(
                    'الزبائن',
                    Icons.people_outline,
                    () => _drawerOpen(const CustomersMenuScreen()),
                  ),
                _drawerTile(
                  'شركات الصرافة',
                  Icons.business_outlined,
                  () => _drawerComingSoon('شركات الصرافة'),
                ),
                _drawerTile(
                  'المالية',
                  Icons.account_balance_outlined,
                  () => _drawerOpen(const FinanceScreen()),
                ),
                _drawerTile(
                  'وحدات قاعدة البيانات',
                  Icons.account_tree_outlined,
                  () => _drawerOpen(const DatabaseModulesScreen()),
                ),
                _drawerTile(
                  'التقارير',
                  Icons.bar_chart_outlined,
                  () => _drawerOpen(const ReportsScreen()),
                ),
                _drawerTile(
                  'توقع أسعار العملات',
                  Icons.trending_up,
                  () => _drawerOpen(const CurrencyPredictionsScreen()),
                ),
                const Divider(height: 24),
                _drawerTile(
                  'إغلاق النظام / إغلاق الصندوق',
                  Icons.lock_outline,
                  _openCashboxClosing,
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

  void handleNavigation(int index) {
    if (index == 1) {
      showTransfersMenu(context);
      return;
    }
    if (index == 2) {
      Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => const CashboxBalancesScreen()),
      );
      return;
    }
    if (index == 3) {
      Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => const ReportsScreen()),
      );
      return;
    }

    setState(() {
      selectedIndex = index;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      drawer: _buildDrawer(),
      endDrawer: const NotificationsPanel(),

      appBar: AppBar(
        backgroundColor: navy,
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
              icon: const Icon(Icons.notifications_outlined),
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
            const Text(
              'أرصدة الصندوق حسب العملة',
              textAlign: TextAlign.right,
              style: TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.bold,
                color: navy,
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
                    style: const TextStyle(color: Colors.red),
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
                  child: const Text(
                    'عرض الكل',
                    style: TextStyle(
                      color: Color(0xFF00643D),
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
              color: Colors.white,
              elevation: 3,
              child: Column(
                children: [
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 12, vertical: 14),
                    child: Row(
                      children: [
                        Expanded(
                          flex: 3,
                          child: Text(
                            'زوج العملات',
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              color: navy,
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
                              color: navy,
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
                              color: navy,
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
                              color: navy,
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

            Row(
              children: [
                actionCard(
                  'إصدار حوالة',
                  Icons.north_east,
                  Colors.green,
                  onTap: openOutgoingTransfer,
                ),
                actionCard(
                  'استلام حوالة',
                  Icons.south_west,
                  Colors.blue,
                  onTap: openIncomingTransfer,
                ),
                actionCard(
                  'شراء / بيع',
                  Icons.currency_exchange,
                  Colors.blue,
                  onTap: openExchangeMenu,
                ),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                actionCard(
                  'الصندوق النقدي',
                  Icons.account_balance_wallet_outlined,
                  Colors.red,
                ),
                actionCard(
                  'الزبائن',
                  Icons.people_alt_outlined,
                  Colors.grey,
                  onTap: openCustomersMenu,
                ),
              ],
            ),
            const SizedBox(height: 20),
            ValueListenableBuilder<List<TransferRecord>>(
              valueListenable: transferRecords,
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
                    color: const Color(0xFF1955B5),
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
            const Text(
              'العداد تجريبي للحوالات الصادرة المحفوظة في هذه الجلسة فقط.',
              textAlign: TextAlign.right,
              style: TextStyle(fontSize: 11, color: Colors.black54),
            ),
          ],
        ),
      ),

      bottomNavigationBar: BottomNavigationBar(
        currentIndex: selectedIndex,
        onTap: handleNavigation,
        type: BottomNavigationBarType.fixed,
        backgroundColor: navy,
        selectedItemColor: gold,
        unselectedItemColor: Colors.white60,
        selectedFontSize: 11,
        unselectedFontSize: 11,
        items: const [
          BottomNavigationBarItem(icon: Icon(Icons.home), label: 'الرئيسية'),
          BottomNavigationBarItem(
            icon: Icon(Icons.swap_horiz),
            label: 'الحوالات',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.monetization_on_outlined),
            label: 'العملات',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.bar_chart),
            label: 'التقارير',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.more_horiz),
            label: 'المزيد',
          ),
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
        color: const Color(0xFF00643D),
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
                    ? Colors.green
                    : p.direction == 'down'
                    ? Colors.red
                    : Colors.blueGrey;
                return Icon(icon, color: color, size: 20);
              },
            ),
          ),
        ],
      ),
    );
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
            color: Colors.white,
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
