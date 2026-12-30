import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'customer_picker.dart';
import 'services/customer_service.dart';
import 'services/exchange_service.dart' show formatDecimal, parseDecimal;
import 'services/pending_operation_store.dart';
import 'services/voucher_service.dart';
import 'session_context.dart';
import 'unconfirmed_payment_card.dart';

/// Takes cash from a customer into the own cashbox, or pays it out.
///
/// The balance decides the purpose: whoever owes settles before depositing, and
/// whoever has credit withdraws it before borrowing. The server checks it again.
class CustomerVoucherScreen extends StatefulWidget {
  const CustomerVoucherScreen({
    super.key,
    required this.isReceipt,
    this.service,
    this.customerService,
  });

  final bool isReceipt;
  final VoucherService? service;
  final CustomerService? customerService;

  @override
  State<CustomerVoucherScreen> createState() => _CustomerVoucherScreenState();
}

class _CustomerVoucherScreenState extends State<CustomerVoucherScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _description = TextEditingController();
  ExpenseOptions? _options;
  CustomerModel? _customer;
  CustomerAccount? _account;
  String? _error;
  int? _currencyId;
  bool _saving = false;
  int _request = 0;
  PendingOperation? _unconfirmed;
  bool _pendingUnreadable = false;

  /// What the own cashbox holds in the chosen currency.
  ExpenseBalance? get _cash => _options?.balances
      .where((balance) => balance.currencyId == _currencyId)
      .firstOrNull;

  /// What the customer has or owes in the chosen currency.
  CustomerBalance? get _balance => _account?.balances
      .where((balance) => balance.currency == _cash?.currency)
      .firstOrNull;

  String get _purpose {
    final balance = _balance!;
    if (widget.isReceipt) {
      return balance.isDebt ? 'receivable_settlement' : 'customer_deposit';
    }
    return balance.isDebt || balance.isZero
        ? 'credit_advance'
        : 'customer_withdrawal';
  }

  @override
  void initState() {
    super.initState();
    _load();
    _loadUnconfirmed();
  }

  @override
  void dispose() {
    _amount.dispose();
    _description.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final request = ++_request, customer = _customer;
    ExpenseOptions? options;
    CustomerAccount? account;
    String? failure;
    try {
      options = await _service.options();
      if (customer != null) {
        account = await _service.customerAccount(customer.customerId);
      }
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      _options = options ?? _options;
      // No older balance stays on screen.
      _account = account;
      _error = failure;
    });
  }

  Future<void> _loadUnconfirmed() async {
    PendingOperation? found;
    var unreadable = false;
    try {
      found = await _service.unconfirmed();
    } catch (_) {
      unreadable = true;
    }
    if (!mounted) return;
    setState(() {
      _unconfirmed = found;
      _pendingUnreadable = unreadable;
    });
  }

  Future<void> _pickCustomer() async {
    final picked = await showDialog<CustomerModel>(
      context: context,
      builder: (_) =>
          CustomerPicker(service: widget.customerService ?? CustomerService()),
    );
    if (picked == null || !mounted) return;
    setState(() {
      _customer = picked;
      _account = null;
    });
    await _load();
  }

  static String _name(CustomerModel customer) =>
      customer.fullNameAr ?? customer.fullNameEn ?? '#${customer.customerId}';

  void _show(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  String? _checkAmount(String? text) {
    final amount = parseDecimal(text ?? '', 2);
    if (amount == null) return 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين';
    final cash = _cash, balance = _balance;
    if (cash == null || balance == null) return null;
    final limit = parseDecimal(balance.amount, 2) ?? BigInt.zero;
    switch (_purpose) {
      case 'receivable_settlement' when amount > limit:
        return 'أكبر من دين الزبون. سدّد الدين أولاً، ثم سجّل الباقي إيداعاً';
      case 'customer_withdrawal' when amount > limit:
        return 'أكبر من رصيد الزبون';
      case 'credit_advance' when !FinExSession.isManager:
        return 'لا رصيد للزبون، والسلفة يسجلها مدير الفرع فقط';
    }
    if (!widget.isReceipt &&
        amount > (parseDecimal(cash.amount, 2) ?? BigInt.zero)) {
      return 'رصيد صندوقك غير كافٍ';
    }
    return null;
  }

  Future<void> _submit() async {
    if (_saving) return;
    final customer = _customer;
    if (customer == null) {
      _show('اختر الزبون أولاً.');
      return;
    }
    if (!_form.currentState!.validate() || _balance == null) return;
    final cash = _cash!, purpose = _purpose;
    final amount = formatDecimal(parseDecimal(_amount.text, 2)!, 2);
    final description = _description.text.trim();
    final summary =
        '${customerPurposes[purpose]}\n'
        '${_name(customer)}: $amount ${cash.currency}';
    setState(() => _saving = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(widget.isReceipt ? 'تأكيد القبض' : 'تأكيد الصرف'),
        content: Text(
          '$summary\n\n${widget.isReceipt ? 'تستلم المبلغ نقداً ويُضاف إلى صندوقك.' : 'تسلّم المبلغ نقداً ويُخصم من صندوقك.'}',
        ),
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
    await _settle(
      () => _service.postCustomerVoucher({
        'customer_id': customer.customerId,
        'purpose': purpose,
        'currency_id': cash.currencyId,
        'amount': amount,
        'description': description.isEmpty ? null : description,
      }, summary: summary),
    );
  }

  Future<void> _settle(Future<Voucher> Function() send) async {
    setState(() => _saving = true);
    Voucher? voucher;
    String? problem;
    try {
      voucher = await send();
    } on TransferException catch (error) {
      problem = error.message;
    }
    await _loadUnconfirmed();
    await _load();
    if (!mounted) return;
    setState(() {
      _saving = false;
      if (voucher != null) {
        _amount.clear();
        _description.clear();
      }
    });
    _show(voucher == null ? problem! : 'تم الترحيل. رقم السند #${voucher.id}');
  }

  Future<void> _dismissRefused(PendingOperation operation) async {
    await _service.dismissRefused(operation);
    await _loadUnconfirmed();
  }

  InputDecoration _decoration(String label, {String? helper}) =>
      InputDecoration(
        labelText: label,
        helperText: helper,
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: context.colors.field,
      );

  List<Widget> _fields(ExpenseOptions options) {
    final cash = _cash, balance = _balance, customer = _customer;
    return [
      Card(
        color: context.colors.surface,
        child: ListTile(
          leading: Icon(Icons.person_search, color: context.colors.ink),
          title: Text(customer == null ? 'اختيار الزبون' : _name(customer)),
          subtitle: customer?.phone == null ? null : Text(customer!.phone!),
          trailing: const Icon(Icons.edit_outlined),
          onTap: _saving ? null : _pickCustomer,
        ),
      ),
      const SizedBox(height: 12),
      DropdownButtonFormField<int>(
        initialValue: _currencyId,
        isExpanded: true,
        decoration: _decoration(
          'العملة',
          helper: cash == null
              ? null
              : 'المتاح في صندوقك: ${cash.amount} ${cash.currency}',
        ),
        items: [
          for (final item in options.balances)
            DropdownMenuItem(
              value: item.currencyId,
              enabled: item.enabled,
              child: Text(
                item.enabled
                    ? item.currency
                    : '${item.currency} — لا يوجد سعر تقييم رسمي',
              ),
            ),
        ],
        onChanged: _saving
            ? null
            : (value) => setState(() => _currencyId = value),
        validator: (value) => value == null ? 'اختر العملة' : null,
      ),
      if (balance != null)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Text(
            'حساب الزبون: ${balance.label}\n'
            'العملية: ${customerPurposes[_purpose]}',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
        )
      else
        const SizedBox(height: 12),
      TextFormField(
        controller: _amount,
        enabled: !_saving,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
        decoration: _decoration('المبلغ').copyWith(errorMaxLines: 3),
        validator: _checkAmount,
      ),
      const SizedBox(height: 12),
      TextFormField(
        controller: _description,
        enabled: !_saving,
        maxLength: 500,
        maxLines: 2,
        decoration: _decoration('البيان / الملاحظات (اختياري)'),
      ),
      const SizedBox(height: 12),
      ElevatedButton.icon(
        onPressed: _saving || _unconfirmed != null || _pendingUnreadable
            ? null
            : _submit,
        icon: Icon(widget.isReceipt ? Icons.call_received : Icons.call_made),
        label: Text(
          _saving
              ? 'جاري الترحيل...'
              : widget.isReceipt
              ? 'قبض من الزبون'
              : 'صرف للزبون',
        ),
        style: ElevatedButton.styleFrom(
          backgroundColor: AppColors.gold,
          foregroundColor: AppColors.onGold,
          padding: const EdgeInsets.all(14),
        ),
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final options = _options;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: Text(widget.isReceipt ? 'سند قبض من زبون' : 'سند صرف لزبون'),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: Form(
          key: _form,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (_unconfirmed != null || _pendingUnreadable)
                UnconfirmedPaymentCard(
                  operation: _unconfirmed,
                  onRetry: _saving
                      ? null
                      : (operation) => _settle(() => _service.retry(operation)),
                  onDismiss: _dismissRefused,
                ),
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
              ] else if (options == null ||
                  _customer != null && _account == null)
                const LinearProgressIndicator(),
              if (options != null) ..._fields(options),
            ],
          ),
        ),
      ),
    );
  }
}
