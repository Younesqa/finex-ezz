import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'customer_account_screen.dart';
import 'customer_transfer_screen.dart';
import 'customer_voucher_screen.dart';
import 'expense_screen.dart';
import 'financial_statement_screen.dart';
import 'opening_balances_screen.dart';
import 'services/voucher_service.dart';
import 'session_context.dart';
import 'vouchers_screen.dart';

/// What is done with money outside exchanges and transfers.
class FinanceScreen extends StatelessWidget {
  const FinanceScreen({super.key, this.service});

  final VoucherService? service;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    Widget entry(String title, IconData icon, Widget screen) => Card(
      child: ListTile(
        leading: Icon(icon, color: colors.ink),
        title: Text(title),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute<void>(builder: (_) => screen),
        ),
      ),
    );
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('المالية'),
          centerTitle: true,
          backgroundColor: colors.bar,
          foregroundColor: Colors.white,
        ),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            entry(
              'قائمة السندات',
              Icons.receipt_long_outlined,
              VouchersScreen(service: service),
            ),
            entry(
              'دفع مصاريف من الصندوق',
              Icons.payments_outlined,
              ExpenseScreen(service: service),
            ),
            entry(
              'دفع الضرائب من الصندوق',
              Icons.account_balance_outlined,
              ExpenseScreen(isTax: true, service: service),
            ),
            entry(
              'سند قبض من زبون',
              Icons.call_received,
              CustomerVoucherScreen(isReceipt: true, service: service),
            ),
            entry(
              'سند صرف لزبون',
              Icons.call_made,
              CustomerVoucherScreen(isReceipt: false, service: service),
            ),
            // The server lets only managers post it.
            if (FinExSession.isManager)
              entry(
                'سند قيد بين زبونين',
                Icons.swap_horiz,
                CustomerTransferScreen(service: service),
              ),
            entry(
              'كشف حساب زبون',
              Icons.manage_search,
              CustomerAccountScreen(service: service),
            ),
            // The server lets only managers record them.
            if (FinExSession.isManager)
              entry(
                'الأرصدة الافتتاحية',
                Icons.lock_open_outlined,
                OpeningBalancesScreen(service: service),
              ),
            // The server refuses the statement without this permission.
            if (FinExSession.hasPermission('view_financial_reports'))
              entry(
                'الأرباح والخسائر اليومية',
                Icons.bar_chart,
                const FinancialStatementScreen.income(today: true),
              ),
          ],
        ),
      ),
    );
  }
}
