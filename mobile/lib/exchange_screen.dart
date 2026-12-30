import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'customer_picker.dart';
import 'exchange_rates_store.dart';
import 'exchange_receipt.dart';
import 'exchange_records_screen.dart';
import 'services/customer_service.dart';
import 'services/exchange_service.dart';
import 'services/pending_operation_store.dart';

/// Buys and sells currency from the employee's own cashboxes. The server
/// checks the rate, the balance, the customer and the approval limit.
class ExchangeScreen extends StatefulWidget {
  const ExchangeScreen({
    super.key,
    this.isQuick = true,
    this.service,
    this.customerService,
  });

  final bool isQuick;
  final ExchangeService? service;
  final CustomerService? customerService;

  @override
  State<ExchangeScreen> createState() => _ExchangeScreenState();
}

class _ExchangeScreenState extends State<ExchangeScreen> {
  late final ExchangeService _service = widget.service ?? ExchangeService();
  final amountController = TextEditingController();
  final rateController = TextEditingController();
  final resultController = TextEditingController();
  final notesController = TextEditingController();
  late bool isQuick = widget.isQuick;
  bool isBuy = true;
  String selectedPair = exchangeRatePairs.first;
  CustomerModel? customer;
  ExchangeOptions? options;
  String? loadError;
  PendingOperation? unconfirmed;
  bool pendingUnreadable = false;
  bool saving = false;

  String get base => selectedPair.split('/')[0];
  String get quote => selectedPair.split('/')[1];

  /// Selling USD for JOD starts from the JOD that the customer hands over.
  bool get reverse => selectedPair == 'USD/JOD' && !isBuy;
  String get inputCurrency => reverse ? quote : base;
  String get outputCurrency => reverse ? base : quote;

  ExchangeRate? get official => options?.rates[selectedPair];
  BigInt? get amount => parseDecimal(amountController.text, 2);
  BigInt? get rate => parseDecimal(rateController.text, 8);

  /// What the rate gives, exactly as the server computes it.
  BigInt? get result {
    final from = amount, by = rate;
    if (from == null || by == null) return null;
    final value = reverse ? baseFor(from, by) : quoteFor(from, by);
    return value > BigInt.zero ? value : null;
  }

  @override
  void initState() {
    super.initState();
    _loadRates();
    _loadUnconfirmed();
  }

  @override
  void dispose() {
    amountController.dispose();
    rateController.dispose();
    resultController.dispose();
    notesController.dispose();
    super.dispose();
  }

  Future<void> _loadRates() async {
    try {
      final loaded = await _service.options();
      if (!mounted) return;
      setState(() {
        options = loaded;
        loadError = null;
        applyOfficialRate();
      });
    } on TransferException catch (error) {
      if (mounted) setState(() => loadError = error.message);
    }
  }

  Future<void> _loadUnconfirmed() async {
    PendingOperation? found;
    var unreadable = false;
    try {
      found = await _service.unconfirmed();
    } catch (_) {
      unreadable = true;
    }
    if (mounted) {
      setState(() {
        unconfirmed = found;
        pendingUnreadable = unreadable;
      });
    }
  }

  void applyOfficialRate() {
    rateController.text = (isBuy ? official?.buy : official?.sell) ?? '';
    updateResult();
  }

  void updateResult() {
    final value = result;
    resultController.text = value == null ? '' : formatDecimal(value, 2);
  }

  /// A result agreed with the customer sets the rate, within the margin.
  void updateRateFromResult() {
    final from = amount, wanted = parseDecimal(resultController.text, 2);
    if (from != null && wanted != null) {
      final by = reverse ? rateFor(wanted, from) : rateFor(from, wanted);
      if (by > BigInt.zero) rateController.text = formatDecimal(by, 8);
    }
    setState(() {});
  }

  void adjust(TextEditingController controller, int decimals, BigInt step) {
    final next = (parseDecimal(controller.text, decimals) ?? BigInt.zero) + step;
    if (next <= BigInt.zero) return;
    controller.text = formatDecimal(next, decimals);
  }

