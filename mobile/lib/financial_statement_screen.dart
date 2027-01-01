import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/api_errors.dart';
import 'services/financial_report_service.dart';

const _accountNames = {
  '1100': 'النقد في الصناديق',
  '1200': 'الحسابات البنكية',
  '1300': 'مديونيات الزبائن',
  '1500': 'الأصول الثابتة',
  '2100': 'الحوالات المستحقة',
  '2200': 'أرصدة الزبائن',
  '3100': 'رأس المال',
  '3200': 'الأرصدة الافتتاحية',
  '4100': 'أرباح الصرافة',
  '4200': 'عمولات الحوالات',
  '4300': 'زيادات الصناديق',
  '5100': 'الإيجار',
  '5200': 'الرواتب',
  '5300': 'الكهرباء والمياه والخدمات',
  '5400': 'الصيانة',
  '5500': 'خسائر الصرافة',
  '5600': 'الضرائب',
  '5700': 'رسوم بنكية وحكومية',
  '5800': 'عجز الصناديق',
  '5900': 'مصاريف تشغيلية أخرى',
};

/// A row of a statement: its label and amount.
typedef _Row = (String label, String amount);

/// The balance sheet at the end of a day, or the income statement of a period,
/// of the reader's own branch.
class FinancialStatementScreen extends StatefulWidget {
  const FinancialStatementScreen.balanceSheet({super.key, this.service})
    : isBalanceSheet = true,
      today = false;

  const FinancialStatementScreen.income({
    super.key,
    this.service,
    this.today = false,
  })
    : isBalanceSheet = false;

  final bool isBalanceSheet;

  /// Starts with today instead of this month.
  final bool today;
  final FinancialReportService? service;

  @override
  State<FinancialStatementScreen> createState() =>
      _FinancialStatementScreenState();
}

class _FinancialStatementScreenState extends State<FinancialStatementScreen> {
  late final FinancialReportService _service =
      widget.service ?? FinancialReportService();
  late DateTime _from, _to;
  BalanceSheet? _sheet;
  IncomeStatement? _income;
  String? _error;
  bool _loading = true;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    final now = DateTime.now();
    _to = DateTime(now.year, now.month, now.day);
    _from = widget.today ? _to : DateTime(now.year, now.month);
    _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      // No older statement stays on screen under other dates.
      _sheet = null;
      _income = null;
      _error = null;
      _loading = true;
    });
    BalanceSheet? sheet;
    IncomeStatement? income;
    String? failure;
    // The chosen day counts to its end.
    final end = DateTime(_to.year, _to.month, _to.day + 1);
    try {
      if (widget.isBalanceSheet) {
        sheet = await _service.balanceSheet(end);
      } else {
        income = await _service.incomeStatement(_from, end);
      }
    } on Exception catch (error) {
      failure = errorMessage(error);
    }
    if (!mounted || request != _request) return;
    setState(() {
      _sheet = sheet;
      _income = income;
      _error = failure;
      _loading = false;
    });
  }

  Future<void> _chooseDate(bool start) async {
    final date = await showDatePicker(
      context: context,
      initialDate: start ? _from : _to,
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (date == null || !mounted) return;
    setState(() => start ? _from = date : _to = date);
    await _load();
  }

  static String _date(DateTime value) =>
      '${value.year}-${value.month.toString().padLeft(2, '0')}-'
      '${value.day.toString().padLeft(2, '0')}';

  Widget _dateButton(String label, DateTime date, bool start) => Expanded(
    child: OutlinedButton.icon(
      onPressed: () => _chooseDate(start),
      icon: const Icon(Icons.calendar_today_outlined, size: 17),
      label: Text('$label ${_date(date)}'),
    ),
  );

  static List<_Row> _rows(List<AccountAmount> accounts) => [
    for (final account in accounts)
      (_accountNames[account.code] ?? account.name, account.amount),
  ];

  Widget _line(_Row row, {bool bold = false}) {
    final style = TextStyle(
      fontWeight: bold ? FontWeight.bold : FontWeight.normal,
      color: context.colors.ink,
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Expanded(child: Text(row.$1, style: style)),
          Text(row.$2, textDirection: TextDirection.ltr, style: style),
        ],
      ),
    );
  }

  Widget _section(String title, List<_Row> rows, _Row total) => Card(
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            title,
            style: TextStyle(
              fontSize: 16,
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const Divider(),
          for (final row in rows) _line(row),
          const Divider(),
          _line(total, bold: true),
        ],
      ),
    ),
  );

  Widget _heading(String branch) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Text(
      'الفرع: $branch\n'
      'المبالغ بالدولار الأمريكي حسب سعر التقييم وقت كل عملية.',
      style: TextStyle(color: context.colors.muted),
    ),
  );

  List<Widget> _balanceSheet(BalanceSheet sheet) => [
    _heading(sheet.branchName),
    if (!sheet.isBalanced)
      Card(
        color: context.colors.dangerSurface,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Text(
            'القائمة غير متوازنة، والفرق ${sheet.difference}. '
            'راجع القيود المحاسبية قبل اعتمادها.',
          ),
        ),
      ),
    _section('الأصول', _rows(sheet.assets), (
      'إجمالي الأصول',
      sheet.totalAssets,
    )),
    _section('الالتزامات', _rows(sheet.liabilities), (
      'إجمالي الالتزامات',
      sheet.totalLiabilities,
    )),
    if (sheet.isOwedTransfers)
      Padding(
        padding: EdgeInsets.all(8),
        child: Text(
          'الرصيد السالب في «الحوالات المستحقة» يعني أن الفرع صرف حوالات '
          'أصدرتها فروع أخرى، فهو مبلغ له على تلك الفروع.',
          style: TextStyle(fontSize: 12, color: context.colors.muted),
        ),
      ),
    _section(
      'حقوق الملكية',
      [
        ..._rows(sheet.equity),
        ('الأرباح أو الخسائر المتراكمة', sheet.accumulatedResult),
      ],
      ('إجمالي حقوق الملكية', sheet.totalEquity),
    ),
  ];

  List<Widget> _incomeStatement(IncomeStatement income) => [
    _heading(income.branchName),
    _section('الإيرادات', _rows(income.revenue), (
      'إجمالي الإيرادات',
      income.totalRevenue,
    )),
    _section('المصاريف والخسائر', _rows(income.expenses), (
      'إجمالي المصاريف والخسائر',
      income.totalExpenses,
    )),
    Card(
      color: context.colors.notice,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: _line((
          income.netResult.startsWith('-') ? 'صافي الخسارة' : 'صافي الربح',
          income.netResult,
        ), bold: true),
      ),
    ),
  ];

  @override
  Widget build(BuildContext context) {
    final sheet = _sheet, income = _income;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: Text(
            widget.isBalanceSheet ? 'قائمة المركز المالي' : 'قائمة الدخل',
          ),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Row(
                children: [
                  if (!widget.isBalanceSheet) ...[
                    _dateButton('من', _from, true),
                    const SizedBox(width: 8),
                  ],
                  _dateButton(
                    widget.isBalanceSheet ? 'حتى نهاية' : 'إلى',
                    _to,
                    false,
                  ),
                ],
              ),
              const SizedBox(height: 12),
              if (_loading) const LinearProgressIndicator(),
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
              ],
              if (sheet != null) ..._balanceSheet(sheet),
              if (income != null) ..._incomeStatement(income),
            ],
          ),
        ),
      ),
    );
  }
}
