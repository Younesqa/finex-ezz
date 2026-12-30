import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'cashbox_statement_screen.dart';
import 'services/cashbox_service.dart';

/// The four balances of one cashbox. They are never added together.
class CashboxBalancesList extends StatelessWidget {
  const CashboxBalancesList(this.cashbox, {super.key});

  final EmployeeCashbox cashbox;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      for (final (code, name) in cashboxCurrencies)
        ListTile(
          dense: true,
          key: ValueKey('balance-${cashbox.userId}-$code'),
          leading: CircleAvatar(
            backgroundColor: context.colors.notice,
            child: Text(
              code,
              style: TextStyle(fontSize: 11, color: context.colors.ink),
            ),
          ),
          title: Text(name),
          subtitle: cashbox.disabledCurrencies.contains(code)
              ? Text(
                  'غير مفعّلة محاسبياً: لا يوجد سعر تقييم رسمي سارٍ',
                  style: TextStyle(color: context.colors.danger),
                )
              : null,
          trailing: Text(
            '${cashbox.balances[code] ?? 'غير متاح'} $code',
            textDirection: TextDirection.ltr,
            style: TextStyle(
              fontSize: 16,
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
        ),
    ],
  );
}

/// The signed-in employee's own cashbox.
class CashboxBalancesScreen extends StatefulWidget {
  const CashboxBalancesScreen({super.key, this.service});

  final CashboxService? service;

  @override
  State<CashboxBalancesScreen> createState() => _CashboxBalancesScreenState();
}

class _CashboxBalancesScreenState extends State<CashboxBalancesScreen> {
  late final CashboxService _service = widget.service ?? CashboxService();
  EmployeeCashbox? _cashbox;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    EmployeeCashbox? cashbox;
    String? failure;
    try {
      cashbox = await _service.getMine();
    } on CashboxException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    // After a failure no older balance stays on screen as if it were current.
    setState(() {
      _cashbox = cashbox;
      _error = failure;
    });
  }

  @override
  Widget build(BuildContext context) {
    final cashbox = _cashbox;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('عملات صندوقي'),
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
              ] else if (cashbox == null)
                const LinearProgressIndicator()
              else ...[
                Card(
                  color: context.colors.surface,
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          'صندوق ${cashbox.fullName}',
                          style: TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                            color: context.colors.ink,
                          ),
                        ),
                        Text('الفرع: ${cashbox.branchName}'),
                        const Divider(),
                        CashboxBalancesList(cashbox),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 12),
                FilledButton.icon(
                  style: FilledButton.styleFrom(
              backgroundColor: context.colors.bar,
              foregroundColor: Colors.white,
            ),
                  onPressed: () => Navigator.push(
                    context,
                    MaterialPageRoute<void>(
                      builder: (_) => CashboxStatementScreen(service: _service),
                    ),
                  ),
                  icon: const Icon(Icons.receipt_long_outlined),
                  label: const Text('كشف حركة صندوقي'),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
