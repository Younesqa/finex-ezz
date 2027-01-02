import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'customer_picker.dart';
import 'hebron_time.dart';
import 'services/customer_service.dart';
import 'services/voucher_service.dart';

/// What a customer has or owes in each currency, and the vouchers behind it.
class CustomerAccountScreen extends StatefulWidget {
  const CustomerAccountScreen({super.key, this.service, this.customerService});

  final VoucherService? service;
  final CustomerService? customerService;

  @override
  State<CustomerAccountScreen> createState() => _CustomerAccountScreenState();
}

class _CustomerAccountScreenState extends State<CustomerAccountScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  CustomerModel? _customer;
  String? _currency;
  DateTime? _from, _to;
  List<CustomerBalance>? _balances;
  List<CustomerAccountEntry> _entries = [];
  bool _loading = false, _more = false;
  String? _error;
  int _request = 0;

  Future<void> _load({bool next = false}) async {
    final customer = _customer;
    if (customer == null) return;
    final request = ++_request, to = _to;
    setState(() {
      if (!next) {
        _balances = null;
        _entries = [];
      }
      _more = false;
      _error = null;
      _loading = true;
    });
    CustomerAccount? account;
    String? failure;
    try {
      account = await _service.customerAccount(
        customer.customerId,
        currency: _currency,
        from: _from,
        // The chosen day counts to its end.
        to: to == null ? null : DateTime(to.year, to.month, to.day + 1),
        skip: _entries.length,
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      if (account != null) {
        _balances = account.balances;
        final known = {for (final entry in _entries) entry.id};
        _entries = [
          ..._entries,
          ...account.entries.where((entry) => !known.contains(entry.id)),
        ];
        _more = account.entries.length == VoucherService.pageSize;
      }
      _error = failure;
      _loading = false;
    });
  }

  Future<void> _pickCustomer() async {
    final picked = await showDialog<CustomerModel>(
      context: context,
      builder: (_) =>
          CustomerPicker(
            service: widget.customerService ?? CustomerService(),
            includeInactive: true,
          ),
    );
    if (picked == null || !mounted) return;
    _customer = picked;
    await _load();
  }

  Future<void> _chooseDate(bool start) async {
    final date = await showDatePicker(
      context: context,
      initialDate: (start ? _from : _to) ?? DateTime.now(),
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (date == null || !mounted) return;
    setState(() => start ? _from = date : _to = date);
    await _load();
  }

  Widget _dateButton(String label, DateTime? date, bool start) => Expanded(
    child: OutlinedButton.icon(
      onPressed: () => _chooseDate(start),
      icon: const Icon(Icons.calendar_today_outlined, size: 17),
      label: Text(date == null ? label : '$label ${formatDate(date)}'),
    ),
  );

  Widget _balanceCard(List<CustomerBalance> balances) => Card(
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'الرصيد الآن',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const Divider(),
          for (final balance in balances)
            Text(
              balance.isZero ? '0.00 ${balance.currency}' : balance.label,
              style: TextStyle(
                height: 1.7,
                color: balance.isZero
                    ? context.colors.muted
                    : balance.isDebt
                    ? context.colors.danger
                    : context.colors.success,
              ),
            ),
        ],
      ),
    ),
  );

  Widget _entryCard(CustomerAccountEntry entry) {
    final colors = context.colors;
    return Card(
      color: colors.surface,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    customerEntries[entry.purpose] ?? entry.purpose,
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: colors.ink,
                    ),
                  ),
                ),
                Text('#${entry.id}', style: TextStyle(color: colors.muted)),
              ],
            ),
            Text(
              // An opening balance moves no cash.
              // Nor does an entry between two customers.
              entry.purpose.startsWith('opening_') ||
                      entry.purpose.startsWith('transfer_')
                  ? '${entry.isDeposit ? 'له' : 'عليه'}: ${entry.amount}'
                  : '${entry.isDeposit ? 'قبض' : 'صرف'}: ${entry.amount}',
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: entry.isDeposit ? colors.success : colors.danger,
              ),
            ),
            Text(
              'الرصيد بعدها: ${entry.after.label}',
              style: TextStyle(color: colors.ink),
            ),
            if (entry.description != null)
              Text(entry.description!, style: TextStyle(color: colors.ink)),
            Text(
              '${formatHebronDateTime(entry.createdAt)} — '
              '${entry.performedBy}',
              style: TextStyle(fontSize: 12, color: colors.muted),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final customer = _customer, balances = _balances;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: const Text('كشف حساب زبون'),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Card(
                color: context.colors.surface,
                child: ListTile(
                  leading: Icon(Icons.person_search, color: context.colors.ink),
                  title: Text(
                    customer == null
                        ? 'اختيار الزبون'
                        : customer.fullNameAr ??
                              customer.fullNameEn ??
                              '#${customer.customerId}',
                  ),
                  trailing: const Icon(Icons.edit_outlined),
                  onTap: _pickCustomer,
                ),
              ),
              Text(
                'سندات القبض والصرف والقيد والأرصدة الافتتاحية فقط. الحوالات والصرافة لا تغيّر رصيد '
                'الزبون، وتظهر في «كشف تعاملات الزبون» من قائمة الزبائن.',
                style: TextStyle(fontSize: 12, color: context.colors.muted),
              ),
              if (customer != null) ...[
                const SizedBox(height: 10),
                DropdownButtonFormField<String?>(
                  initialValue: _currency,
                  isExpanded: true,
                  decoration: InputDecoration(
                    labelText: 'العملة',
                    border: const OutlineInputBorder(),
                    filled: true,
                    fillColor: context.colors.field,
                  ),
                  items: [
                    const DropdownMenuItem(child: Text('كل العملات')),
                    for (final code in ['USD', 'ILS', 'JOD', 'EUR'])
                      DropdownMenuItem(value: code, child: Text(code)),
                  ],
                  onChanged: (value) {
                    _currency = value;
                    _load();
                  },
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    _dateButton('من', _from, true),
                    const SizedBox(width: 8),
                    _dateButton('إلى', _to, false),
                    if (_from != null || _to != null)
                      IconButton(
                        tooltip: 'كل التواريخ',
                        onPressed: () {
                          _from = _to = null;
                          _load();
                        },
                        icon: const Icon(Icons.clear),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
              ],
              if (balances != null) _balanceCard(balances),
              for (final entry in _entries) _entryCard(entry),
              if (_loading) const LinearProgressIndicator(),
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
                TextButton.icon(
                  onPressed: () => _load(next: true),
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ],
              if (balances != null &&
                  !_loading &&
                  _error == null &&
                  _entries.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    'لا توجد سندات لهذا الزبون بهذه الشروط.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: context.colors.muted),
                  ),
                ),
              if (_more)
                TextButton(
                  onPressed: () => _load(next: true),
                  child: const Text('عرض المزيد'),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
