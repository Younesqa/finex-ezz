import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';
import 'exchange_rates_store.dart';

// Fill these values from the manager's company settings API later.
class FinExReceiptSettings {
  static String companyName = 'FinEx';
  static String? logoAssetPath;
  static String? branchName;
  static String? employeeName;
}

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
              '${r.reverse ? '÷' : '×'} ${r.rate.toStringAsFixed(4)} '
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
  final resultController = TextEditingController();
  late bool isQuick;
  String operation = 'شراء';
  String selectedPair = 'USD/ILS';
  // Special case: selling USD/JOD accepts JOD and converts to USD.
  bool saving = false;
  Map<String, ExchangeRateEntry> dashboardRates = {};
  bool loadingRates = true;

  final List<String> pairs = [
    'USD/ILS', 'JOD/ILS', 'EUR/ILS',
    'USD/JOD', 'EUR/USD', 'EUR/JOD',
  ];

  @override
  void initState() {
    super.initState();
    isQuick = widget.isQuick;
    loadDashboardRate();
  }

  Future<void> loadDashboardRate() async {
    final rates = await ExchangeRatesStore.load();
    if (!mounted) return;
    setState(() {
      dashboardRates = rates;
      loadingRates = false;
      applyDashboardRate();
    });
  }

  void applyDashboardRate() {
    final entry = dashboardRates[selectedPair];
    final value = operation == 'شراء' ? entry?.buy : entry?.sell;
    rateController.text = value == null ? '' : value.toStringAsFixed(4);
    updateResultFromRate();
  }

  double get amount => double.tryParse(amountController.text.trim()) ?? 0;
  double get rate => double.tryParse(rateController.text.trim()) ?? 0;
  double get result {
    final manual = double.tryParse(resultController.text.trim());
    if (manual != null && manual.isFinite && manual > 0 && amount > 0 && rate > 0) {
      return manual;
    }
    return rate > 0 ? (reverseCalculation ? amount / rate : amount * rate) : 0;
  }

  void updateResultFromRate() {
    final computed = amount > 0 && rate > 0 && rate.isFinite
        ? (reverseCalculation ? amount / rate : amount * rate) : 0.0;
    resultController.text = computed.isFinite && computed > 0
        ? computed.toStringAsFixed(2) : '';
  }

  void updateRateFromResult() {
    final desired = double.tryParse(resultController.text.trim());
    if (desired == null || !desired.isFinite || desired <= 0 || amount <= 0) {
      setState(() {});
      return;
    }
    final effective = reverseCalculation ? amount / desired : desired / amount;
    if (!effective.isFinite || effective <= 0) return;
    final precise = effective.toStringAsFixed(8);
    final compact = precise.replaceFirst(RegExp(r'0+$'), '').replaceFirst(RegExp(r'\.$'), '');
    final decimalPlaces = compact.contains('.') ? compact.split('.')[1].length : 0;
    setState(() => rateController.text = effective.toStringAsFixed(decimalPlaces < 4 ? 4 : decimalPlaces));
  }

  void adjustResult(int direction) {
    final current = double.tryParse(resultController.text.trim()) ?? 0;
    final next = current + direction;
    if (!next.isFinite || next <= 0) return;
    resultController.text = next.toStringAsFixed(2);
    updateRateFromResult();
  }
  String get baseCurrency => selectedPair.split('/')[0];
  String get quoteCurrency => selectedPair.split('/')[1];
  bool get reverseCalculation => selectedPair == 'USD/JOD' && operation == 'بيع';
  String get inputCurrency => reverseCalculation ? quoteCurrency : baseCurrency;
  String get outputCurrency => reverseCalculation ? baseCurrency : quoteCurrency;
  bool get validCalculation => amount > 0 && amount.isFinite && rate > 0 && rate.isFinite;

  @override
  void dispose() {
    amountController.dispose();
    rateController.dispose();
    resultController.dispose();
    super.dispose();
  }

  Future<void> _showApprovalPreparation({required bool knownLarge}) async {
    String customerReference = '';
    String notes = '';
    final form = GlobalKey<FormState>();
    await showDialog<void>(context: context, builder: (ctx) => AlertDialog(
      title: Text(knownLarge ? 'طلب موافقة المدير' : 'التحقق قبل تنفيذ العملية'),
      content: SingleChildScrollView(child: Form(key: form, child: Column(
        mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('$operation • ${isQuick ? 'سريعة' : 'نقدية'} • $selectedPair'),
          Text('${amount.toStringAsFixed(2)} $inputCurrency / ${result.toStringAsFixed(2)} $outputCurrency'),
          const SizedBox(height: 12),
          Text(knownLarge ? 'بلغت العملية 5,000 دولار أو أكثر. يلزم زبون مسجل وموافقة المدير.' :
            'يتحقق الخادم من القيمة بالدولار. عند بلوغ 5,000 دولار يلزم زبون مسجل وموافقة المدير.'),
          const SizedBox(height: 12),
          TextFormField(decoration: const InputDecoration(labelText: 'مرجع الزبون المسجل (مؤقت)', border: OutlineInputBorder()),
            onChanged: (v) => customerReference = v.trim(),
            validator: (_) => (knownLarge || !isQuick) && customerReference.isEmpty ? 'أدخل مرجع الزبون' : null),
          const SizedBox(height: 12),
          TextFormField(decoration: const InputDecoration(labelText: 'سبب العملية / الملاحظات', border: OutlineInputBorder()),
            maxLines: 2, onChanged: (v) => notes = v.trim()),
          const SizedBox(height: 12),
          const Text('واجهة تجهيز فقط: اختيار الزبون والتحقق وإرسال الطلب ينتظر ربط Backend. لا تتغير الأرصدة.', style: TextStyle(color: Colors.deepOrange)),
        ],
      ))),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('إلغاء')),
        FilledButton(onPressed: () {
          if (!form.currentState!.validate()) return;
          // TODO Backend: submit customerReference, notes and transaction details;
          // display pending/approved/rejected only from verified server response.
          Navigator.pop(ctx);
          if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
            'لم يُرسل الطلب: Backend غير متصل. ${notes.isNotEmpty ? 'تم إدخال ملاحظات في النموذج.' : ''}')));
        }, child: Text(knownLarge ? 'تجهيز طلب الموافقة' : 'التحقق من العملية')),
      ],
    ));
  }

  Future<void> saveTransaction({required bool printReceipt}) async {
    if (!validCalculation || !result.isFinite || result <= 0) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('أدخل مبلغاً وسعر صرف صحيحين أكبر من صفر')));
      return;
    }
    // The server must value both legs using official accounting rates.
    // No non-USD estimate is treated as an authorization decision.
    final knownLarge = (inputCurrency == 'USD' && amount >= 5000) ||
        (outputCurrency == 'USD' && result >= 5000);
    if (knownLarge || !isQuick || (inputCurrency != 'USD' && outputCurrency != 'USD')) {
      await _showApprovalPreparation(knownLarge: knownLarge);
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
          await printDraftReceipt(record);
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

  Future<Uint8List> buildReceipt(ExchangeDraftRecord r,
      PdfPageFormat paper) async {
    final doc = pw.Document();
    pw.Font? ar;
    pw.Font? arBold;
    try {
      ar = await PdfGoogleFonts.notoNaskhArabicRegular();
      arBold = await PdfGoogleFonts.notoNaskhArabicBold();
    } catch (_) {
      // Print English labels when offline fonts are unavailable.
    }
    final arabic = ar != null && arBold != null;
    final regular = ar ?? pw.Font.helvetica();
    final bold = arBold ?? pw.Font.helveticaBold();
    pw.MemoryImage? logo;
    if (FinExReceiptSettings.logoAssetPath != null) {
      try {
        final data = await rootBundle.load(FinExReceiptSettings.logoAssetPath!);
        logo = pw.MemoryImage(data.buffer.asUint8List());
      } catch (_) {}
    }
    final base = r.pair.split('/')[0];
    final quote = r.pair.split('/')[1];
    final bought = r.operation == 'شراء' ? base : quote;
    final sold = r.operation == 'شراء' ? quote : base;
    final receives = r.operation == 'شراء'
      ? '${r.amount.toStringAsFixed(2)} ${r.inputCurrency}'
      : '${r.result.toStringAsFixed(2)} ${r.outputCurrency}';
    final pays = r.operation == 'شراء'
      ? '${r.result.toStringAsFixed(2)} ${r.outputCurrency}'
      : '${r.amount.toStringAsFixed(2)} ${r.inputCurrency}';
    pw.Widget field(String arLabel, String enLabel, String value,
        {bool important = false}) => pw.Padding(
      padding: const pw.EdgeInsets.symmetric(vertical: 5),
      child: pw.Row(mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
        children: [
          pw.Expanded(child: pw.Text(arabic ? arLabel : enLabel,
            textDirection: arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr,
            style: pw.TextStyle(font: regular, fontSize: 10))),
          pw.SizedBox(width: 8),
          pw.Text(value, style: pw.TextStyle(font: bold,
            fontSize: important ? 14 : 10)),
        ]));
    doc.addPage(pw.Page(
      pageFormat: paper,
      margin: const pw.EdgeInsets.all(16),
      build: (_) => pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.stretch,
        mainAxisSize: pw.MainAxisSize.min,
        children: [
          if (logo != null) pw.Center(child: pw.Image(logo, height: 58)),
          pw.Center(child: pw.Text(
            // Without an Arabic font, avoid broken glyphs.
            arabic ? FinExReceiptSettings.companyName : 'FinEx',
            textDirection: arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr,
            style: pw.TextStyle(font: bold, fontSize: 18))),
          pw.Center(child: pw.Text('FinEx - Exchange Management',
            style: pw.TextStyle(font: regular, fontSize: 9))),
          pw.SizedBox(height: 8),
          pw.Center(child: pw.Text(arabic ? 'سند صرف - نسخة عرض' : 'EXCHANGE RECEIPT - DEMO',
            textDirection: arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr,
            style: pw.TextStyle(font: bold, fontSize: 12))),
          pw.Divider(),
          field('رقم السند', 'Reference', 'DEMO-${r.number.toString().padLeft(5, '0')}'),
          field('التاريخ', 'Date',
            '${r.timestamp.year}-${r.timestamp.month.toString().padLeft(2, '0')}-${r.timestamp.day.toString().padLeft(2, '0')}'),
          field('العملية', 'Operation', '${r.operation == 'شراء' ? 'BUY' : 'SELL'} ${r.pair}'),
          field('العملة المشتراة', 'Bought currency', bought),
          field('العملة المباعة', 'Sold currency', sold),
          field('المبلغ المدخل', 'Entered amount', '${r.amount.toStringAsFixed(2)} ${r.inputCurrency}'),
          field('سعر الصرف النهائي', 'Final exchange rate', r.rate.toStringAsFixed(6)),
          pw.Divider(),
          field('الشركة تستلم', 'Company receives', receives),
          field('الشركة تدفع', 'Company pays', pays, important: true),
          pw.Divider(),
          if (FinExReceiptSettings.branchName?.isNotEmpty == true)
            field('الفرع', 'Branch', FinExReceiptSettings.branchName!),
          if (FinExReceiptSettings.employeeName?.isNotEmpty == true)
            field('الموظف', 'Employee', FinExReceiptSettings.employeeName!),
          pw.SizedBox(height: 12),
          pw.Center(child: pw.Text(
            arabic ? 'نسخة عرض فقط - غير محفوظة في قاعدة البيانات وليست سنداً رسمياً'
              : 'DEMO ONLY - NOT POSTED TO DATABASE - NOT OFFICIAL',
            textAlign: pw.TextAlign.center,
            textDirection: arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr,
            style: pw.TextStyle(font: regular, fontSize: 8))),
        ],
      ),
    ));
    return doc.save();
  }

  Future<void> printDraftReceipt(ExchangeDraftRecord record) async {
    final paper = await showDialog<PdfPageFormat>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('حجم ورقة الطباعة'),
        content: const Text('اختر حجم الورقة المناسب لطابعتك.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext),
            child: const Text('إلغاء')),
          TextButton(onPressed: () => Navigator.pop(dialogContext, PdfPageFormat.a4),
            child: const Text('A4')),
          TextButton(onPressed: () => Navigator.pop(dialogContext,
              PdfPageFormat(80 * PdfPageFormat.mm, 200 * PdfPageFormat.mm)),
            child: const Text('إيصال 80mm')),
        ],
      ),
    );
    if (paper == null || !mounted) return;
    final pdf = await buildReceipt(record, paper);
    if (!mounted) return;
    final ok = await Printing.layoutPdf(onLayout: (_) async => pdf,
      format: paper);
    if (!ok && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('الحفظ التجريبي تم، لكن الطباعة لم تكتمل')));
    }
  }

  void adjustAmount(int direction) {
    final next = amount + direction;
    if (!next.isFinite || next < 0) return;
    setState(() {
      amountController.text = next.toStringAsFixed(next == next.roundToDouble() ? 0 : 2);
      updateResultFromRate();
    });
  }

  void adjustRate(int direction) {
    // Work in integer hundredths to avoid floating-point rounding drift.
    final next = ((rate * 10000).round() + direction * 100);
    if (next < 1) return;
    setState(() {
      rateController.text = (next / 10000).toStringAsFixed(4);
      updateResultFromRate();
    });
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
        applyDashboardRate();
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

  // The first currency in the pair is the traded/base currency.
  // Buy: company receives base and pays quote.
  // Sell: company pays base and receives quote.
  Widget buildCurrencyDirection() {
    final bought = operation == 'شراء' ? baseCurrency : quoteCurrency;
    final sold = operation == 'شراء' ? quoteCurrency : baseCurrency;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFFE1E5EB)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('تفاصيل العملية تلقائياً', textAlign: TextAlign.right,
          style: TextStyle(fontWeight: FontWeight.bold, color: navy)),
        const SizedBox(height: 8),
        Text('الشركة تشتري: $bought', textAlign: TextAlign.right),
        const SizedBox(height: 4),
        Text('الشركة تبيع: $sold', textAlign: TextAlign.right),
      ]),
    );
  }

  Widget buildInput(String label, TextEditingController controller,
      {required String suffix, required VoidCallback increment, required VoidCallback decrement, bool isResult = false}) {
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
                onChanged: (_) {
                  if (isResult) {
                    updateRateFromResult();
                  } else {
                    setState(updateResultFromRate);
                  }
                },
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
          buildInput('المبلغ', amountController, suffix: inputCurrency,
            increment: () => adjustAmount(1), decrement: () => adjustAmount(-1)),
          const SizedBox(height: 8),
          Center(child: Text(reverseCalculation ? '÷' : '×',
            style: const TextStyle(color: navy, fontSize: 30, fontWeight: FontWeight.bold))),
          const SizedBox(height: 8),
          buildInput('سعر الصرف', rateController, suffix: quoteCurrency,
            increment: () => adjustRate(1), decrement: () => adjustRate(-1)),
          const SizedBox(height: 6),
          Text(
            loadingRates ? 'جاري تحميل السعر المعتمد...' :
              dashboardRates[selectedPair] == null
                ? 'لا يوجد سعر معتمد لهذا الزوج في قائمة الأسعار. أدخل السعر يدوياً للعرض التجريبي.'
                : 'السعر الافتراضي من قائمة الأسعار (${operation == 'شراء' ? 'شراء' : 'بيع'}). يمكنك تعديله لهذه العملية فقط.',
            textAlign: TextAlign.right,
            style: const TextStyle(fontSize: 12, color: Colors.blueGrey),
          ),
          const SizedBox(height: 15),
          buildInput('الناتج النهائي', resultController, suffix: outputCurrency,
            increment: () => adjustResult(1), decrement: () => adjustResult(-1),
            isResult: true),
          const SizedBox(height: 12),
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
        applyDashboardRate();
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
