import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'audit_logs_screen.dart';
import 'cash_archive_screen.dart';
import 'cashboxes_screen.dart';
import 'directory_report_screen.dart';
import 'financial_statement_screen.dart';
import 'services/exchange_service.dart';
import 'services/financial_report_service.dart';
import 'session_context.dart';
import 'transfers_archive_screen.dart';

/// Every report opens the screen that reads it from the server. A report the
/// server does not offer yet is listed as such and cannot be opened.
class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key, this.exchangeService, this.financialService});

  final ExchangeService? exchangeService;
  final FinancialReportService? financialService;

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  String? _expanded;

  Widget _exchanges(String title, {bool? quick}) => ExchangeReportScreen(
    title: title,
    quick: quick,
    service: widget.exchangeService,
  );

  List<_ReportGroup> get _groups => [
    // GET /transfers: issue_transfers or payout_transfers.
    if (FinExSession.hasPermission('issue_transfers') ||
        FinExSession.hasPermission('payout_transfers'))
      _ReportGroup('الحوالات', Icons.swap_horiz, [
        _Report('أرشيف الحوالات', () => const TransfersArchiveScreen()),
      ]),
    _ReportGroup('حركات الصرافة', Icons.currency_exchange, [
      _Report('سجل البيع والشراء', () => _exchanges('سجل البيع والشراء')),
      _Report(
        'العمليات السريعة',
        () => _exchanges('العمليات السريعة', quick: true),
      ),
      _Report(
        'العمليات النقدية',
        () => _exchanges('العمليات النقدية', quick: false),
      ),
    ]),
    // The statements of the own branch: view_financial_reports, like this list.
    _ReportGroup('التقارير المالية', Icons.account_balance_outlined, [
      _Report(
        'قائمة المركز المالي',
        () => FinancialStatementScreen.balanceSheet(
          service: widget.financialService,
        ),
      ),
      _Report(
        'قائمة الدخل',
        () => FinancialStatementScreen.income(service: widget.financialService),
      ),
      if (FinExSession.isManager)
        _Report('أرصدة الصناديق حسب العملة', () => const CashboxesScreen()),
    ]),
    if (FinExSession.isManager) ...[
      _ReportGroup('الموظفون والفروع', Icons.groups_outlined, [
        _Report(
          'أسماء الموظفين',
          () => const DirectoryReportScreen.employees(),
        ),
        _Report(
          'عناوين المراكز والفروع',
          () => const DirectoryReportScreen.branches(),
        ),
        const _Report('حركات الموظفين'),
      ]),
      _ReportGroup('الأرشيف والرقابة', Icons.fact_check_outlined, [
        _Report('سجل التدقيق', () => const AuditLogsScreen()),
        _Report(
          'أرشيف جميع الحركات المالية',
          () => const CashArchiveScreen(),
        ),
      ]),
    ],
  ];

  Widget _reportTile(_Report report) {
    final open = report.open;
    return ListTile(
      contentPadding: const EdgeInsetsDirectional.only(start: 50, end: 18),
      enabled: open != null,
      title: Text(report.name),
      subtitle: open == null ? const Text('قيد التطوير') : null,
      trailing: open == null ? null : const Icon(Icons.chevron_left),
      onTap: open == null
          ? null
          : () => Navigator.push(
              context,
              MaterialPageRoute<void>(builder: (_) => open()),
            ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('التقارير'),
      centerTitle: true,
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
    ),
    body: !FinExSession.hasPermission('view_financial_reports')
        ? const Center(child: Text('لا تملك صلاحية عرض التقارير'))
        : ListView(
            padding: const EdgeInsets.all(16),
            children: [
              for (final group in _groups)
                Card(
                  margin: const EdgeInsets.only(bottom: 10),
                  clipBehavior: Clip.antiAlias,
                  child: Column(
                    children: [
                      ListTile(
                        leading: Icon(group.icon, color: context.colors.ink),
                        title: Text(
                          group.name,
                          style: const TextStyle(fontWeight: FontWeight.bold),
                        ),
                        trailing: Icon(
                          _expanded == group.name
                              ? Icons.keyboard_arrow_up
                              : Icons.keyboard_arrow_down,
                        ),
                        onTap: () => setState(
                          () => _expanded = _expanded == group.name
                              ? null
                              : group.name,
                        ),
                      ),
                      if (_expanded == group.name)
                        ...group.reports.map(_reportTile),
                    ],
                  ),
                ),
            ],
          ),
  );
}

