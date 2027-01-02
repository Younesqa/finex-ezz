import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'closing_time_card.dart';
import 'hebron_time.dart';
import 'services/api_errors.dart';
import 'services/attendance_service.dart';
import 'services/financial_report_service.dart';

const _months = [
  'كانون الثاني',
  'شباط',
  'آذار',
  'نيسان',
  'أيار',
  'حزيران',
  'تموز',
  'آب',
  'أيلول',
  'تشرين الأول',
  'تشرين الثاني',
  'كانون الأول',
];

/// What the recorded hours of the manager's branch cost in a month or a year,
/// until now.
class PayrollScreen extends StatefulWidget {
  const PayrollScreen({super.key, this.service, this.attendanceService});

  final FinancialReportService? service;
  final AttendanceService? attendanceService;

  @override
  State<PayrollScreen> createState() => _PayrollScreenState();
}

class _PayrollScreenState extends State<PayrollScreen> {
  late final FinancialReportService _service =
      widget.service ?? FinancialReportService();
  final DateTime _today = hebronToday();
  late int _year = _today.year;
  late int _month = _today.month;
  bool _wholeYear = false;
  Payroll? _payroll;
  String? _error;
  int _request = 0;

  bool get _isCurrent =>
      _year == _today.year && (_wholeYear || _month == _today.month);

  bool get _isFirst => _year == 2020 && (_wholeYear || _month == 1);

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      // No old sum is shown under a new period.
      _payroll = null;
      _error = null;
    });
    Payroll? payroll;
    String? failure;
    try {
      payroll = await _service.payroll(_year, _wholeYear ? null : _month);
    } on Exception catch (error) {
      failure = errorMessage(error);
    }
    if (!mounted || request != _request) return;
    setState(() {
      _payroll = payroll;
      _error = failure;
    });
  }

  void _move(int step) {
    if (_wholeYear) {
      _year += step;
    } else {
      final next = DateTime(_year, _month + step);
      _year = next.year;
      _month = next.month;
    }
    _load();
  }

  void _choose(bool wholeYear) {
    if (wholeYear == _wholeYear) return;
    _wholeYear = wholeYear;
    // A later month of this year has not begun.
    if (!wholeYear && _year == _today.year && _month > _today.month) {
      _month = _today.month;
    }
    _load();
  }

  Widget _row(String label, String value, {Color? color, bool bold = false}) =>
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(
          children: [
            Expanded(
              child: Text(label, style: TextStyle(color: context.colors.ink)),
            ),
            Text(
              value,
              style: TextStyle(
                color: color ?? context.colors.ink,
                fontWeight: bold ? FontWeight.bold : FontWeight.w600,
                fontSize: bold ? 17 : null,
              ),
            ),
          ],
        ),
      );

  Widget _card(List<Widget> children, {Key? key}) => Card(
    key: key,
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: children,
      ),
    ),
  );

  Widget _employee(EmployeePayroll employee) {
    final colors = context.colors;
    Widget hint(String text) =>
        Text(text, style: TextStyle(color: colors.warning));
    return _card(key: ValueKey('payroll-${employee.userId}'), [
      Text(
        employee.isActive ? employee.name : '${employee.name} (حساب معطّل)',
        style: TextStyle(
          fontSize: 16,
          fontWeight: FontWeight.bold,
          color: colors.ink,
        ),
      ),
      if (employee.hourlyWage != null)
        Text(
          'أجر الساعة الحالي: ${employee.hourlyWage} ILS',
          style: TextStyle(color: colors.muted),
        ),
      if (employee.isWorking)
        Text(
          'في الدوام الآن، والساعات محسوبة حتى هذه اللحظة.',
          style: TextStyle(color: colors.success),
        ),
      const Divider(),
      if (employee.sessions == 0)
        Text('لا دوام في هذه الفترة.', style: TextStyle(color: colors.muted))
      else ...[
        _row('مرات الدوام', '${employee.sessions}'),
        _row('ساعات معتمدة', employee.approvedHours),
        _row('ساعات بانتظار الاعتماد', employee.pendingHours),
        _row('راتب الساعات المعتمدة', '${employee.approvedPay} ILS'),
        _row('راتب الساعات المنتظرة', '${employee.pendingPay} ILS'),
        _row('الراتب المتوقع', '${employee.totalPay} ILS', bold: true),
      ],
      if (employee.underReview > 0)
        hint(
          'دوام بلا انصراف: ${employee.underReview}. لا يُحسب حتى تحدد وقت '
          'انصرافه في حضور الموظفين.',
        ),
      if (employee.withoutWage > 0)
        hint('دوام بلا أجر ساعة: ${employee.withoutWage}. لا يدخل في الراتب.'),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, payroll = _payroll;
    final period = _wholeYear ? '$_year' : '${_months[_month - 1]} $_year';
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('رواتب الموظفين'),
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
                'الراتب المتوقع في فرعك = ساعات الدوام المسجلة حتى الآن × أجر '
                'الساعة وقت الحضور. يبدأ العدّ بمسح رمز الحضور، ويتوقف '
                'بالانصراف أو عند ساعة الإغلاق.',
                style: TextStyle(color: colors.muted),
              ),
              const SizedBox(height: 8),
              ClosingTimeCard(
                service: widget.attendanceService,
                onChanged: _load,
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                children: [
                  for (final (label, wholeYear) in [
                    ('شهري', false),
                    ('سنوي', true),
                  ])
                    ChoiceChip(
                      label: Text(label),
                      selected: _wholeYear == wholeYear,
                      onSelected: (_) => _choose(wholeYear),
                    ),
                ],
              ),
              Row(
                children: [
                  IconButton(
                    tooltip: 'الفترة السابقة',
                    onPressed: _isFirst ? null : () => _move(-1),
                    icon: const Icon(Icons.chevron_left),
                  ),
                  Expanded(
                    child: Text(
                      period,
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        fontSize: 17,
                        fontWeight: FontWeight.bold,
                        color: colors.ink,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'الفترة التالية',
                    onPressed: _isCurrent ? null : () => _move(1),
                    icon: const Icon(Icons.chevron_right),
                  ),
                ],
              ),
              const SizedBox(height: 6),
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
              ] else if (payroll == null)
                const LinearProgressIndicator()
              else ...[
                _card(key: const ValueKey('payroll-total'), [
                  _row(
                    'مجموع الرواتب المتوقعة',
                    '${payroll.totalPay} ILS',
                    color: colors.success,
                    bold: true,
                  ),
                  _row('منها معتمد', '${payroll.approvedPay} ILS'),
                  _row('بانتظار الاعتماد', '${payroll.pendingPay} ILS'),
                ]),
                if (payroll.employees.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(20),
                    child: Text(
                      'لا يوجد موظفون في هذا الفرع.',
                      textAlign: TextAlign.center,
                    ),
                  ),
                for (final employee in payroll.employees) _employee(employee),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
