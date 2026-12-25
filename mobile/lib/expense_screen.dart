import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'services/exchange_service.dart' show formatDecimal, parseDecimal;
import 'services/pending_operation_store.dart';
import 'services/voucher_service.dart';
import 'unconfirmed_payment_card.dart';

/// Pays an expense or a tax from the cashbox of whoever is signed in.
class ExpenseScreen extends StatefulWidget {
  const ExpenseScreen({super.key, this.isTax = false, this.service});

  final bool isTax;
  final VoucherService? service;

  @override
  State<ExpenseScreen> createState() => _ExpenseScreenState();
}

class _ExpenseScreenState extends State<ExpenseScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _description = TextEditingController();
  ExpenseOptions? _options;
  String? _loadError;
  String? _categoryCode;
  int? _currencyId;
  bool _saving = false;
  PendingOperation? _unconfirmed;
  bool _pendingUnreadable = false;

  ExpenseBalance? get _balance => _options?.balances
      .where((balance) => balance.currencyId == _currencyId)
      .firstOrNull;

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
    ExpenseOptions? options;
    String? failure;
    try {
      options = await _service.options();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _options = options ?? _options;
      _loadError = failure;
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

  void _show(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  String? _checkAmount(String? text) {
    final amount = parseDecimal(text ?? '', 2);
    if (amount == null) return 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين';
    final available = _balance;
    if (available != null &&
        amount > (parseDecimal(available.amount, 2) ?? BigInt.zero)) {
      return 'رصيد صندوقك غير كافٍ';
    }
    return null;
  }

  Future<void> _submit() async {
    if (_saving || !_form.currentState!.validate()) return;
    final balance = _balance!;
    final category = _options!.categories.firstWhere(
      (category) => category.code == _categoryCode,
    );
    final amount = formatDecimal(parseDecimal(_amount.text, 2)!, 2);
    final description = _description.text.trim();
    final summary = '${category.name}: $amount ${balance.currency}';
    setState(() => _saving = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد الدفع'),
        content: Text(
          '$summary\n\nيُخصم المبلغ من صندوقك ويُرحّل فوراً، '
          'ولا يلغيه بعد ذلك إلا مدير الفرع.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تأكيد ودفع'),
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
      () => _service.pay({
        'category_code': category.code,
        'currency_id': balance.currencyId,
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
        _categoryCode = null;
      }
    });
    _show(voucher == null ? problem! : 'تم الدفع. رقم السند #${voucher.id}');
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
    final balance = _balance;
    return [
      DropdownButtonFormField<String>(
        key: ValueKey(('category', _categoryCode)),
        initialValue: _categoryCode,
        isExpanded: true,
        decoration: _decoration(widget.isTax ? 'نوع الضريبة' : 'نوع المصروف'),
        items: [
          for (final category in options.categories)
            if (category.isTax == widget.isTax)
              DropdownMenuItem(
                value: category.code,
                child: Text(category.name),
              ),
        ],
        onChanged: _saving ? null : (value) => _categoryCode = value,
        validator: (value) => value == null ? 'اختر النوع' : null,
      ),
      const SizedBox(height: 12),
      DropdownButtonFormField<int>(
        initialValue: _currencyId,
        isExpanded: true,
        decoration: _decoration(
          'العملة',
          helper: balance == null
              ? null
              : 'المتاح في صندوقك: ${balance.amount} ${balance.currency}',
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
      const SizedBox(height: 12),
      TextFormField(
        controller: _amount,
        enabled: !_saving,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))],
        decoration: _decoration('المبلغ'),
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
        icon: const Icon(Icons.payments_outlined),
        label: Text(_saving ? 'جاري الدفع...' : 'دفع من صندوقي'),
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
          title: Text(
            widget.isTax ? 'دفع الضرائب من الصندوق' : 'دفع مصاريف من الصندوق',
          ),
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
              if (_loadError != null) ...[
                Text(
                  _loadError!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
                TextButton.icon(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ] else if (options == null)
                const LinearProgressIndicator(),
              if (options != null) ..._fields(options),
            ],
          ),
        ),
      ),
    );
  }
}
