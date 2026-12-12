import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

const navy = Color(0xFF001329);
const gold = Color(0xFFFFB900);

// Frontend-only records: cleared when the app process restarts.
class ExchangeDraftRecord {
  ExchangeDraftRecord({required this.number, required this.timestamp, required this.mode,
    required this.operation, required this.pair, required this.amount,
    required this.rate, required this.reverse, required this.result});
  final int number;
  final DateTime timestamp;
  final String mode, operation, pair;
  final double amount, rate, result;
  final bool reverse;
  String get inputCurrency => reverse ? pair.split('/')[1] : pair.split('/')[0];
  String get outputCurrency => reverse ? pair.split('/')[0] : pair.split('/')[1];
}

class ExchangeDraftStore {
  static final List<ExchangeDraftRecord> records = [];
  static int _nextNumber = 1;
  static int allocateNumber() => _nextNumber++;
}

class ExchangeDraftArchiveScreen extends StatelessWidget {
  const ExchangeDraftArchiveScreen({super.key});
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('سجل التعاملات المؤقت'), backgroundColor: navy,
      foregroundColor: Colors.white),
    body: ExchangeDraftStore.records.isEmpty
      ? const Center(child: Text('لا توجد حركات محفوظة مؤقتاً'))
      : ListView.builder(itemCount: ExchangeDraftStore.records.length,
        itemBuilder: (context, index) {
          final r = ExchangeDraftStore.records.reversed.elementAt(index);
          return Card(child: ListTile(
            title: Text('#${r.number} • ${r.mode} • ${r.operation} • ${r.pair}'),
            subtitle: Text('${r.amount.toStringAsFixed(2)} ${r.inputCurrency} '
              '${r.reverse ? '÷' : '×'} ${r.rate.toStringAsFixed(2)} '
              '= ${r.result.toStringAsFixed(2)} ${r.outputCurrency}\n'
              '${r.timestamp.toLocal()}'),
            isThreeLine: true,
          ));
        }),
  );
}

class ExchangeScreen extends StatefulWidget {
  final bool isQuick;
  const ExchangeScreen({super.key, this.isQuick = true});

  @override
  State<ExchangeScreen> createState() => _ExchangeScreenState();
}

class _ExchangeScreenState extends State<ExchangeScreen> {
  final amountController = TextEditingController();
  final rateController = TextEditingController();
  late bool isQuick;
  String operation = 'شراء';
  String selectedPair = 'USD/ILS';
  // Currency traded with the customer. The operator is ALWAYS derived, never editable.
  String tradedCurrency = 'USD';
  bool get reverseCalculation => operation == 'شراء'
      ? tradedCurrency == quoteCurrency
      : tradedCurrency == baseCurrency;
  bool saving = false;

  final List<String> pairs = [
    'USD/ILS', 'JOD/ILS', 'EUR/ILS',
    'USD/JOD', 'EUR/USD', 'EUR/JOD',
  ];

  @override
  void initState() {
    super.initState();
    isQuick = widget.isQuick;
  }

  double get amount => double.tryParse(amountController.text.trim()) ?? 0;
  double get rate => double.tryParse(rateController.text.trim()) ?? 0;
  double get result => rate > 0 ? (reverseCalculation ? amount / rate : amount * rate) : 0;
  String get baseCurrency => selectedPair.split('/')[0];
  String get quoteCurrency => selectedPair.split('/')[1];
  String get inputCurrency => reverseCalculation ? quoteCurrency : baseCurrency;
  String get outputCurrency => reverseCalculation ? baseCurrency : quoteCurrency;
  bool get validCalculation => amount > 0 && amount.isFinite && rate > 0 && rate.isFinite;

  @override
  void dispose() {
    amountController.dispose();
    rateController.dispose();
    super.dispose();
  }