  void _show(String message) => ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(content: Text(message)),
  );

  Future<void> submit({required bool printReceipt}) async {
    if (saving) return;
    final from = amount, by = rate, value = result;
    final ids = options?.currencyIds;
    if (ids == null || official == null) {
      _show('لا يوجد سعر معتمد لهذا الزوج.');
      return;
    }
    if (from == null || by == null || value == null) {
      _show('أدخل مبلغاً وسعر صرف صحيحين أكبر من صفر.');
      return;
    }
    if (!isQuick && customer == null) {
      _show('اختر الزبون المسجل للتعامل النقدي.');
      return;
    }
    setState(() {
      saving = true;
      updateResult();
    });
    final baseAmount = formatDecimal(reverse ? value : from, 2);
    final quoteAmount = formatDecimal(reverse ? from : value, 2);
    final rateText = formatDecimal(by, 8);
    final baseText = '$baseAmount $base', quoteText = '$quoteAmount $quote';
    final notes = notesController.text.trim();
    final payload = {
      'operation': isBuy ? 'buy' : 'sell',
      'category': isQuick ? 'quick' : 'cash',
      'base_currency_id': ids[base],
      'quote_currency_id': ids[quote],
      'base_amount': baseAmount,
      'quote_amount': quoteAmount,
      'rate': rateText,
      'customer_id': customer?.customerId,
      'notes': notes.isEmpty ? null : notes,
    };
    final summary =
        '${isBuy ? 'شراء' : 'بيع'} $baseText مقابل $quoteText بسعر $rateText';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(isBuy ? 'تأكيد الشراء' : 'تأكيد البيع'),
        content: Text(
          [
            'تستلم من الزبون: ${isBuy ? baseText : quoteText}',
            'تدفع للزبون: ${isBuy ? quoteText : baseText}',
            'سعر الصرف: $rateText',
            if (customer != null) 'الزبون: ${customer!.fullNameAr ?? ''}',
          ].join('\n'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تأكيد وتنفيذ'),
          ),
        ],
      ),
    );
    if (!mounted) return;
    if (confirmed != true) {
      setState(() => saving = false);
      return;
    }
    await _settle(
      () => _service.create(payload, summary: summary),
      printReceipt: printReceipt,
    );
  }

  Future<void> _settle(
    Future<ExchangeRecord> Function() send, {
    bool printReceipt = false,
  }) async {
    setState(() => saving = true);
    ExchangeRecord? record;
    String? problem;
    try {
      record = await send();
    } on TransferException catch (error) {
      problem = error.message;
    }
    await _loadUnconfirmed();
    if (!mounted) return;
    setState(() {
      saving = false;
      if (record != null) {
        amountController.clear();
        notesController.clear();
        customer = null;
        applyOfficialRate();
      }
    });
    if (record == null) {
      _show(problem!);
      // The rate may have changed meanwhile; the typed rate stays visible.
      return;
    }
    if (record.isPending) {
      await showDialog<void>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: const Text('بانتظار موافقة المدير'),
          content: Text(
            'أُرسل الطلب #${record!.id} إلى مدير الفرع. لا تسلّم أي مبلغ '
            'للزبون قبل الموافقة؛ لم يتغير رصيد صندوقك بعد.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext),
              child: const Text('حسناً'),
            ),
          ],
        ),
      );
      return;
    }
    _show('العملية #${record.id}: ${record.statusLabel}');
    if (printReceipt && record.isCompleted) {
      await printExchangeReceipt(context, record);
    }
  }

  Future<void> _dismissRefused(PendingOperation operation) async {
    await _service.dismissRefused(operation);
    await _loadUnconfirmed();
  }

  Future<void> _pickCustomer() async {
    final picked = await showDialog<CustomerModel>(
      context: context,
      builder: (_) => CustomerPicker(
        service: widget.customerService ?? CustomerService(),
      ),
    );
    if (picked != null && mounted) setState(() => customer = picked);
  }

  void _openRecords() => Navigator.push(
    context,
    MaterialPageRoute<void>(
      builder: (_) => ExchangeRecordsScreen(service: widget.service),
    ),
  );

  Widget _choice(String label, bool selected, VoidCallback onTap) => Expanded(
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Container(
        alignment: Alignment.center,
        padding: const EdgeInsets.symmetric(vertical: 15, horizontal: 5),
        decoration: BoxDecoration(
          color: selected ? AppColors.gold : context.colors.surface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: selected ? AppColors.gold : context.colors.border),
        ),
        child: Text(
          label,
          textAlign: TextAlign.center,
          style: TextStyle(
            fontWeight: FontWeight.bold,
            color: selected ? AppColors.onGold : context.colors.ink,
            fontSize: 15,
          ),
        ),
      ),
    ),
  );

  Widget _pairButton(String pair) {
    final selected = selectedPair == pair;
    final hasRate = options?.rates[pair] != null;
    return InkWell(
      onTap: () => setState(() {
        selectedPair = pair;
        applyOfficialRate();
      }),
      child: Container(
        alignment: Alignment.center,
        padding: const EdgeInsets.all(8),
        decoration: BoxDecoration(
          color: selected ? AppColors.gold.withValues(alpha: 0.18) : context.colors.surface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: selected ? AppColors.gold : context.colors.border,
            width: selected ? 2 : 1,
          ),
        ),
        child: Text(
          pair,
          style: TextStyle(
            fontSize: 15,
            fontWeight: FontWeight.bold,
            color: hasRate ? context.colors.ink : context.colors.muted,
          ),
        ),
      ),
    );
  }

  Widget _title(String text) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Text(
      text,
      textAlign: TextAlign.right,
      style: TextStyle(
        fontSize: 16,
        fontWeight: FontWeight.bold,
        color: context.colors.ink,
      ),
    ),
  );

  Widget _input(
    String label,
    TextEditingController controller, {
    required String suffix,
    required int decimals,
    required BigInt step,
    required VoidCallback onChanged,
  }) {
    void nudge(BigInt by) {
      adjust(controller, decimals, by);
      onChanged();
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _title(label),
        Row(
          children: [
            Expanded(
              child: TextField(
                key: ValueKey('exchange-$label'),
                controller: controller,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                inputFormatters: [
                  TextInputFormatter.withFunction(
                    (before, after) =>
                        RegExp('^\\d{0,15}(?:\\.\\d{0,$decimals})?\$')
                            .hasMatch(after.text)
                        ? after
                        : before,
                  ),
                ],
                onChanged: (_) => onChanged(),
                textAlign: TextAlign.center,
                decoration: InputDecoration(
                  hintText: '0.00',
                  suffixText: suffix,
                  filled: true,
                  fillColor: context.colors.field,
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(10),
                  ),
                ),
              ),
            ),
            Column(
              children: [
                IconButton(
                  tooltip: 'زيادة $label',
                  icon: Icon(Icons.keyboard_arrow_up, color: context.colors.ink),
                  onPressed: () => nudge(step),
                ),
                IconButton(
                  tooltip: 'تنزيل $label',
                  icon: Icon(Icons.keyboard_arrow_down, color: context.colors.ink),
                  onPressed: () => nudge(-step),
                ),
              ],
            ),
          ],
        ),
      ],
    );
  }

  Widget _unconfirmedCard() {
    final operation = unconfirmed;
    return Card(
      color: context.colors.notice,
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (operation == null)
              const Text(
                'تعذرت قراءة العمليات المعلّقة من التخزين الآمن. '
                'لا يمكن تنفيذ عمليات قبل حل المشكلة.',
              )
            else ...[
              Text(
                operation.keyRefused
                    ? 'عملية رفض الخادم مفتاحها'
                    : 'عملية غير مؤكدة النتيجة',
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              Text(operation.summary),
              const SizedBox(height: 8),
              if (operation.keyRefused)
                OutlinedButton(
                  onPressed: () => _dismissRefused(operation),
                  child: const Text('راجعت السجل، أغلق العملية'),
                )
              else
                ElevatedButton.icon(
                  onPressed: saving
                      ? null
                      : () => _settle(() => _service.retry(operation)),
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة (لا تكرر العملية)'),
                ),
            ],
          ],
        ),
      ),
    );
  }

  String get _rateHint {
    if (loadError != null) return loadError!;
    if (options == null) return 'جاري تحميل السعر المعتمد...';
    final entry = official;
    if (entry == null) {
      return 'لا يوجد سعر معتمد لهذا الزوج. يدخله المدير من قائمة أسعار العملات.';
    }
    final price = isBuy ? entry.buy : entry.sell;
    return entry.margin == '0'
        ? 'السعر المعتمد: $price، ولا يُسمح بتعديله.'
        : 'السعر المعتمد: $price، ويُسمح بتعديله بنسبة ${entry.margin}% '
              'زيادةً أو نقصاناً.';
  }

  @override
  Widget build(BuildContext context) {
    final blocked = unconfirmed != null || pendingUnreadable;
    final ready = !saving && !blocked && official != null;
    final threshold = options?.approvalThresholdUsd;
    final from = amount, value = result;
    final buttonStyle = ElevatedButton.styleFrom(
      backgroundColor: AppColors.gold,
      foregroundColor: AppColors.onGold,
      padding: const EdgeInsets.symmetric(vertical: 15),
    );
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text(
          'شراء / بيع العملات',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'سجل العمليات',
            icon: const Icon(Icons.history),
            onPressed: _openRecords,
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (blocked) _unconfirmedCard(),
          Row(
            children: [
              _choice('تعاملات سريعة', isQuick, () {
                setState(() => isQuick = true);
              }),
              const SizedBox(width: 12),
              _choice('تعاملات نقدية', !isQuick, () {
                setState(() => isQuick = false);
              }),
            ],
          ),
          const SizedBox(height: 20),
          Row(
            children: [
              for (final buy in [true, false]) ...[
                if (!buy) const SizedBox(width: 12),
                _choice(buy ? 'شراء' : 'بيع', isBuy == buy, () {
                  setState(() {
                    isBuy = buy;
                    applyOfficialRate();
                  });
                }),
              ],
            ],
          ),
          const SizedBox(height: 25),
          _title('اختر زوج العملات'),
          GridView.count(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            crossAxisCount: 2,
            childAspectRatio: 2.7,
            crossAxisSpacing: 12,
            mainAxisSpacing: 12,
            children: [for (final pair in exchangeRatePairs) _pairButton(pair)],
          ),
          const SizedBox(height: 20),
          _title(isQuick ? 'الزبون (اختياري)' : 'الزبون المسجل'),
          Card(
            color: context.colors.surface,
            child: ListTile(
              leading: const Icon(Icons.person_search),
              title: Text(customer?.fullNameAr ?? 'اضغط لاختيار زبون مسجل'),
              subtitle: threshold == null
                  ? null
                  : Text(
                      'من $threshold دولار فأكثر يلزم زبون مسجل، '
                      'ويحتاج الموظف موافقة المدير.',
                    ),
              trailing: customer == null
                  ? null
                  : IconButton(
                      tooltip: 'إزالة الزبون',
                      icon: const Icon(Icons.close),
                      onPressed: () => setState(() => customer = null),
                    ),
              onTap: _pickCustomer,
            ),
          ),
          const SizedBox(height: 20),
          _input(
            'المبلغ',
            amountController,
            suffix: inputCurrency,
            decimals: 2,
            step: BigInt.from(100),
            onChanged: () => setState(updateResult),
          ),
          const SizedBox(height: 15),
          _input(
            'سعر الصرف',
            rateController,
            suffix: quote,
            decimals: 8,
            step: BigInt.from(1000000),
            onChanged: () => setState(updateResult),
          ),
          Row(
            children: [
              Expanded(
                child: Text(
                  _rateHint,
                  textAlign: TextAlign.right,
                  style: TextStyle(fontSize: 12, color: context.colors.neutral),
                ),
              ),
              IconButton(
                tooltip: 'تحديث الأسعار',
                icon: const Icon(Icons.refresh, size: 20),
                onPressed: _loadRates,
              ),
            ],
          ),
          const SizedBox(height: 10),
          _input(
            'الناتج النهائي',
            resultController,
            suffix: outputCurrency,
            decimals: 2,
            step: BigInt.from(100),
            onChanged: updateRateFromResult,
          ),
          const SizedBox(height: 15),
          TextField(
            controller: notesController,
            maxLength: 500,
            decoration: InputDecoration(
              labelText: 'ملاحظات (اختياري)',
              filled: true,
              fillColor: context.colors.field,
              border: OutlineInputBorder(),
            ),
          ),
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              color: context.colors.surface,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: context.colors.border),
            ),
            child: Column(
              children: [
                Text(
                  from == null || value == null
                      ? 'أدخل المبلغ وسعر الصرف'
                      : '${formatDecimal(from, 2)} $inputCurrency  '
                            '${reverse ? '÷' : '×'}  ${rateController.text}  =',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.ink, fontSize: 17),
                ),
                const SizedBox(height: 12),
                Text(
                  value == null
                      ? '—'
                      : '${formatDecimal(value, 2)} $outputCurrency',
                  style: TextStyle(
                    color: context.colors.ink,
                    fontSize: 24,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 25),
          Row(
            children: [
              Expanded(
                child: ElevatedButton.icon(
                  onPressed: ready ? () => submit(printReceipt: false) : null,
                  icon: const Icon(Icons.check_circle_outline),
                  label: Text(saving ? 'جارٍ التنفيذ...' : 'تنفيذ'),
                  style: buttonStyle,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: ElevatedButton.icon(
                  onPressed: ready ? () => submit(printReceipt: true) : null,
                  icon: const Icon(Icons.print_outlined),
                  label: const Text('تنفيذ وطباعة'),
                  style: buttonStyle,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
