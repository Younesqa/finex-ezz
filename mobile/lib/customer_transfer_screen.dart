import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'customer_picker.dart';
import 'services/customer_service.dart';
import 'services/exchange_service.dart' show formatDecimal, parseDecimal;
import 'services/pending_operation_store.dart';
import 'services/voucher_service.dart';
import 'unconfirmed_payment_card.dart';

/// One side of the entry: the customer, and the account once it is loaded.
class _Party {
  CustomerModel? customer;
  CustomerAccount? account;

  String get name =>
      customer?.fullNameAr ??
      customer?.fullNameEn ??
      '#${customer?.customerId}';

  CustomerBalance? balance(int? currencyId) => account?.balances
      .where((balance) => balance.currencyId == currencyId)
      .firstOrNull;
}

/// A manager moves an amount from the account of a customer to another one.
///
/// No cash moves. The server checks the balance again.
class CustomerTransferScreen extends StatefulWidget {
  const CustomerTransferScreen({super.key, this.service, this.customerService});

  final VoucherService? service;
  final CustomerService? customerService;

  @override
  State<CustomerTransferScreen> createState() => _CustomerTransferScreenState();
}

class _CustomerTransferScreenState extends State<CustomerTransferScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _description = TextEditingController();
  final _from = _Party(), _to = _Party();
  int? _currencyId;
  String? _error;
  bool _saving = false, _loading = false;
  int _request = 0;
  PendingOperation? _unconfirmed;
  bool _pendingUnreadable = false;

  /// What the giving customer has; nobody gives more than that.
  List<CustomerBalance> get _available => [
    for (final balance in _from.account?.balances ?? <CustomerBalance>[])
      if (!balance.isDebt && !balance.isZero) balance,
  ];

  @override
  void initState() {
    super.initState();
    _loadUnconfirmed();
  }

  @override
  void dispose() {
    _amount.dispose();
    _description.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      // No older balance stays on screen.
      _from.account = _to.account = null;
      _error = null;
      _loading = true;
    });
    final accounts = <_Party, CustomerAccount>{};
    String? failure;
    try {
      for (final party in [_from, _to]) {
        final customer = party.customer;
        if (customer == null) continue;
        accounts[party] = await _service.customerAccount(customer.customerId);
      }
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      _loading = false;
      _error = failure;
      if (failure != null) return;
      accounts.forEach((party, account) => party.account = account);
      final available = _available;
      if (!available.any((balance) => balance.currencyId == _currencyId)) {
        _currencyId = available.length == 1
            ? available.single.currencyId
            : null;
      }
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

  Future<void> _pick(_Party party) async {
    final picked = await showDialog<CustomerModel>(
      context: context,
      builder: (_) =>
          CustomerPicker(service: widget.customerService ?? CustomerService()),
    );
    if (picked == null || !mounted) return;
    final other = identical(party, _from) ? _to : _from;
    if (other.customer?.customerId == picked.customerId) {
      _show('اختر زبونين مختلفين.');
      return;
    }
    party.customer = picked;
    await _load();
  }

  void _show(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  static BigInt _signed(CustomerBalance balance) {
    final size = parseDecimal(balance.amount, 2) ?? BigInt.zero;
    return balance.isDebt ? -size : size;
  }

  static String _label(BigInt balance, String currency) =>
      balance == BigInt.zero
      ? 'لا رصيد ولا دين'
      : '${balance.isNegative ? 'عليه' : 'له'} '
            '${formatDecimal(balance.abs(), 2)} $currency';

  String? _checkAmount(String? text) {
    final amount = parseDecimal(text ?? '', 2);
    if (amount == null) return 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين';
    final balance = _from.balance(_currencyId);
    return balance != null && amount > _signed(balance)
        ? 'أكبر من رصيد ${_from.name}'
        : null;
  }

  Future<void> _submit() async {
    if (_saving) return;
    if (_from.customer == null || _to.customer == null) {
      _show('اختر الزبونين أولاً.');
      return;
    }
    if (!_form.currentState!.validate()) return;
    final from = _from.balance(_currencyId), to = _to.balance(_currencyId);
    if (from == null || to == null) return;
    final units = parseDecimal(_amount.text, 2)!;
    final amount = formatDecimal(units, 2), currency = from.currency;
    final description = _description.text.trim();
    final summary =
        'سند قيد: $amount $currency\n'
        'من ${_from.name} إلى ${_to.name}';
    setState(() => _saving = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد سند القيد'),
        content: Text(
          '$summary\n\n'
          'الرصيد بعد القيد:\n'
          '${_from.name}: ${_label(_signed(from) - units, currency)}\n'
          '${_to.name}: ${_label(_signed(to) + units, currency)}\n\n'
          'لا يتحرك أي نقد في الصناديق.',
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
      () => _service.postCustomerTransfer({
        'from_customer_id': _from.customer!.customerId,
        'to_customer_id': _to.customer!.customerId,
        'currency_id': _currencyId,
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

  InputDecoration _decoration(String label) => InputDecoration(
    labelText: label,
    border: const OutlineInputBorder(),
    filled: true,
    fillColor: context.colors.field,
  );

  Widget _partyCard(_Party party, String label, IconData icon) {
    final balances = party.account?.balances.where((item) => !item.isZero);
    return Card(
      color: context.colors.surface,
      child: ListTile(
        leading: Icon(icon, color: context.colors.ink),
        title: Text(
          party.customer == null ? 'اختيار $label' : '$label: ${party.name}',
        ),
        subtitle: balances == null
            ? null
            : Text(
                balances.isEmpty
                    ? 'لا رصيد ولا دين'
                    : balances.map((balance) => balance.label).join('، '),
              ),
        trailing: const Icon(Icons.edit_outlined),
        onTap: _saving ? null : () => _pick(party),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, available = _available;
    final ready = _from.account != null && _to.account != null;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('سند قيد بين زبونين'),
          centerTitle: true,
          backgroundColor: colors.bar,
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
              Text(
                'ينقل مبلغاً من رصيد زبون إلى حساب زبون آخر في فرعك، بالعملة '
                'نفسها ودون حركة نقد. إذا كان على المستلم دين، يُسدَّد أولاً.',
                style: TextStyle(fontSize: 12, color: colors.muted),
              ),
              const SizedBox(height: 8),
              _partyCard(_from, 'الزبون المحوِّل', Icons.call_made),
              _partyCard(_to, 'الزبون المستلم', Icons.call_received),
              const SizedBox(height: 12),
              if (_loading) const LinearProgressIndicator(),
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
              ],
              if (_from.account != null && available.isEmpty)
                Text(
                  'لا رصيد للزبون المحوِّل بأي عملة.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: colors.danger),
                ),
              if (ready && available.isNotEmpty) ...[
                DropdownButtonFormField<int>(
                  // Rebuilt when another customer changes the choice.
                  key: ValueKey((_from.customer?.customerId, _currencyId)),
                  initialValue: _currencyId,
                  isExpanded: true,
                  decoration: _decoration('العملة'),
                  items: [
                    for (final balance in available)
                      DropdownMenuItem(
                        value: balance.currencyId,
                        child: Text(
                          '${balance.currency} — المتاح ${balance.amount}',
                        ),
                      ),
                  ],
                  onChanged: _saving
                      ? null
                      : (value) => setState(() => _currencyId = value),
                  validator: (value) => value == null ? 'اختر العملة' : null,
                ),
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
                  onPressed:
                      _saving || _unconfirmed != null || _pendingUnreadable
                      ? null
                      : _submit,
                  icon: const Icon(Icons.swap_horiz),
                  label: Text(_saving ? 'جاري الترحيل...' : 'ترحيل سند القيد'),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.gold,
                    foregroundColor: AppColors.onGold,
                    padding: const EdgeInsets.all(14),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