  Future<void> saveTransaction({required bool printReceipt}) async {
    if (!validCalculation || !result.isFinite || result <= 0) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('أدخل مبلغاً وسعر صرف صحيحين أكبر من صفر')));
      return;
    }
    // A cash transaction requires a verified customer. The current screen
    // has no customer lookup/API, so do not create a misleading record.
    if (!isQuick) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('التعاملات النقدية تتطلب اختيار زبون مسجل؛ الحفظ ينتظر ربط الزبائن بالـ Backend.')));
      return;
    }
    // Large transactions need server-side USD-equivalent checks and identity.
    // Until that exists, block quick-mode saves rather than bypassing KYC.
    if ((inputCurrency == 'USD' && amount >= 5000) ||
        (outputCurrency == 'USD' && result >= 5000)) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('العمليات الكبيرة تتطلب التحقق من الزبون عبر Backend قبل الحفظ.')));
      return;
    }
    if (saving) return;
    setState(() => saving = true);
    try {
      // Demo-only store. This does NOT post financial movements to PostgreSQL.
      final record = ExchangeDraftRecord(number: ExchangeDraftStore.allocateNumber(),
        timestamp: DateTime.now(), mode: 'سريعة', operation: operation,
        pair: selectedPair, amount: amount, rate: rate,
        reverse: reverseCalculation, result: result);
      ExchangeDraftStore.records.add(record);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
        'تم حفظ الحركة #${record.number} مؤقتاً في التطبيق، وليس في قاعدة البيانات.')));
      if (printReceipt) {
        try {
          final pdf = await buildReceipt(record);
          if (!mounted) return;
          final opened = await Printing.layoutPdf(onLayout: (_) async => pdf);
          if (!mounted) return;
          if (!opened) {
            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
              content: Text('الحركة محفوظة مؤقتاً، لكن الطباعة لم تكتمل.')));
          }
        } catch (e) {
          if (!mounted) return;
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text('الحركة محفوظة مؤقتاً، وتعذرت الطباعة: $e')));
        }
      }
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  Future<Uint8List> buildReceipt(ExchangeDraftRecord r) async {
    final doc = pw.Document();
    doc.addPage(pw.Page(pageFormat: PdfPageFormat.a5,
      build: (_) => pw.Column(crossAxisAlignment: pw.CrossAxisAlignment.start,
        children: [
          pw.Center(child: pw.Text('FinEx', style: pw.TextStyle(fontSize: 28,
            fontWeight: pw.FontWeight.bold))),
          pw.Center(child: pw.Text('EXCHANGE RECEIPT - TEMPORARY DRAFT')),
          pw.Divider(),
          pw.Text('Reference: ${r.number}'),
          pw.Text('Date: ${r.timestamp.toLocal()}'),
          pw.Text('Mode: Quick'),
          pw.Text('Operation: ${r.operation == 'شراء' ? 'Buy' : 'Sell'}'),
          pw.Text('Currency pair: ${r.pair}'),
          pw.SizedBox(height: 15),
          pw.Text('Received amount: ${r.amount.toStringAsFixed(2)} ${r.inputCurrency}'),
          pw.Text('Exchange rate: ${r.rate.toStringAsFixed(2)}'),
          pw.Text('Calculation: ${r.amount.toStringAsFixed(2)} '
            '${r.reverse ? '/' : 'x'} ${r.rate.toStringAsFixed(2)}'),
          pw.Divider(),
          pw.Text('Final amount: ${r.result.toStringAsFixed(2)} ${r.outputCurrency}',
            style: pw.TextStyle(fontSize: 17, fontWeight: pw.FontWeight.bold)),
          pw.SizedBox(height: 18),
          pw.Text('NOT AN OFFICIAL RECEIPT - NOT POSTED TO DATABASE',
            style: const pw.TextStyle(fontSize: 9)),
        ],
      ),
    ));
    return doc.save();
  }

  void adjustAmount(int direction) {
    final next = amount + direction;
    if (!next.isFinite || next < 0) return;
    setState(() => amountController.text = next.toStringAsFixed(next == next.roundToDouble() ? 0 : 2));
  }

  void adjustRate(int direction) {
    // Work in integer hundredths to avoid floating-point rounding drift.
    final currentHundredths = (rate * 100).round();
    final next = currentHundredths + direction;
    if (next < 1) return;
    setState(() => rateController.text = (next / 100).toStringAsFixed(2));
  }

  Widget buildModeTab(String title, bool quick) {
    final selected = isQuick == quick;
    return Expanded(
      child: InkWell(
        onTap: () => setState(() => isQuick = quick),
        borderRadius: BorderRadius.circular(12),
        child: Container(
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(vertical: 15, horizontal: 5),
          decoration: BoxDecoration(
            color: selected ? gold : Colors.white,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: selected ? gold : const Color(0xFFE1E5EB)),
          ),
          child: Text(title, textAlign: TextAlign.center,
            style: const TextStyle(fontWeight: FontWeight.bold, color: navy, fontSize: 14)),
        ),
      ),
    );
  }

  Widget buildPairButton(String pair) {
    final selected = selectedPair == pair;
    return InkWell(
      onTap: () => setState(() {
        selectedPair = pair;
        rateController.clear();
        tradedCurrency = pair.split('/')[0];
      }),
      child: Container(
        alignment: Alignment.center,
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 16),
        decoration: BoxDecoration(
          color: selected ? gold.withValues(alpha: 0.18) : Colors.white,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: selected ? gold : const Color(0xFFE1E5EB),
            width: selected ? 2 : 1),
        ),
        child: Text(pair, style: const TextStyle(fontSize: 15,
          fontWeight: FontWeight.bold, color: navy)),
      ),
    );
  }

  Widget buildCurrencyDirection() {
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('العملة التي تريد ${operation == 'شراء' ? 'شراءها من الزبون' : 'بيعها للزبون'}',
        textAlign: TextAlign.right,
        style: const TextStyle(fontWeight: FontWeight.bold, color: navy)),
      const SizedBox(height: 8),
      Row(children: [
        Expanded(child: ChoiceChip(
          label: Text('$operation $baseCurrency'),
          selected: tradedCurrency == baseCurrency,
          selectedColor: gold,
          onSelected: (_) => setState(() => tradedCurrency = baseCurrency),
        )),
        const SizedBox(width: 10),
        Expanded(child: ChoiceChip(
          label: Text('$operation $quoteCurrency'),
          selected: tradedCurrency == quoteCurrency,
          selectedColor: gold,
          onSelected: (_) => setState(() => tradedCurrency = quoteCurrency),
        )),
      ]),
      const SizedBox(height: 8),
      Text('المبلغ المستلم: $inputCurrency   •   المبلغ المدفوع: $outputCurrency',
        textAlign: TextAlign.right,
        style: const TextStyle(color: navy, fontSize: 12)),
    ]);
  }

  Widget buildInput(String label, TextEditingController controller,
      {required String suffix, required VoidCallback increment, required VoidCallback decrement}) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Text(label, style: const TextStyle(fontWeight: FontWeight.bold, color: navy)),
        const SizedBox(height: 8),
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: controller,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                  TextInputFormatter.withFunction((oldValue, newValue) {
                    if (RegExp(r'^\d*(?:\.\d*)?$').hasMatch(newValue.text)) return newValue;
                    return oldValue;
                  }),
                ],
                onChanged: (_) => setState(() {}),
                textAlign: TextAlign.center,
                decoration: InputDecoration(
                  hintText: '0.00', suffixText: suffix,
                  filled: true, fillColor: Colors.white,
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
                ),
              ),
            ),
            const SizedBox(width: 8),
            Container(
              decoration: BoxDecoration(
                color: Colors.white,
                border: Border.all(color: const Color(0xFFE1E5EB)),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Column(
                children: [
                  IconButton(
                    tooltip: 'زيادة $label',
                    constraints: const BoxConstraints(minWidth: 44, minHeight: 34),
                    padding: EdgeInsets.zero,
                    icon: const Icon(Icons.keyboard_arrow_up, color: navy),
                    onPressed: increment,
                  ),
                  const SizedBox(width: 36, child: Divider(height: 1)),
                  IconButton(
                    tooltip: 'تنزيل $label',
                    constraints: const BoxConstraints(minWidth: 44, minHeight: 34),
                    padding: EdgeInsets.zero,
                    icon: const Icon(Icons.keyboard_arrow_down, color: navy),
                    onPressed: decrement,
                  ),
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('شراء / بيع العملات', style: TextStyle(fontWeight: FontWeight.bold)),
        centerTitle: true, backgroundColor: navy, foregroundColor: Colors.white,
        actions: [IconButton(tooltip: 'السجل المؤقت', icon: const Icon(Icons.history),
          onPressed: () => Navigator.push(context, MaterialPageRoute(
            builder: (_) => const ExchangeDraftArchiveScreen())))],
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Row(children: [
            buildModeTab('تعاملات سريعة', true),
            const SizedBox(width: 12),
            buildModeTab('تعاملات نقدية', false),
          ]),
          const SizedBox(height: 25),
          const Text('شراء وبيع العملات', textAlign: TextAlign.right,
            style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold, color: navy)),
          const SizedBox(height: 20),
          Row(children: [
            Expanded(child: _operationButton('شراء')),
            const SizedBox(width: 12),
            Expanded(child: _operationButton('بيع')),
          ]),
          const SizedBox(height: 25),
          const Text('اختر زوج العملات', textAlign: TextAlign.right,
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: navy)),
          const SizedBox(height: 15),
          GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            itemCount: pairs.length,
            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: 2, childAspectRatio: 2.7,
              crossAxisSpacing: 12, mainAxisSpacing: 12),
            itemBuilder: (context, index) => buildPairButton(pairs[index]),
          ),
          const SizedBox(height: 18),
          buildCurrencyDirection(),
          const SizedBox(height: 25),
          if (!isQuick) ...[
            const Text('اسم الزبون المسجل', textAlign: TextAlign.right,
              style: TextStyle(fontWeight: FontWeight.bold, color: navy)),
            const SizedBox(height: 8),
            TextField(
              readOnly: true,
              onTap: () => ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(content: Text('سيتم عرض الزبائن المسجلين بعد ربط Backend.'))),
              decoration: InputDecoration(
                hintText: 'اضغط لاختيار زبون مسجل',
                prefixIcon: const Icon(Icons.person_search),
                filled: true, fillColor: Colors.white,
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
              ),
            ),
            const SizedBox(height: 20),
          ],
          buildInput('المبلغ المقبوض ($inputCurrency)', amountController, suffix: inputCurrency,
            increment: () => adjustAmount(1), decrement: () => adjustAmount(-1)),
          const SizedBox(height: 8),
          Center(child: Column(children: [
            Text(reverseCalculation ? '÷' : '×',
              style: const TextStyle(color: navy, fontSize: 34, fontWeight: FontWeight.bold)),
            const Text('عملية الحساب تلقائية ولا يمكن تغييرها',
              style: TextStyle(color: Colors.grey, fontSize: 11)),
          ])),
          const SizedBox(height: 8),
          buildInput('سعر الصرف', rateController, suffix: quoteCurrency,
            increment: () => adjustRate(1), decrement: () => adjustRate(-1)),
          const SizedBox(height: 15),
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: const Color(0xFFE1E5EB)),
            ),
            child: Column(children: [
              const Text('تفاصيل الحساب', style: TextStyle(color: Colors.grey)),
              const SizedBox(height: 12),
              Text(validCalculation
                ? '${amount.toStringAsFixed(2)} $inputCurrency  ${reverseCalculation ? '÷' : '×'}  ${rateController.text.trim()}  ='
                : 'أدخل المبلغ وسعر الصرف',
                textAlign: TextAlign.center,
                style: const TextStyle(color: navy, fontSize: 17, fontWeight: FontWeight.w600)),
              const SizedBox(height: 12),
              Text(validCalculation ? '${result.toStringAsFixed(2)} $outputCurrency' : '—',
                style: const TextStyle(color: navy, fontSize: 24, fontWeight: FontWeight.bold)),
            ]),
          ),
          const SizedBox(height: 25),
          Row(children: [
            Expanded(child: ElevatedButton.icon(
              onPressed: saving ? null : () => saveTransaction(printReceipt: false),
              icon: const Icon(Icons.save_outlined), label: const Text('حفظ'),
              style: ElevatedButton.styleFrom(backgroundColor: gold,
                foregroundColor: navy, padding: const EdgeInsets.symmetric(vertical: 15)))),
            const SizedBox(width: 10),
            Expanded(child: ElevatedButton.icon(
              onPressed: saving ? null : () => saveTransaction(printReceipt: true),
              icon: const Icon(Icons.print_outlined), label: const Text('حفظ وطباعة'),
              style: ElevatedButton.styleFrom(backgroundColor: gold,
                foregroundColor: navy, padding: const EdgeInsets.symmetric(vertical: 15)))),
          ]),
          const SizedBox(height: 15),
          const Text('الحفظ الحالي مؤقت داخل التطبيق فقط ويختفي عند إغلاقه بالكامل. الطباعة مسودة غير رسمية. الحفظ المالي الحقيقي وربط الزبائن والصندوق والأرشيف الدائم ينتظر Backend.',
            textAlign: TextAlign.center,
            style: TextStyle(fontSize: 12, color: Colors.grey)),
        ],
      ),
    );
  }

  Widget _operationButton(String value) {
    final selected = operation == value;
    return ElevatedButton(
      onPressed: () => setState(() {
        operation = value;
        rateController.clear();
      }),
      style: ElevatedButton.styleFrom(
        backgroundColor: selected ? gold : Colors.white,
        foregroundColor: navy,
        padding: const EdgeInsets.symmetric(vertical: 17),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
      ),
      child: Text(value, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
    );
  }
}
