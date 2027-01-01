import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'cashbox_closings_screen.dart';
import 'hebron_time.dart';
import 'services/cashbox_closing_service.dart';
import 'session_context.dart';

/// Ends the shift of the own cashbox: its cash is counted and compared with the
/// balances of the server. A closed cashbox opens here for the next shift.
class CashboxClosingScreen extends StatefulWidget {
  const CashboxClosingScreen({super.key, this.service});

  final CashboxClosingService? service;

  @override
  State<CashboxClosingScreen> createState() => _CashboxClosingScreenState();
}

class _CashboxClosingScreenState extends State<CashboxClosingScreen> {
  late final CashboxClosingService _service =
      widget.service ?? CashboxClosingService();
  final _counted = <int, TextEditingController>{};
  final _notes = TextEditingController();

  CashboxShift? _shift;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final controller in _counted.values) {
      controller.dispose();
    }
    _notes.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _busy = true);
    CashboxShift? shift;
    String? failure;
    try {
      shift = await _service.shift();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = failure;
      // What may be out of date is not counted against.
      _shift = shift;
    });
  }

  Future<void> _change(Future<String> Function() send) async {
    setState(() => _busy = true);
    String message;
    var done = false;
    try {
      message = await send();
      done = true;
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    if (done) {
      for (final controller in _counted.values) {
        controller.clear();
      }
      _notes.clear();
    }
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    await _load();
  }

  TextEditingController _controller(ShiftCurrency item) =>
      _counted.putIfAbsent(item.currencyId, TextEditingController.new);

  /// What was counted beyond the balance; null while nothing valid is entered.
  String? _difference(ShiftCurrency item) {
    final counted = _cents(_controller(item).text);
    final expected = _cents(item.expected);
    if (counted == null || expected == null) return null;
    return _money(counted - expected);
  }

  Future<void> _close(CashboxShift shift) async {
    final differences = [
      for (final item in shift.currencies)
        ?describeDifference(_difference(item)!, item.currency),
    ];
    final notes = _notes.text.trim();
    if (differences.isNotEmpty && notes.length < 5) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('اكتب سبب العجز أو الزيادة (5 أحرف على الأقل).'),
        ),
      );
      return;
    }
    final waits = differences.isNotEmpty && !FinExSession.isManager;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => Directionality(
        textDirection: TextDirection.rtl,
        child: AlertDialog(
          title: const Text('تأكيد إغلاق الصندوق'),
          content: Text(
            '${differences.isEmpty ? 'النقد مطابق لجميع الأرصدة.' : 'الفروقات: ${differences.join('، ')}.'}\n\n'
            '${waits
                ? 'يُرسل الإغلاق إلى مدير الفرع، وتُسجل الفروقات عند موافقته. '
                : differences.isEmpty
                ? ''
                : 'تُسجل الفروقات محاسبياً فوراً. '}'
            'لن يقبل صندوقك أي حركة حتى تفتح وردية جديدة.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('رجوع'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('تأكيد الإغلاق'),
            ),
          ],
        ),
      ),
    );
    if (confirmed != true || !mounted) return;
    await _change(() async {
      final closing = await _service.close([
        for (final item in shift.currencies)
          (
            currencyId: item.currencyId,
            expected: item.expected,
            counted: _money(_cents(_controller(item).text)!),
          ),
      ], notes: notes.isEmpty ? null : notes);
      return closing.isPending
          ? 'أُرسل الإغلاق #${closing.id} إلى مدير الفرع'
          : 'أُغلق الصندوق. رقم الإغلاق #${closing.id}';
    });
  }

  Widget _count(ShiftCurrency item) {
    final difference = _difference(item);
    final text = difference == null
        ? 'أدخل المبلغ المعدود، أو 0 إن لم يوجد نقد'
        : describeDifference(difference, item.currency) ?? 'مطابق';
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ShiftCurrencyLines(item),
            const SizedBox(height: 10),
            TextField(
              key: ValueKey('counted-${item.currency}'),
              controller: _controller(item),
              enabled: !_busy,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              inputFormatters: [
                FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
              ],
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                labelText: 'النقد المعدود فعلياً (${item.currency})',
                border: const OutlineInputBorder(),
                filled: true,
                fillColor: context.colors.field,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              text,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: difference == null
                    ? context.colors.warning
                    : text == 'مطابق'
                    ? context.colors.success
                    : context.colors.danger,
              ),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _open(CashboxShift shift) => [
    Text(
      shift.openedAt == null
          ? 'الصندوق مفتوح. لم يُغلق من قبل.'
          : 'الصندوق مفتوح منذ ${formatHebronDateTime(shift.openedAt!)}',
      style: const TextStyle(fontWeight: FontWeight.bold),
    ),
    const SizedBox(height: 10),
    for (final item in shift.currencies) _count(item),
    TextField(
      key: const ValueKey('closing-notes'),
      controller: _notes,
      enabled: !_busy,
      maxLength: 500,
      maxLines: 2,
      decoration: InputDecoration(
        labelText: 'ملاحظات (سبب الفرق مطلوب عند وجوده)',
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: context.colors.field,
      ),
    ),
    const SizedBox(height: 10),
    FilledButton.icon(
      key: const ValueKey('close-cashbox'),
      onPressed:
          _busy ||
              shift.currencies.isEmpty ||
              shift.currencies.any((item) => _difference(item) == null)
          ? null
          : () => _close(shift),
      icon: const Icon(Icons.lock_outline),
      label: const Text('إغلاق الصندوق'),
      style: FilledButton.styleFrom(
        backgroundColor: AppColors.gold,
        foregroundColor: AppColors.onGold,
        padding: const EdgeInsets.all(14),
      ),
    ),
  ];

  List<Widget> _closed(CashboxClosing closing) => [
    Text(
      closing.isPending
          ? 'أُرسل الإغلاق إلى مدير الفرع. لا يقبل الصندوق أي حركة حتى يقرر.'
          : 'الصندوق مغلق، ولا يقبل أي حركة حتى تفتح وردية جديدة.',
      style: const TextStyle(fontWeight: FontWeight.bold),
    ),
    const SizedBox(height: 10),
    CashboxClosingCard(
      closing: closing,
      actions: [
        if (closing.isPending)
          OutlinedButton(
            onPressed: _busy
                ? null
                : () => _change(() async {
                    await _service.cancel(closing.id);
                    return 'أُلغي الإغلاق، والصندوق مفتوح';
                  }),
            child: const Text('إلغاء الإغلاق وإعادة العد'),
          )
        else
          FilledButton.icon(
            onPressed: _busy
                ? null
                : () => _change(() async {
                    await _service.openShift(closing.id);
                    return 'فُتحت وردية جديدة';
                  }),
            icon: const Icon(Icons.lock_open),
            label: const Text('فتح وردية جديدة'),
          ),
      ],
    ),
  ];

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('إغلاق الصندوق / نهاية الوردية'),
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: _busy ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: ListTile(
              leading: const Icon(Icons.history),
              title: Text(
                FinExSession.isManager
                    ? 'إغلاقات صناديق الفرع'
                    : 'إغلاقاتي السابقة',
              ),
              onTap: () async {
                await Navigator.push(
                  context,
                  MaterialPageRoute<void>(
                    builder: (_) => CashboxClosingsScreen(service: _service),
                  ),
                );
                if (mounted) await _load();
              },
            ),
          ),
          const SizedBox(height: 10),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null)
            ListTile(
              title: Text(_error!),
              trailing: IconButton(
                tooltip: 'إعادة المحاولة',
                onPressed: _load,
                icon: const Icon(Icons.refresh),
              ),
            ),
          if (_shift case final shift?)
            ...switch (shift.closing) {
              null => _open(shift),
              final closing => _closed(closing),
            },
        ],
      ),
    ),
  );
}

/// Null unless it is an amount, which may be zero.
BigInt? _cents(String text) {
  final parts = RegExp(r'^(\d{1,15})(?:\.(\d{1,2}))?$').firstMatch(text.trim());
  if (parts == null) return null;
  return BigInt.parse('${parts[1]}${(parts[2] ?? '').padRight(2, '0')}');
}

String _money(BigInt cents) {
  final digits = '${cents.abs()}'.padLeft(3, '0');
  final split = digits.length - 2;
  return '${cents.isNegative ? '-' : ''}'
      '${digits.substring(0, split)}.${digits.substring(split)}';
}
