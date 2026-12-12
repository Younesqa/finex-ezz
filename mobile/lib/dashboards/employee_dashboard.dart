import 'package:flutter/material.dart';

import '../incoming_transfer_screen.dart';
import '../transfers_menu.dart';
import '../exchange_screen.dart';
import '../customers_screen.dart';
import '../exchange_rates_screen.dart';
import '../cashbox_balances_screen.dart';
import '../session_context.dart';
import '../notifications_panel.dart';
import '../login.dart';

const _employeeNavy = Color(0xFF001329);
const _employeeGold = Color(0xFFFFB900);

class EmployeeDashboard extends StatefulWidget {
  const EmployeeDashboard({super.key});

  @override
  State<EmployeeDashboard> createState() => _EmployeeDashboardState();
}

class _EmployeeDashboardState extends State<EmployeeDashboard> {
  int selectedIndex = 0;

  void _open(Widget screen) {
    Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
  }

  void _logout() {
    FinExSession.clear();
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const LoginScreen()),
      (_) => false,
    );
  }

  Widget _actionCard(
    String title,
    IconData icon,
    Color color,
    VoidCallback onTap,
  ) {
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Container(
          height: 100,
          margin: const EdgeInsets.all(5),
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
              Icon(icon, color: color, size: 29),
              const SizedBox(height: 9),
              Text(
                title,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _drawerTile(String title, IconData icon, VoidCallback onTap) {
    return ListTile(
      leading: Icon(icon, color: _employeeNavy),
      title: Text(title),
      trailing: const Icon(Icons.chevron_right),
      onTap: onTap,
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      endDrawer: const NotificationsPanel(),
      drawer: Drawer(
        child: SafeArea(
          child: Column(
            children: [
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(22),
                color: _employeeNavy,
                child: const Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      Icons.currency_exchange,
                      color: _employeeGold,
                      size: 42,
                    ),
                    SizedBox(height: 10),
                    Text(
                      'FinEx',
                      style: TextStyle(
                        color: Colors.white,
                        fontSize: 25,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    Text(
                      'لوحة الموظف',
                      style: TextStyle(color: Colors.white70),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: ListView(
                  children: [
                    _drawerTile('الحوالات', Icons.swap_horiz, () {
                      Navigator.pop(context);
                      showTransfersMenu(context);
                    }),
                    _drawerTile('الصرافة', Icons.currency_exchange, () {
                      Navigator.pop(context);
                      _open(const ExchangeScreen(isQuick: true));
                    }),
                    _drawerTile('العملاء', Icons.people_outline, () {
                      Navigator.pop(context);
                      _open(const CustomersMenuScreen());
                    }),
                    _drawerTile(
                      'أسعار العملات',
                      Icons.monetization_on_outlined,
                      () {
                        Navigator.pop(context);
                        _open(const ExchangeRatesScreen());
                      },
                    ),
                    _drawerTile(
                      'رصيد صندوقي',
                      Icons.account_balance_wallet_outlined,
                      () {
                        Navigator.pop(context);
                        _open(const CashboxBalancesScreen());
                      },
                    ),
                    const Divider(),
                    _drawerTile('تسجيل الخروج', Icons.logout, _logout),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
      appBar: AppBar(
        backgroundColor: _employeeNavy,
        foregroundColor: Colors.white,
        centerTitle: true,
        title: const Text('الرئيسية'),
        leading: Builder(
          builder: (drawerContext) => IconButton(
            icon: const Icon(Icons.menu),
            onPressed: () => Scaffold.of(drawerContext).openDrawer(),
          ),
        ),
        actions: [
          Builder(
            builder: (notificationContext) => IconButton(
              icon: const Icon(Icons.notifications_outlined),
              onPressed: () => Scaffold.of(notificationContext).openEndDrawer(),
            ),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              color: _employeeNavy,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'مرحبًا بك',
                  style: TextStyle(
                    color: _employeeGold,
                    fontSize: 20,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  'الموظف: ${FinExSession.username ?? "غير محدد"}',
                  style: const TextStyle(color: Colors.white),
                ),
                const SizedBox(height: 7),
                Text(
                  'الفرع: ${FinExSession.branchName ?? "غير مرتبط"}',
                  style: const TextStyle(color: Colors.white),
                ),
                const SizedBox(height: 7),
                Text(
                  'الصندوق: ${FinExSession.cashboxName ?? "غير محدد"}',
                  style: const TextStyle(color: Colors.white),
                ),
              ],
            ),
          ),
          const SizedBox(height: 24),
          const Align(
            alignment: Alignment.centerRight,
            child: Text(
              'الإجراءات السريعة',
              style: TextStyle(
                fontSize: 18,
                fontWeight: FontWeight.bold,
                color: _employeeNavy,
              ),
            ),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              _actionCard(
                'حوالة صادرة',
                Icons.north_east,
                Colors.green,
                () => showTransfersMenu(context),
              ),
              _actionCard(
                'حوالة واردة',
                Icons.south_west,
                Colors.blue,
                () => _open(const IncomingTransferScreen()),
              ),
            ],
          ),
          Row(
            children: [
              _actionCard(
                'الصرافة',
                Icons.currency_exchange,
                Colors.blue,
                () => _open(const ExchangeScreen(isQuick: true)),
              ),
              _actionCard(
                'العملاء',
                Icons.people_outline,
                Colors.grey,
                () => _open(const CustomersMenuScreen()),
              ),
            ],
          ),
          Row(
            children: [
              _actionCard(
                'رصيد الصندوق',
                Icons.account_balance_wallet_outlined,
                Colors.red,
                () => _open(const CashboxBalancesScreen()),
              ),
              _actionCard(
                'أسعار العملات',
                Icons.monetization_on_outlined,
                _employeeGold,
                () => _open(const ExchangeRatesScreen()),
              ),
            ],
          ),
        ],
      ),
      bottomNavigationBar: BottomNavigationBar(
        currentIndex: selectedIndex,
        onTap: (index) {
          setState(() => selectedIndex = index);

          if (index == 1) {
            showTransfersMenu(context);
          } else if (index == 2) {
            _open(const CashboxBalancesScreen());
          } else if (index == 3) {
            _open(const CustomersMenuScreen());
          }
        },
        type: BottomNavigationBarType.fixed,
        backgroundColor: _employeeNavy,
        selectedItemColor: _employeeGold,
        unselectedItemColor: Colors.white60,
        items: const [
          BottomNavigationBarItem(icon: Icon(Icons.home), label: 'الرئيسية'),
          BottomNavigationBarItem(
            icon: Icon(Icons.swap_horiz),
            label: 'الحوالات',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.account_balance_wallet_outlined),
            label: 'الصندوق',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.people_outline),
            label: 'العملاء',
          ),
        ],
      ),
    );
  }
}
