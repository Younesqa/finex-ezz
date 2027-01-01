import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'services/exchange_service.dart' show formatDecimal, parseDecimal;
import 'services/pending_operation_store.dart';
import 'services/vault_service.dart';
import 'session_context.dart';
import 'unconfirmed_payment_card.dart';

enum VaultOperation {
  issue('إضافة مبالغ من الخزنة', 'من: خزنة الفرع ← إلى: صندوقي'),
  giveBack('إعادة مبالغ إلى الخزنة', 'من: صندوقي ← إلى: خزنة الفرع'),
  capital('إيداع رأس مال في الخزنة', 'من: المالك ← إلى: خزنة الفرع');

  const VaultOperation(this.title, this.way);

  final String title, way;
}

/// Moves cash between the vault and the own cashbox, or brings new capital.
/// What an employee sends here waits for a manager.
class VaultMovementScreen extends StatefulWidget {
  const VaultMovementScreen({super.key, required this.operation, this.service});

  final VaultOperation operation;
  final VaultService? service;

  @override
  State<VaultMovementScreen> createState() => _VaultMovementScreenState();
}

class _VaultMovementScreenState extends State<VaultMovementScreen> {
  late final VaultService _service = widget.service ?? VaultService();
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _notes = TextEditingController();

  /// Of the own cashbox; for new capital, of the vault.
  List<VaultBalance>? _balances;
  String? _loadError;
  int? _currencyId;
  bool _saving = false;
  PendingOperation? _unconfirmed;
  bool _pendingUnreadable = false;

  bool get _isCapital => widget.operation == VaultOperation.capital;
  bool get _isRequest => !_isCapital && !FinExSession.isManager;

  VaultBalance? get _chosen => _balances
      ?.where((item) => item.balance.currencyId == _currencyId)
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
    _notes.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    List<VaultBalance>? balances;
    String? failure;
    try {
      balances = _isCapital
          ? await _service.balances()
          : [
              for (final balance in await _service.ownBalances())
                (id: 0, balance: balance),
            ];
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _balances = balances ?? _balances;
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

  String? _checkAmount(String? text) {
    final amount = parseDecimal(text ?? '', 2);
    if (amount == null) return 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين';
    final own = _chosen?.balance;
    if (widget.operation == VaultOperation.giveBack &&
        own != null &&
        amount > (parseDecimal(own.amount, 2) ?? BigInt.zero)) {
      return 'رصيد صندوقك غير كافٍ';
    }
    return null;
  }

  Future<void> _submit() async {
    if (_saving || !_form.currentState!.validate()) return;
    final (:id, :balance) = _chosen!;
    final amount = formatDecimal(parseDecimal(_amount.text, 2)!, 2);
    final notes = _notes.text.trim().isEmpty ? null : _notes.text.trim();
    final summary = '${widget.operation.title}: $amount ${balance.currency}';
    setState(() => _saving = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => Directionality(
        textDirection: TextDirection.rtl,
        child: AlertDialog(
          title: const Text('تأكيد الحركة'),
          content: Text(
            '$summary\n${widget.operation.way}\n\n'
            '${_isRequest ? 'يُرسل الطلب إلى مدير الفرع، وتُسجل الحركة عند موافقته.' : 'تُسجل الحركة وتُرحّل محاسبياً فوراً.'}',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('رجوع'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('تأكيد'),
            ),
          ],
        ),
      ),
    );
    if (!mounted) return;
    if (confirmed != true) {
      setState(() => _saving = false);
      return;
    }
    await _settle(() async {
      if (_isCapital) {
        await _service.depositCapital(
          vaultId: id,
          amount: amount,
          notes: notes,
          summary: summary,
        );
        return 'أُودع $amount ${balance.currency} في الخزنة';
      }
      final request = await _service.request(
        fromVault: widget.operation == VaultOperation.issue,
        currencyId: balance.currencyId,
        amount: amount,
        notes: notes,
        summary: summary,
      );
      return request.isPending
          ? 'أُرسل الطلب #${request.id} إلى مدير الفرع'
          : 'تمت الحركة. رقم السند #${request.voucherId}';
    });
  }

  Future<void> _settle(Future<String> Function() send) async {
    setState(() => _saving = true);
    String message;
    var done = false;
    try {
      message = await send();
      done = true;
    } on TransferException catch (error) {
      message = error.message;
    }
    await _loadUnconfirmed();
    await _load();
    if (!mounted) return;
    setState(() {
      _saving = false;
      if (done) {
        _amount.clear();
        _notes.clear();
      }
    });
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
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

  @override
  Widget build(BuildContext context) {
    final chosen = _chosen?.balance;
    final blocked = _unconfirmed != null || _pendingUnreadable;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
          title: Text(widget.operation.title),
        ),
        body: Form(
          key: _form,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (blocked)
                UnconfirmedPaymentCard(
                  operation: _unconfirmed,
                  onRetry: _saving
                      ? null
                      : (operation) => _settle(() async {
                          await _service.retry(operation);
                          return 'أكد الخادم العملية: ${operation.summary}';
                        }),
                  onDismiss: _dismissRefused,
                ),
              Text(
                widget.operation.way,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 14),
              if (_balances == null && _loadError == null)
                const LinearProgressIndicator(),
              if (_loadError != null)
                ListTile(
                  title: Text(_loadError!),
                  trailing: IconButton(
                    tooltip: 'إعادة المحاولة',
                    onPressed: _load,
                    icon: const Icon(Icons.refresh),
                  ),
                ),
              if (_balances case final balances?) ...[
                DropdownButtonFormField<int>(
                  key: const ValueKey('vault-currency'),
                  initialValue: _currencyId,
                  isExpanded: true,
                  decoration: _decoration(
                    'العملة',
                    helper: chosen == null
                        ? null
                        : '${_isCapital ? 'في الخزنة' : 'في صندوقك'}: '
                              '${chosen.amount} ${chosen.currency}',
                  ),
                  items: [
                    for (final (id: _, :balance) in balances)
                      DropdownMenuItem(
                        value: balance.currencyId,
                        enabled: balance.enabled,
                        child: Text(
                          balance.enabled
                              ? balance.currency
                              : '${balance.currency} — لا يوجد سعر تقييم رسمي',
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
                  key: const ValueKey('vault-amount'),
                  controller: _amount,
                  enabled: !_saving,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                  inputFormatters: [
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                  ],
                  decoration: _decoration('المبلغ'),
                  validator: _checkAmount,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _notes,
                  enabled: !_saving,
                  maxLength: 500,
                  maxLines: 2,
                  decoration: _decoration('البيان / ملاحظات (اختياري)'),
                ),
                const SizedBox(height: 12),
                FilledButton(
                  key: const ValueKey('vault-submit'),
                  onPressed: _saving || blocked ? null : _submit,
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.gold,
                    foregroundColor: AppColors.onGold,
                    padding: const EdgeInsets.all(14),
                  ),
                  child: Text(
                    _saving
                        ? 'جاري الإرسال...'
                        : _isRequest
                        ? 'إرسال الطلب إلى المدير'
                        : 'تسجيل الحركة',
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
