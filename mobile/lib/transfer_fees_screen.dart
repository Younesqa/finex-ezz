import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';

/// The fee of the branch's transfers in each currency, set by its manager:
/// a fixed amount, a percentage of the transfer, or entered by the employee.
class TransferFeesScreen extends StatefulWidget {
  const TransferFeesScreen({super.key, this.service});

  final TransferService? service;

  @override
  State<TransferFeesScreen> createState() => _TransferFeesScreenState();
}

class _TransferFeesScreenState extends State<TransferFeesScreen> {
  late final TransferService _service = widget.service ?? TransferService();
  List<TransferCurrency>? _currencies;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (FinExSession.isManager) _run(_service.currencies);
  }

  Future<bool> _run(Future<List<TransferCurrency>> Function() request) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    List<TransferCurrency>? loaded;
    String? failure;
    try {
      loaded = await request();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return false;
    setState(() {
      _busy = false;
      _currencies = loaded ?? _currencies;
      _error = failure;
    });
    return failure == null;
  }

  Future<void> _edit(TransferCurrency currency) async {
    final rule = await showDialog<(TransferFeeType?, String?)>(
      context: context,
      builder: (_) => _FeeDialog(currency),
    );
    if (rule == null || !mounted) return;
    final (type, value) = rule;
    final saved = await _run(() => _service.setFee(currency.id, type, value));
    if (!saved || !mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('حُفظت عمولة حوالات ${currency.code}')),
    );
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('عمولة الحوالات'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: !FinExSession.isManager
          ? const Center(child: Text('يحدد عمولة الحوالات مدير الفرع فقط.'))
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (_busy) const LinearProgressIndicator(),
                const Text(
                  'تسري على كل حوالة جديدة يصدرها فرعك، ولا يستطيع الموظف '
                  'تغييرها. الحوالات السابقة لا تتغير.',
                ),
                const SizedBox(height: 12),
                if (_error != null)
                  ListTile(
                    title: Text(
                      _error!,
                      style: TextStyle(color: context.colors.danger),
                    ),
                    trailing: IconButton(
                      tooltip: 'إعادة المحاولة',
                      onPressed: () => _run(_service.currencies),
                      icon: const Icon(Icons.refresh),
                    ),
                  ),
                for (final currency
                    in _currencies ?? const <TransferCurrency>[])
                  Card(
                    color: context.colors.surface,
                    child: ListTile(
                      key: ValueKey('fee-${currency.code}'),
                      leading: Icon(
                        Icons.payments_outlined,
                        color: context.colors.ink,
                      ),
                      title: Text(
                        currency.code,
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                      subtitle: Text(currency.feeLabel),
                      trailing: const Icon(Icons.edit_outlined),
                      onTap: _busy ? null : () => _edit(currency),
                    ),
                  ),
              ],
            ),
    ),
  );
}

/// Returns the type, null for a fee that the employee enters, and the value.
class _FeeDialog extends StatefulWidget {
  const _FeeDialog(this.currency);

  final TransferCurrency currency;

  @override
  State<_FeeDialog> createState() => _FeeDialogState();
}

class _FeeDialogState extends State<_FeeDialog> {
  late TransferFeeType? _type = widget.currency.feeType;
  late final _value = TextEditingController(text: widget.currency.feeValue);
  String? _error;

  @override
  void dispose() {
    _value.dispose();
    super.dispose();
  }

  /// In hundredths, as the backend accepts it.
  int? get _entered {
    final value = parseCents(_value.text);
    return value != null &&
            value < 100000000000000000 &&
            (_type != TransferFeeType.percent || value <= 10000)
        ? value
        : null;
  }

  void _save() {
    if (_type == null) return Navigator.pop(context, (null, null));
    final value = _entered;
    if (value == null) {
      setState(
        () => _error = _type == TransferFeeType.percent
            ? 'أدخل نسبة من 0 إلى 100، بخانتين عشريتين على الأكثر'
            : 'أدخل مبلغاً صحيحاً، بخانتين عشريتين على الأكثر',
      );
      return;
    }
    Navigator.pop(context, (_type, formatCents(value)));
  }

  @override
  Widget build(BuildContext context) {
    final code = widget.currency.code;
    final value = _entered;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: AlertDialog(
        title: Text('عمولة حوالات $code'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              DropdownButtonFormField<TransferFeeType?>(
                key: const ValueKey('fee-type'),
                initialValue: _type,
                decoration: const InputDecoration(
                  labelText: 'نوع العمولة',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(
                    value: TransferFeeType.fixed,
                    child: Text('ثابتة'),
                  ),
                  DropdownMenuItem(
                    value: TransferFeeType.percent,
                    child: Text('مئوية'),
                  ),
                  DropdownMenuItem(child: Text('يدوية')),
                ],
                onChanged: (type) => setState(() {
                  _type = type;
                  _error = null;
                }),
              ),
              const SizedBox(height: 12),
              if (_type == null)
                const Text('يُدخل الموظف العمولة بنفسه في كل حوالة.')
              else ...[
                TextField(
                  key: const ValueKey('fee-value'),
                  controller: _value,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                  decoration: InputDecoration(
                    labelText: _type == TransferFeeType.percent
                        ? 'النسبة من مبلغ الحوالة'
                        : 'المبلغ لكل حوالة',
                    suffixText: _type == TransferFeeType.percent ? '%' : code,
                    errorText: _error,
                    errorMaxLines: 2,
                    border: const OutlineInputBorder(),
                  ),
                  onChanged: (_) => setState(() => _error = null),
                ),
                if (value != null) ...[
                  const SizedBox(height: 8),
                  // Exposes 15 entered for 1.5.
                  Text(
                    'مثال: عمولة حوالة بقيمة 1000.00 $code هي '
                    '${formatCents(_type!.feeFor(100000, value))} $code',
                  ),
                ],
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('رجوع'),
          ),
          FilledButton(
            key: const ValueKey('fee-save'),
            onPressed: _save,
            child: const Text('حفظ'),
          ),
        ],
      ),
    );
  }
}
