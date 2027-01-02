import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'services/api_errors.dart';
import 'services/financial_report_service.dart';

/// What each employee of the manager's branch did in a period, by default
/// today. Read-only.
class EmployeeActivityScreen extends StatefulWidget {
  const EmployeeActivityScreen({super.key, this.service});

  final FinancialReportService? service;

  @override
  State<EmployeeActivityScreen> createState() => _EmployeeActivityScreenState();
}

class _EmployeeActivityScreenState extends State<EmployeeActivityScreen> {
  late final FinancialReportService _service =
      widget.service ?? FinancialReportService();
  late DateTime _from = _today, _to = _today;
  List<EmployeeActivity>? _employees;
  String? _error;
  int _request = 0;

  static DateTime get _today => DateUtils.dateOnly(DateTime.now());

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      // No old sum is shown under a new period.
      _employees = null;
      _error = null;
    });
    List<EmployeeActivity>? employees;
    String? failure;
    try {
      employees = await _service.employeeActivity(
        _from,
        // The chosen day counts to its end.
        DateTime(_to.year, _to.month, _to.day + 1),
      );
    } on Exception catch (error) {
      failure = errorMessage(error);
    }
    if (!mounted || request != _request) return;
    setState(() {
      _employees = employees;
      _error = failure;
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
    start ? _from = date : _to = date;
    await _load();
  }

  void _choosePeriod(DateTime from) {
    _from = from;
    _to = _today;
    _load();
  }

  Widget _dateButton(String label, DateTime date, bool start) => Expanded(
    child: OutlinedButton.icon(
      onPressed: () => _chooseDate(start),
      icon: const Icon(Icons.calendar_today_outlined, size: 17),
      label: Text('$label ${formatDate(date)}'),
    ),
  );

  Widget _currency(CurrencyActivity currency) {
    final colors = context.colors;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Divider(),
        Text(
          currency.code,
          style: TextStyle(fontWeight: FontWeight.bold, color: colors.ink),
        ),
        for (final (label, count, amount, color) in [
          (
            'حوالات أصدرها',
            currency.issuedCount,
            currency.fees == '0.00'
                ? currency.issued
                : '${currency.issued} + عمولة ${currency.fees}',
            colors.ink,
          ),
          ('حوالات صرفها', currency.paidCount, currency.paid, colors.ink),
          ('شراء عملة', currency.boughtCount, currency.bought, colors.ink),
          ('بيع عملة', currency.soldCount, currency.sold, colors.ink),
        ])
          if (count > 0) _row('$label ($count)', amount, color),
        for (final (label, amount, color) in [
          ('قبض الصندوق', currency.cashIn, colors.success),
          ('دفع الصندوق', currency.cashOut, colors.danger),
          ('عجز عند الإغلاق', currency.shortage, colors.danger),
          ('زيادة عند الإغلاق', currency.surplus, colors.warning),
        ])
          if (amount != '0.00') _row(label, amount, color),
      ],
    );
  }

  Widget _row(String label, String amount, Color color) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 2),
    child: Row(
      children: [
        Expanded(
          child: Text(label, style: TextStyle(color: context.colors.ink)),
        ),
        Flexible(
          child: Text(
            amount,
            textAlign: TextAlign.end,
            style: TextStyle(fontWeight: FontWeight.bold, color: color),
          ),
        ),
      ],
    ),
  );

  Widget _card(EmployeeActivity employee) {
    final colors = context.colors;
    return Card(
      key: ValueKey('employee-${employee.userId}'),
      color: colors.surface,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              employee.isActive
                  ? employee.name
                  : '${employee.name} (حساب معطّل)',
              style: TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.bold,
                color: colors.ink,
              ),
            ),
            if (employee.closings > 0)
              Text(
                'مرات إغلاق الصندوق: ${employee.closings}',
                style: TextStyle(color: colors.muted),
              ),
            if (employee.currencies.isEmpty)
              Text(
                'لا حركات في هذه الفترة.',
                style: TextStyle(color: colors.muted),
              ),
            for (final currency in employee.currencies) _currency(currency),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, employees = _employees, today = _today;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('حركات الموظفين'),
          centerTitle: true,
          backgroundColor: colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                'ما نفّذه كل موظف في فرعك. مبالغ الشراء والبيع بالعملة '
                'الأساسية للزوج. يشمل قبض الصندوق ودفعه كل حركاته، ومنها '
                'الحوالات والصرافة والنقل من الخزنة وإليها.',
                style: TextStyle(color: colors.muted),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                children: [
                  for (final (label, from) in [
                    ('اليوم', today),
                    (
                      'آخر 7 أيام',
                      DateTime(today.year, today.month, today.day - 6),
                    ),
                    ('هذا الشهر', DateTime(today.year, today.month)),
                  ])
                    ActionChip(
                      label: Text(label),
                      onPressed: () => _choosePeriod(from),
                    ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _dateButton('من', _from, true),
                  const SizedBox(width: 8),
                  _dateButton('إلى', _to, false),
                ],
              ),
              const SizedBox(height: 12),
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: colors.danger),
                ),
                TextButton.icon(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ] else if (employees == null)
                const LinearProgressIndicator()
              else ...[
                // Who did something comes first.
                for (final employee in employees)
                  if (!employee.isIdle) _card(employee),
                for (final employee in employees)
                  if (employee.isIdle) _card(employee),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