class _ReportGroup {
  const _ReportGroup(this.name, this.icon, this.reports);

  final String name;
  final IconData icon;
  final List<_Report> reports;
}

class _Report {
  const _Report(this.name, [this.open]);

  final String name;

  /// Null while the server has no such report.
  final Widget Function()? open;
}

/// The newest exchanges the server shows this user, for reading only.
class ExchangeReportScreen extends StatefulWidget {
  const ExchangeReportScreen({
    super.key,
    required this.title,
    this.quick,
    this.service,
  });

  /// As many as [ExchangeService.list] asks the server for.
  static const listLimit = 100;

  final String title;

  /// Only quick (true) or only cash (false) operations; null shows both.
  final bool? quick;
  final ExchangeService? service;

  @override
  State<ExchangeReportScreen> createState() => _ExchangeReportScreenState();
}

class _ExchangeReportScreenState extends State<ExchangeReportScreen> {
  late final ExchangeService _service = widget.service ?? ExchangeService();
  List<ExchangeRecord>? _records;
  String? _error;

  /// Only purchases (true) or only sales (false); null shows both.
  bool? _buy;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    List<ExchangeRecord>? records;
    String? failure;
    try {
      records = await _service.list();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    // After a failure no older list stays on screen as if it were current.
    setState(() {
      _records = records;
      _error = failure;
    });
  }

  Widget _choice(String label, bool? value) => ChoiceChip(
    label: Text(label),
    selected: _buy == value,
    selectedColor: context.colors.selected,
    onSelected: (_) => setState(() => _buy = value),
  );

  Widget _card(ExchangeRecord record) {
    final time = record.createdAt;
    String two(int value) => value.toString().padLeft(2, '0');
    return Card(
      child: ListTile(
        title: Text(
          '#${record.id} • ${record.isBuy ? 'شراء' : 'بيع'} '
          '${record.isQuick ? 'سريع' : 'نقدي'} • ${record.statusLabel}',
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        subtitle: Text(
          [
            'الشركة تستلم: ${record.received}',
            'الشركة تدفع: ${record.paid}',
            'سعر الصرف: ${record.rate}',
            if (record.customerName != null) 'الزبون: ${record.customerName}',
            'الموظف: ${record.employeeName}',
            '${time.year}-${two(time.month)}-${two(time.day)} '
                '${two(time.hour)}:${two(time.minute)}',
          ].join('\n'),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final records = _records;
    final shown = [
      for (final record in records ?? const <ExchangeRecord>[])
        if ((widget.quick == null || record.isQuick == widget.quick) &&
            (_buy == null || record.isBuy == _buy))
          record,
    ];
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.title),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Wrap(
                spacing: 8,
                children: [
                  _choice('الكل', null),
                  _choice('شراء', true),
                  _choice('بيع', false),
                ],
              ),
              const SizedBox(height: 12),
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
              ] else if (records == null)
                const LinearProgressIndicator()
              else ...[
                if (records.length >= ExchangeReportScreen.listLimit)
                  Text(
                    'يبحث هذا التقرير في أحدث ${ExchangeReportScreen.listLimit} '
                    'عملية صرافة فقط، وقد توجد عمليات أقدم.',
                    style: TextStyle(fontSize: 12, color: context.colors.muted),
                  ),
                if (shown.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(28),
                    child: Text(
                      'لا توجد عمليات مطابقة.',
                      textAlign: TextAlign.center,
                    ),
                  ),
                for (final record in shown) _card(record),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
