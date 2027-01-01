import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'cashbox_balances_screen.dart';
import 'cashbox_statement_screen.dart';
import 'cashboxes_screen.dart';
import 'services/vault_service.dart';
import 'session_context.dart';
import 'vault_movement_screen.dart';
import 'vault_requests_screen.dart';

/// The vault of the branch and the cashboxes of its employees.
class VaultCashboxesScreen extends StatelessWidget {
  const VaultCashboxesScreen({super.key, this.service});

  final VaultService? service;

  @override
  Widget build(BuildContext context) {
    final manager = FinExSession.isManager;
    // GET /cashboxes/vault: require_permission("manage_cashboxes").
    final seesVault = FinExSession.hasPermission('manage_cashboxes');
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('الخزنة والصناديق'),
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            _session(context),
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(13),
              decoration: BoxDecoration(
                color: context.colors.notice,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Text(
                manager
                    ? 'حركاتك بين الخزنة وصندوقك تُنفّذ فوراً. '
                          'طلبات الموظفين تنتظر موافقتك.'
                    : 'يُرسل طلبك إلى مدير الفرع، ولا يتحرك أي مبلغ قبل موافقته.',
                style: TextStyle(color: context.colors.onNotice),
              ),
            ),
            const SizedBox(height: 12),
            if (seesVault)
              _item(
                context,
                'أرصدة الخزنة',
                Icons.account_balance_outlined,
                () => VaultBalancesScreen(service: service),
              ),
            _item(
              context,
              'إضافة مبالغ من الخزنة',
              Icons.add_circle_outline,
              () => VaultMovementScreen(
                operation: VaultOperation.issue,
                service: service,
              ),
            ),
            _item(
              context,
              'إعادة مبالغ إلى الخزنة',
              Icons.keyboard_return,
              () => VaultMovementScreen(
                operation: VaultOperation.giveBack,
                service: service,
              ),
            ),
            _item(
              context,
              'طلبات الخزنة',
              Icons.rule,
              () => VaultRequestsScreen(service: service),
            ),
            if (seesVault)
              _item(
                context,
                'كشف حساب الخزنة',
                Icons.menu_book_outlined,
                () => CashboxStatementScreen(vault: service ?? VaultService()),
              ),
            _item(
              context,
              'أرصدة صندوقي',
              Icons.account_balance_wallet_outlined,
              () => const CashboxBalancesScreen(),
            ),
            _item(
              context,
              'كشف حركة صندوقي حسب العملة',
              Icons.receipt_long_outlined,
              () => const CashboxStatementScreen(),
            ),
            if (manager)
              _item(
                context,
                'صناديق موظفي الفرع',
                Icons.groups_outlined,
                () => const CashboxesScreen(),
              ),
          ],
        ),
      ),
    );
  }

  Widget _item(
    BuildContext context,
    String label,
    IconData icon,
    Widget Function() screen,
  ) => Card(
    child: ListTile(
      leading: Icon(icon, color: context.colors.ink),
      title: Text(label),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => Navigator.push(
        context,
        MaterialPageRoute<void>(builder: (_) => screen()),
      ),
    ),
  );

  Widget _session(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'بيانات الجلسة',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const SizedBox(height: 8),
          Text('الموظف: ${FinExSession.username ?? 'غير موثّق'}'),
          Text(
            'الفرع: ${FinExSession.hasVerifiedBranch ? (FinExSession.branchName ?? FinExSession.branchId!) : 'لم يُحدد من الخادم'}',
          ),
        ],
      ),
    ),
  );
}

/// What the vault holds. New capital is deposited from here.
class VaultBalancesScreen extends StatefulWidget {
  const VaultBalancesScreen({super.key, this.service});

  final VaultService? service;

  @override
  State<VaultBalancesScreen> createState() => _VaultBalancesScreenState();
}

class _VaultBalancesScreenState extends State<VaultBalancesScreen> {
  late final VaultService _service = widget.service ?? VaultService();
  List<VaultBalance>? _balances;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    List<VaultBalance>? balances;
    String? failure;
    try {
      balances = await _service.balances();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      // No old balance is shown as if it were the present one.
      _balances = balances;
      _error = failure;
    });
  }

  Future<void> _deposit() async {
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => VaultMovementScreen(
          operation: VaultOperation.capital,
          service: _service,
        ),
      ),
    );
    if (mounted) await _load();
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('أرصدة الخزنة'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            if (_balances == null && _error == null)
              const LinearProgressIndicator(),
            if (_error != null)
              ListTile(
                title: Text(
                  _error!,
                  style: TextStyle(color: context.colors.danger),
                ),
                trailing: IconButton(
                  tooltip: 'إعادة المحاولة',
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            for (final (id: _, :balance) in _balances ?? const <VaultBalance>[])
              Card(
                color: context.colors.surface,
                child: ListTile(
                  key: ValueKey('vault-${balance.currency}'),
                  title: Text(balance.currency),
                  subtitle: balance.enabled
                      ? null
                      : Text(
                          'غير مفعّلة محاسبياً: لا يوجد سعر تقييم رسمي سارٍ',
                          style: TextStyle(color: context.colors.danger),
                        ),
                  trailing: Text(
                    '${balance.amount} ${balance.currency}',
                    textDirection: TextDirection.ltr,
                    style: TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                      color: context.colors.ink,
                    ),
                  ),
                ),
              ),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: _deposit,
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.gold,
                foregroundColor: AppColors.onGold,
              ),
              icon: const Icon(Icons.savings_outlined),
              label: const Text('إيداع رأس مال في الخزنة'),
            ),
          ],
        ),
      ),
    ),
  );
}
