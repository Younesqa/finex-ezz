import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

import 'services/branch_service.dart';
import 'services/customer_service.dart';
import 'session_context.dart';
import 'transfer_store.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class OutgoingTransferScreen extends StatefulWidget {
  const OutgoingTransferScreen({super.key});

  @override
  State<OutgoingTransferScreen> createState() => _OutgoingTransferScreenState();
}

class _OutgoingTransferScreenState extends State<OutgoingTransferScreen> {
  final formKey = GlobalKey<FormState>();

  final sender = TextEditingController();
  final recipient = TextEditingController();
  final senderCity = TextEditingController();
  final recipientCity = TextEditingController();
  final recipientPhone = TextEditingController();
  final amount = TextEditingController();
  final notes = TextEditingController();

  String currency = 'ILS';
  int? receivingBranchId;
  bool senderVerified = false;
  final CustomerService _customerService = CustomerService();
  bool _submitting = false;
  bool _branchesLoading = true;
  String? _branchLoadError;

  double get enteredAmount => double.tryParse(amount.text.trim()) ?? 0;

  double get fee => demoFee(currency, enteredAmount);

  @override
  void initState() {
    super.initState();
    _loadBranches();
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(force: true);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = error.toString());
    } finally {
      if (mounted) setState(() => _branchesLoading = false);
    }
  }

  BranchRecord? get _selectedReceivingBranch {
    for (final branch in BranchDirectory.records.value) {
      if (branch.id == receivingBranchId && branch.active) return branch;
    }
    return null;
  }

  @override
  void dispose() {
    for (final controller in [
      sender,
      recipient,
      senderCity,
      recipientCity,
      recipientPhone,
      amount,
      notes,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  InputDecoration decoration(String hint) {
    return InputDecoration(
      hintText: hint,
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 15),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: Color(0xFFDCE2EB)),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: Color(0xFFDCE2EB)),
      ),
    );
  }

  Widget field(
    String label,
    TextEditingController controller, {
    String? hint,
    TextInputType? type,
    bool required = true,
    bool readOnly = false,
    VoidCallback? onTap,
    List<TextInputFormatter>? inputFormatters,
    String? Function(String?)? validator,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 17),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            label,
            textAlign: TextAlign.right,
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 7),
          TextFormField(
            controller: controller,
            readOnly: readOnly,
            onTap: onTap,
            keyboardType: type,
            inputFormatters: inputFormatters,
            textDirection: TextDirection.rtl,
            textAlign: TextAlign.right,
            onChanged: (_) => setState(() {}),
            validator:
                validator ??
                (value) {
                  if (required && (value == null || value.trim().isEmpty)) {
                    return 'هذا الحقل مطلوب';
                  }
                  return null;
                },
            decoration: decoration(hint ?? label),
          ),
        ],
      ),
    );
  }

  Future<void> _selectSender() async {
    if (!FinExSession.hasPermission('view_customers')) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('ليس لديك صلاحية عرض الزبائن لاختيار المرسل.'),
        ),
      );
      return;
    }
    late final List<CustomerModel> customers;
    try {
      customers = await _customerService.getCustomers(isActive: true);
    } on Exception catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(error.toString())));
      }
      return;
    }
    if (!mounted) return;
    if (customers.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('لا يوجد زبائن نشطون لاختيارهم.')),
      );
      return;
    }
    final selected = await showDialog<CustomerModel>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار المرسل'),
        content: SizedBox(
          width: double.maxFinite,
          child: ListView.builder(
            shrinkWrap: true,
            itemCount: customers.length,
            itemBuilder: (_, index) => ListTile(
              title: Text(customers[index].fullNameAr ?? 'بلا اسم'),
              subtitle: Text('رقم الزبون: ${customers[index].customerId}'),
              onTap: () => Navigator.pop(dialogContext, customers[index]),
            ),
          ),
        ),
      ),
    );
    if (!mounted || selected == null) return;
    setState(() {
      sender.text = selected.fullNameAr ?? '';
      senderCity.text = selected.city ?? '';
      senderVerified = true;
    });
  }

  Future<void> submit() async {
    if (_submitting || !formKey.currentState!.validate()) return;
    final selectedBranch = _selectedReceivingBranch;
    if (selectedBranch == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('اختر فرع استلام نشطاً من القائمة')),
      );
      return;
    }
    if (!senderVerified) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('اختر مرسلاً من قائمة الزبائن أولاً.')),
      );
      return;
    }
    if (enteredAmount <= 0 || !enteredAmount.isFinite) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('أدخل مبلغاً صحيحاً أكبر من صفر')),
      );
      return;
    }

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد إرسال الحوالة', textAlign: TextAlign.right),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _confirmLine('المرسل', sender.text.trim()),
            _confirmLine('المستفيد', recipient.text.trim()),
            _confirmLine('مدينة المستفيد', recipientCity.text.trim()),
            _confirmLine('فرع الاستلام', selectedBranch.name),
            _confirmLine(
              'المبلغ',
              '${enteredAmount.toStringAsFixed(2)} $currency',
            ),
            _confirmLine(
              'العمولة التجريبية',
              '${fee.toStringAsFixed(2)} $currency',
            ),
            _confirmLine(
              'الإجمالي',
              '${(enteredAmount + fee).toStringAsFixed(2)} $currency',
            ),
            const SizedBox(height: 12),
            const Text('هل تريد تأكيد إصدار هذه الحوالة التجريبية؟'),
            const SizedBox(height: 8),
            const Text(
              'تنبيه: هذا إصدار تجريبي داخل التطبيق، وليس حوالة مالية حقيقية.',
              style: TextStyle(color: Colors.redAccent, fontSize: 12),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: _gold,
              foregroundColor: _navy,
            ),
            child: const Text('تأكيد الإصدار التجريبي'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    setState(() => _submitting = true);
    try {
      // DEMO ONLY: random local reference, not a backend-issued unique identifier.
      final random = Random.secure();
      String hex(int count) => List.generate(
        count,
        (_) => random.nextInt(16).toRadixString(16),
      ).join().toUpperCase();
      final reference = 'DEMO-FX-${hex(20)}';
      final verificationToken = hex(32);
      final record = TransferRecord(
        number: reference,
        sender: sender.text.trim(),
        recipient: recipient.text.trim(),
        senderCity: senderCity.text.trim(),
        recipientCity: recipientCity.text.trim(),
        recipientPhone: recipientPhone.text.trim(),
        currency: currency,
        notes: notes.text.trim(),
        method: 'استلام نقدي من فرع',
        receivingBranchId: selectedBranch.id.toString(),
        receivingBranchName: selectedBranch.name,
        amount: enteredAmount,
        fee: fee,
        createdAt: DateTime.now(),
      );
      transferRecords.value = [...transferRecords.value, record];
      if (!mounted) return;
      await _showIssuedTransfer(record, verificationToken);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  // Replace this with the company settings returned by the backend.
  static const String _demoCompanyName = 'FinEx';

  String _qrPayload(TransferRecord record, String token) =>
      'FINEX-DEMO:${record.number}:$token';

  Future<Uint8List> _createTransferPdf(
    TransferRecord record,
    String token,
    PdfPageFormat format,
  ) async {
    final doc = pw.Document();
    final arabic = await PdfGoogleFonts.notoNaskhArabicRegular();
    final arabicBold = await PdfGoogleFonts.notoNaskhArabicBold();

    pw.Widget item(String title, String value, {bool strong = false}) =>
        pw.Padding(
          padding: const pw.EdgeInsets.symmetric(vertical: 5),
          child: pw.Row(
            mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
            children: [
              pw.Expanded(
                child: pw.Text(
                  value,
                  textDirection: pw.TextDirection.rtl,
                  style: pw.TextStyle(
                    font: strong ? arabicBold : arabic,
                    fontSize: strong ? 12 : 10,
                  ),
                ),
              ),
              pw.SizedBox(width: 10),
              pw.Text(
                title,
                textDirection: pw.TextDirection.rtl,
                style: pw.TextStyle(font: arabicBold, fontSize: 10),
              ),
            ],
          ),
        );

    doc.addPage(
      pw.Page(
        pageFormat: format,
        margin: const pw.EdgeInsets.all(16),
        build: (_) => pw.Column(
          crossAxisAlignment: pw.CrossAxisAlignment.stretch,
          mainAxisSize: pw.MainAxisSize.min,
          children: [
            pw.Center(
              child: pw.Text(
                _demoCompanyName,
                style: pw.TextStyle(font: arabicBold, fontSize: 19),
              ),
            ),
            pw.Center(
              child: pw.Text(
                'سند حوالة داخلية - تجريبي',
                textDirection: pw.TextDirection.rtl,
                style: pw.TextStyle(font: arabicBold, fontSize: 13),
              ),
            ),
            pw.SizedBox(height: 10),
            pw.Row(
              mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
              children: [
                pw.Expanded(
                  child: pw.Column(
                    crossAxisAlignment: pw.CrossAxisAlignment.start,
                    children: [
                      pw.Text(
                        'رقم الحوالة',
                        style: pw.TextStyle(font: arabicBold, fontSize: 10),
                        textDirection: pw.TextDirection.rtl,
                      ),
                      pw.Text(
                        record.number,
                        style: pw.TextStyle(
                          font: pw.Font.helveticaBold(),
                          fontSize: 9,
                        ),
                      ),
                    ],
                  ),
                ),
                pw.BarcodeWidget(
                  barcode: pw.Barcode.qrCode(),
                  data: _qrPayload(record, token),
                  width: 75,
                  height: 75,
                ),
              ],
            ),
            pw.Divider(),
            item('المرسل', record.sender),
            item('مدينة المرسل', record.senderCity),
            item('المستفيد', record.recipient),
            item('هاتف المستفيد', record.recipientPhone),
            item('مدينة المستفيد', record.recipientCity),
            item('فرع الاستلام', record.receivingBranchName ?? '-'),
            item(
              'المبلغ',
              '${record.amount.toStringAsFixed(2)} ${record.currency}',
            ),
            item(
              'العمولة',
              '${record.fee.toStringAsFixed(2)} ${record.currency}',
            ),
            pw.Divider(),
            item(
              'الإجمالي',
              '${record.total.toStringAsFixed(2)} ${record.currency}',
              strong: true,
            ),
            pw.SizedBox(height: 12),
            pw.Text(
              'نسخة تجريبية - غير مسجلة في قاعدة البيانات وغير صالحة للصرف',
              textDirection: pw.TextDirection.rtl,
              textAlign: pw.TextAlign.center,
              style: pw.TextStyle(font: arabic, fontSize: 8),
            ),
          ],
        ),
      ),
    );
    return doc.save();
  }

  Future<void> _printTransfer(TransferRecord record, String token) async {
    final paper = await showDialog<PdfPageFormat>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار ورقة الطباعة'),
        content: const Text('اختر A4 أو إيصال 80mm حسب الطابعة المتصلة.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('إلغاء'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, PdfPageFormat.a4),
            child: const Text('A4'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(
              dialogContext,
              PdfPageFormat(80 * PdfPageFormat.mm, 240 * PdfPageFormat.mm),
            ),
            child: const Text('80mm'),
          ),
        ],
      ),
    );
    if (paper == null || !mounted) return;
    try {
      await Printing.layoutPdf(
        onLayout: (requestedFormat) =>
            _createTransferPdf(record, token, requestedFormat),
        format: paper,
        name: 'FinEx_${record.number}',
      );
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('تعذر فتح الطباعة: $error')));
    }
  }

  Future<void> _showIssuedTransfer(
    TransferRecord record,
    String verificationToken,
  ) async {
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) => AlertDialog(
        title: const Text(
          'تم إنشاء الحوالة التجريبية',
          textAlign: TextAlign.center,
        ),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Text(
                'غير صالحة للصرف حتى ربط Backend',
                style: TextStyle(
                  color: Colors.redAccent,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 10),
              SelectableText(
                record.number,
                textAlign: TextAlign.center,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 10),
              QrImageView(
                data: _qrPayload(record, verificationToken),
                size: 155,
                backgroundColor: Colors.white,
              ),
              const SizedBox(height: 12),
              _confirmLine('المرسل', record.sender),
              _confirmLine('المستفيد', record.recipient),
              _confirmLine('فرع الاستلام', record.receivingBranchName ?? '-'),
              _confirmLine(
                'المبلغ',
                '${record.amount.toStringAsFixed(2)} ${record.currency}',
              ),
              _confirmLine(
                'العمولة',
                '${record.fee.toStringAsFixed(2)} ${record.currency}',
              ),
              _confirmLine(
                'الإجمالي',
                '${record.total.toStringAsFixed(2)} ${record.currency}',
              ),
              const SizedBox(height: 8),
              const Text(
                'QR يحتوي رمز تحقق تجريبياً فقط، دون بيانات شخصية.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 11),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('إغلاق'),
          ),
          ElevatedButton.icon(
            onPressed: () async {
              Navigator.pop(dialogContext);
              await _printTransfer(record, verificationToken);
            },
            icon: const Icon(Icons.print_outlined),
            label: const Text('حفظ وطباعة'),
            style: ElevatedButton.styleFrom(
              backgroundColor: _gold,
              foregroundColor: _navy,
            ),
          ),
        ],
      ),
    );
    if (mounted) Navigator.pop(context);
  }

  Widget _confirmLine(String label, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 5),
    child: Row(
      children: [
        Expanded(child: Text(value, textAlign: TextAlign.left)),
        const SizedBox(width: 12),
        Text(label, style: const TextStyle(fontWeight: FontWeight.bold)),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text(
          'إصدار حوالة',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: Form(
        key: formKey,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const Text(
              'بيانات المرسل',
              textAlign: TextAlign.right,
              style: TextStyle(
                color: _navy,
                fontSize: 17,
                fontWeight: FontWeight.bold,
              ),
            ),

            const SizedBox(height: 12),

            // اختيار المرسل المسجل
            field(
              'اسم المرسل (زبون مسجل)',
              sender,
              hint: 'اختيار زبون من قاعدة البيانات',
              readOnly: true,
              onTap: _selectSender,
            ),

            field(
              'مدينة المرسل',
              senderCity,
              hint: 'تُملأ من بيانات الزبون',
              readOnly: true,
            ),

            const Text(
              'بيانات المستفيد',
              textAlign: TextAlign.right,
              style: TextStyle(
                color: _navy,
                fontSize: 17,
                fontWeight: FontWeight.bold,
              ),
            ),

            const SizedBox(height: 12),

            field('اسم المستفيد', recipient, hint: 'أدخل اسم المستفيد'),

            field('مدينة المستفيد', recipientCity, hint: 'أدخل مدينة المستفيد'),

            field(
              'هاتف المستفيد',
              recipientPhone,
              hint: 'أدخل رقم الهاتف',
              type: TextInputType.phone,
            ),

            const Text(
              'فرع الاستلام',
              textAlign: TextAlign.right,
              style: TextStyle(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 7),
            if (_branchesLoading) const LinearProgressIndicator(),
            if (_branchLoadError != null)
              ListTile(
                title: Text(
                  _branchLoadError!,
                  textDirection: TextDirection.rtl,
                ),
                trailing: IconButton(
                  onPressed: _loadBranches,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            ValueListenableBuilder<List<BranchRecord>>(
              valueListenable: BranchDirectory.records,
              builder: (context, branches, _) {
                final activeBranches = branches
                    .where((branch) => branch.active)
                    .toList();
                return DropdownButtonFormField<int>(
                  initialValue: receivingBranchId,
                  isExpanded: true,
                  decoration: decoration('اختر الفرع الذي سيستلم منه المستفيد'),
                  items: activeBranches
                      .map(
                        (branch) => DropdownMenuItem<int>(
                          value: branch.id,
                          child: Text(branch.name, textAlign: TextAlign.right),
                        ),
                      )
                      .toList(),
                  onChanged: (value) =>
                      setState(() => receivingBranchId = value),
                  validator: (value) =>
                      value == null || !activeBranches.any((b) => b.id == value)
                      ? 'يجب تحديد فرع استلام نشط'
                      : null,
                );
              },
            ),
            const SizedBox(height: 17),
            const Text(
              'تُحمّل الفروع النشطة من Backend. اختيار الفرع لا يمنع الصرف من فرع آخر مخوّل.',
              textAlign: TextAlign.right,
              style: TextStyle(fontSize: 11, color: Colors.grey),
            ),
            const SizedBox(height: 17),

            const Text(
              'تفاصيل الحوالة',
              textAlign: TextAlign.right,
              style: TextStyle(
                color: _navy,
                fontSize: 17,
                fontWeight: FontWeight.bold,
              ),
            ),

            const SizedBox(height: 12),

            DropdownButtonFormField<String>(
              initialValue: currency,
              decoration: decoration('العملة'),
              items: demoCurrencies.map((c) {
                return DropdownMenuItem<String>(value: c, child: Text(c));
              }).toList(),
              onChanged: (value) {
                if (value != null) {
                  setState(() {
                    currency = value;
                  });
                }
              },
            ),

            const SizedBox(height: 17),

            field(
              'المبلغ',
              amount,
              hint: '0.00',
              type: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [
                FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                TextInputFormatter.withFunction(
                  (oldValue, newValue) =>
                      RegExp(r'^\d*(?:\.\d{0,2})?$').hasMatch(newValue.text)
                      ? newValue
                      : oldValue,
                ),
              ],
              validator: (value) {
                final parsed = double.tryParse((value ?? '').trim());
                return parsed == null || parsed <= 0 || !parsed.isFinite
                    ? 'أدخل مبلغاً صحيحاً أكبر من صفر'
                    : null;
              },
            ),

            field(
              'ملاحظات (اختياري)',
              notes,
              hint: 'أدخل ملاحظات',
              required: false,
            ),

            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Column(
                children: [
                  _line('المبلغ', enteredAmount.toStringAsFixed(2)),
                  _line('العمولة التجريبية', fee.toStringAsFixed(2)),
                  const Divider(),
                  _line(
                    'الإجمالي $currency',
                    (enteredAmount + fee).toStringAsFixed(2),
                    bold: true,
                  ),
                ],
              ),
            ),

            const SizedBox(height: 10),

            const Text(
              'العمولات والعملات حالياً تجريبية؛ '
              'المدير يحددها لاحقاً من النظام.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Colors.black54, fontSize: 12),
            ),

            const SizedBox(height: 20),

            SizedBox(
              height: 52,
              child: ElevatedButton(
                onPressed: _submitting ? null : submit,
                style: ElevatedButton.styleFrom(
                  backgroundColor: _gold,
                  foregroundColor: Colors.black,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(10),
                  ),
                ),
                child: const Text(
                  'إصدار الحوالة',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _line(String label, String value, {bool bold = false}) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(
            value,
            style: TextStyle(
              fontWeight: bold ? FontWeight.bold : FontWeight.normal,
            ),
          ),
          Text(
            label,
            style: TextStyle(
              fontWeight: bold ? FontWeight.bold : FontWeight.normal,
            ),
          ),
        ],
      ),
    );
  }
}
