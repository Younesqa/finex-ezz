import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'customer_picker.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/cashbox_service.dart';
import 'services/customer_service.dart';
import 'services/exchange_service.dart' show formatDecimal, parseDecimal;
import 'services/voucher_service.dart';

enum _Target { cashbox, customer }

/// A manager records what the cashboxes and the customers of the branch had before
/// the system, once each, and voids what was wrong.
class OpeningBalancesScreen extends StatefulWidget {
  const OpeningBalancesScreen({
    super.key,
    this.service,
    this.customerService,
    this.cashboxService,
  });

  final VoucherService? service;
  final CustomerService? customerService;
  final CashboxService? cashboxService;

  @override
  State<OpeningBalancesScreen> createState() => _OpeningBalancesScreenState();
}

class _OpeningBalancesScreenState extends State<OpeningBalancesScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  late final CashboxService _cashboxes =
      widget.cashboxService ?? CashboxService();
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _description = TextEditingController();

  _Target _target = _Target.cashbox;
  List<EmployeeCashbox>? _employees;
  List<ExpenseBalance>? _currencies;
  int? _employeeId;
  CustomerModel? _customer;
  String? _currency;
  bool _owes = false;

  List<OpeningBalance> _openings = [];
  bool _loading = true, _more = false, _saving = false;
  String? _error;
  int _request = 0;

  EmployeeCashbox? get _employee =>
      _employees?.where((item) => item.userId == _employeeId).firstOrNull;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _amount.dispose();
    _description.dispose();
    super.dispose();
  }

  Future<void> _load({bool next = false}) async {
    final request = ++_request;
    setState(() {
      if (!next) _openings = [];
      _more = false;
      _error = null;
      _loading = true;
    });
    List<EmployeeCashbox>? employees;
    List<ExpenseBalance>? currencies;
    List<OpeningBalance>? page;
    String? failure;
    try {
      page = await _service.openingBalances(skip: _openings.length);
      employees = await _cashboxes.getEmployees();
      currencies = (await _service.options()).balances;
    } on TransferException catch (error) {
      failure = error.message;
    } on CashboxException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      _employees = employees ?? _employees;
      _currencies = currencies ?? _currencies;
      if (page != null) {
        final known = {for (final opening in _openings) opening.id};
        _openings = [
          ..._openings,
          ...page.where((opening) => !known.contains(opening.id)),
        ];
        _more = page.length == VoucherService.pageSize;
      }
      _error = failure;
      _loading = false;
    });
  }

  void _show(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  Future<void> _pickCustomer() async {
    final picked = await showDialog<CustomerModel>(
      context: context,
      builder: (_) =>
          CustomerPicker(service: widget.customerService ?? CustomerService()),
    );
    if (picked != null && mounted) setState(() => _customer = picked);
  }

  static String _name(CustomerModel customer) =>
      customer.fullNameAr ?? customer.fullNameEn ?? '#${customer.customerId}';

  Future<void> _submit() async {
    if (_saving) return;
    final customer = _customer, isCashbox = _target == _Target.cashbox;
    if (!isCashbox && customer == null) {
      _show('اختر الزبون أولاً.');
      return;
    }
    if (!_form.currentState!.validate()) return;
    final amount = formatDecimal(parseDecimal(_amount.text, 2)!, 2);
    final description = _description.text.trim();
    final summary = isCashbox
        ? 'صندوق ${_employee!.fullName}: $amount $_currency\n\n'
              'يُضاف المبلغ إلى رصيد الصندوق الحالي، وهو '
              '${_employee!.balances[_currency]} $_currency. لا تسجّله إن كان '
              'النقد مسجلاً من قبل كرأس مال.'
        : 'الزبون ${_name(customer!)}: ${_owes ? 'عليه' : 'له'} '
              '$amount $_currency\n\nلا يتحرك أي نقد في الصناديق.';
    setState(() => _saving = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد الرصيد الافتتاحي'),
        content: Text(summary),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تأكيد وترحيل'),
          ),
        ],
      ),
    );
    if (!mounted) return;
    if (confirmed != true) {
      setState(() => _saving = false);
      return;
    }
    await _change(() async {
      final opening = await _service.postOpeningBalance({
        if (isCashbox)
          'cashbox_id': _employee!.cashboxIds[_currency]
        else ...{
          'customer_id': customer!.customerId,
          'currency_id': _currencies!
              .firstWhere((item) => item.currency == _currency)
              .currencyId,
        },
        'amount': isCashbox || !_owes ? amount : '-$amount',
        'description': description.isEmpty ? null : description,
      });
      _amount.clear();
      _description.clear();
      return 'سُجّل الرصيد الافتتاحي. رقم القيد #${opening.id}';
    });
  }

  Future<void> _void(OpeningBalance opening) async {
    final reason = await askPayoutReason(
      context,
      title: 'إلغاء الرصيد الافتتاحي #${opening.id}',
      message:
          '${opening.title}: ${opening.amountText}\n'
          'يُسجَّل قيد عكسي، ويمكنك بعدها تسجيل الرصيد الصحيح.',
      confirmLabel: 'إلغاء الرصيد',
    );
    if (reason == null || !mounted) return;
    await _change(() async {
      await _service.voidOpeningBalance(opening.id, reason);
      return 'أُلغي الرصيد الافتتاحي #${opening.id}.';
    });
  }

  Future<void> _change(Future<String> Function() send) async {
    setState(() => _saving = true);
    String message;
    try {
      message = await send();
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    _show(message);
    // Even after an error: the answer may have been lost on its way.
    await _load();
    if (mounted) setState(() => _saving = false);
  }

  InputDecoration _decoration(String label, {String? helper}) =>
      InputDecoration(
        labelText: label,
        helperText: helper,
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: context.colors.field,
      );

  List<Widget> _cashboxFields(List<EmployeeCashbox> employees) {
    final employee = _employee;
    return [
      DropdownButtonFormField<int>(
        key: const ValueKey('opening-employee'),
        initialValue: _employeeId,
        isExpanded: true,
        decoration: _decoration('صندوق الموظف'),
        items: [
          for (final item in employees.where((item) => item.isActive))
            DropdownMenuItem(value: item.userId, child: Text(item.fullName)),
        ],
        onChanged: _saving
            ? null
            : (value) => setState(() => _employeeId = value),
        autovalidateMode: AutovalidateMode.onUserInteraction,
        validator: (value) => value == null ? 'اختر الموظف' : null,
      ),
      const SizedBox(height: 12),
      _currencyField(
        {
          for (final (code, _) in cashboxCurrencies)
            code:
                employee == null || !employee.disabledCurrencies.contains(code),
        },
        helper: employee == null || _currency == null
            ? null
            : 'في الصندوق الآن: ${employee.balances[_currency]} $_currency',
      ),
    ];
  }

  List<Widget> _customerFields(List<ExpenseBalance> currencies) {
    final customer = _customer;
    return [
      Card(
        color: context.colors.surface,
        child: ListTile(
          leading: Icon(Icons.person_search, color: context.colors.ink),
          title: Text(customer == null ? 'اختيار الزبون' : _name(customer)),
          trailing: const Icon(Icons.edit_outlined),
          onTap: _saving ? null : _pickCustomer,
        ),
      ),
      const SizedBox(height: 12),
      _currencyField({
        for (final item in currencies) item.currency: item.enabled,
      }),
      const SizedBox(height: 12),
      SegmentedButton<bool>(
        segments: const [
          ButtonSegment(value: false, label: Text('له عندنا')),
          ButtonSegment(value: true, label: Text('عليه لنا')),
        ],
        selected: {_owes},
        onSelectionChanged: _saving
            ? null
            : (value) => setState(() => _owes = value.single),
      ),
    ];
  }

  Widget _currencyField(Map<String, bool> currencies, {String? helper}) =>
      DropdownButtonFormField<String>(
        key: ValueKey('opening-currency-${_target.name}'),
        initialValue: currencies.containsKey(_currency) ? _currency : null,
        isExpanded: true,
        decoration: _decoration('العملة', helper: helper),
        items: [
          for (final MapEntry(key: code, value: enabled) in currencies.entries)
            DropdownMenuItem(
              value: code,
              enabled: enabled,
              child: Text(enabled ? code : '$code — لا يوجد سعر تقييم رسمي'),
            ),
        ],
        onChanged: _saving
            ? null
            : (value) => setState(() => _currency = value),
        autovalidateMode: AutovalidateMode.onUserInteraction,
        validator: (value) => value == null ? 'اختر العملة' : null,
      );

  Widget _card(OpeningBalance opening) {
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
                    opening.title,
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: colors.ink,
                    ),
                  ),
                ),
                Text('#${opening.id}', style: TextStyle(color: colors.muted)),
              ],
            ),
            Text(
              opening.amountText,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: opening.balance.isDebt ? colors.danger : colors.success,
              ),
            ),
            if (opening.description != null)
              Text(opening.description!, style: TextStyle(color: colors.ink)),
            Text(
              '${formatHebronDateTime(opening.createdAt)} — '
              '${opening.performedBy}',
              style: TextStyle(fontSize: 12, color: colors.muted),
            ),
            if (opening.voidReason != null)
              Text(
                'ملغى — ${opening.voidReason}',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: colors.warning,
                ),
              )
            else
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: TextButton.icon(
                  onPressed: _saving ? null : () => _void(opening),
                  icon: const Icon(Icons.undo),
                  label: const Text('إلغاء الرصيد'),
                  style: TextButton.styleFrom(foregroundColor: colors.danger),
                ),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final employees = _employees, currencies = _currencies;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: const Text('الأرصدة الافتتاحية'),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                'ما كان موجوداً قبل استخدام النظام. يُسجَّل مرة واحدة لكل '
                'صندوق أو زبون بكل عملة.',
                style: TextStyle(color: context.colors.muted),
              ),
              const SizedBox(height: 12),
              if (employees != null && currencies != null)
                Form(
                  key: _form,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      SegmentedButton<_Target>(
                        segments: const [
                          ButtonSegment(
                            value: _Target.cashbox,
                            label: Text('نقد في صندوق'),
                          ),
                          ButtonSegment(
                            value: _Target.customer,
                            label: Text('حساب زبون'),
                          ),
                        ],
                        selected: {_target},
                        onSelectionChanged: _saving
                            ? null
                            : (value) => setState(() => _target = value.single),
                      ),
                      const SizedBox(height: 12),
                      ...(_target == _Target.cashbox
                          ? _cashboxFields(employees)
                          : _customerFields(currencies)),
                      const SizedBox(height: 12),
                      TextFormField(
                        controller: _amount,
                        enabled: !_saving,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                        inputFormatters: [
                          FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                        ],
                        decoration: _decoration('المبلغ'),
                        validator: (text) => parseDecimal(text ?? '', 2) == null
                            ? 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين'
                            : null,
                      ),
                      const SizedBox(height: 12),
                      TextFormField(
                        controller: _description,
                        enabled: !_saving,
                        maxLength: 500,
                        maxLines: 2,
                        decoration: _decoration('البيان (اختياري)'),
                      ),
                      const SizedBox(height: 12),
                      ElevatedButton.icon(
                        onPressed: _saving ? null : _submit,
                        icon: const Icon(Icons.lock_open_outlined),
                        label: Text(
                          _saving ? 'جاري التسجيل...' : 'تسجيل الرصيد',
                        ),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: AppColors.gold,
                          foregroundColor: AppColors.onGold,
                          padding: const EdgeInsets.all(14),
                        ),
                      ),
                      const SizedBox(height: 16),
                    ],
                  ),
                ),
              for (final opening in _openings) _card(opening),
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
              if (!_loading && _error == null && _openings.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    'لم يُسجَّل أي رصيد افتتاحي في فرعك.',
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
