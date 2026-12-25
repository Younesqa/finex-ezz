import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'cashbox_balances_screen.dart';
import 'cashbox_statement_screen.dart';
import 'services/cashbox_service.dart';
import 'session_context.dart';

/// Cashboxes of the employees in the manager's branch. The backend creates a
/// cashbox with every employee, so none can be added here.
class CashboxesScreen extends StatefulWidget {
  const CashboxesScreen({super.key, this.service});

  final CashboxService? service;

  @override
  State<CashboxesScreen> createState() => _CashboxesScreenState();
}

class _CashboxesScreenState extends State<CashboxesScreen> {
  late final CashboxService _service = widget.service ?? CashboxService();
  List<EmployeeCashbox>? _cashboxes;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (FinExSession.isManager) _load();
  }

  Future<void> _load() async {
    List<EmployeeCashbox>? cashboxes;
    String? failure;
    try {
      cashboxes = await _service.getEmployees();
    } on CashboxException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _cashboxes = cashboxes;
      _error = failure;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return const Scaffold(
        body: Center(child: Text('صناديق الموظفين متاحة للمدير فقط')),
      );
    }
    final cashboxes = _cashboxes;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('صناديق موظفي الفرع'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
                TextButton.icon(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ] else if (cashboxes == null)
                const LinearProgressIndicator()
              else if (cashboxes.isEmpty)
                const Text('لا توجد صناديق.', textAlign: TextAlign.center)
              else
                for (final cashbox in cashboxes) _card(cashbox),
            ],
          ),
        ),
      ),
    );
  }

  Widget _card(EmployeeCashbox cashbox) => Card(
    color: context.colors.surface,
    child: Column(
      children: [
        ListTile(
          title: Text(
            cashbox.fullName,
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          subtitle: Text(
            cashbox.isActive
                ? cashbox.branchName
                : '${cashbox.branchName} - حساب موقوف',
          ),
          trailing: IconButton(
            key: ValueKey('statement-${cashbox.userId}'),
            tooltip: 'كشف الحركة',
            icon: const Icon(Icons.receipt_long_outlined),
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute<void>(
                builder: (_) => CashboxStatementScreen(
                  service: _service,
                  userId: cashbox.userId,
                  employeeName: cashbox.fullName,
                ),
              ),
            ),
          ),
        ),
        CashboxBalancesList(cashbox),
      ],
    ),
  );
}
