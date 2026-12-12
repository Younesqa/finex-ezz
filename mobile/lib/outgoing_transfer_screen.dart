
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'customers_screen.dart';
import 'transfer_store.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class OutgoingTransferScreen extends StatefulWidget {
  const OutgoingTransferScreen({super.key});

  @override
  State<OutgoingTransferScreen> createState() =>
      _OutgoingTransferScreenState();
}

class _OutgoingTransferScreenState
    extends State<OutgoingTransferScreen> {
  final formKey = GlobalKey<FormState>();

  final sender = TextEditingController();
  final recipient = TextEditingController();
  final senderCity = TextEditingController();
  final recipientCity = TextEditingController();
  final recipientPhone = TextEditingController();
  final amount = TextEditingController();
  final notes = TextEditingController();

  String currency = 'ILS';
  String method = 'استلام نقدي';
  bool senderVerified = false;
  bool _submitting = false;

  double get enteredAmount =>
      double.tryParse(amount.text.trim()) ?? 0;

  double get fee => demoFee(currency, enteredAmount);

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
      contentPadding: const EdgeInsets.symmetric(
        horizontal: 14,
        vertical: 15,
      ),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(
          color: Color(0xFFDCE2EB),
        ),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(
          color: Color(0xFFDCE2EB),
        ),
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
            style: const TextStyle(
              fontWeight: FontWeight.bold,
            ),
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
            validator: validator ?? (value) {
              if (required &&
                  (value == null || value.trim().isEmpty)) {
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
    final customers = CustomerDraftStore.customers;
    if (customers.isEmpty) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('أضف زبوناً أولاً من شاشة الزبائن. البيانات الحالية تجريبية فقط.'),
      ));
      return;
    }
    final selected = await showDialog<CustomerRecord>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار المرسل (بيانات تجريبية)'),
        content: SizedBox(
          width: double.maxFinite,
          child: ListView.builder(
            shrinkWrap: true,
            itemCount: customers.length,
            itemBuilder: (_, index) => ListTile(
              title: Text(customers[index].arabicName),
              subtitle: Text('رقم الزبون: ${customers[index].customerNumber}'),
              onTap: () => Navigator.pop(dialogContext, customers[index]),
            ),
          ),
        ),
      ),
    );
    if (!mounted || selected == null) return;
    setState(() {
      sender.text = selected.arabicName;
      senderCity.text = selected.city;
      senderVerified = true; // Selected from local draft list, NOT backend identity verification.
    });
  }

  Future<void> submit() async {
    if (_submitting || !formKey.currentState!.validate()) return;
    if (!senderVerified) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('اختر مرسلاً من قائمة الزبائن أولاً.'),
      ));
      return;
    }
    if (enteredAmount <= 0 || !enteredAmount.isFinite) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('أدخل مبلغاً صحيحاً أكبر من صفر'),
      ));
      return;
    }

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد إرسال الحوالة', textAlign: TextAlign.right),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _confirmLine('المرسل', sender.text.trim()),
          _confirmLine('المستفيد', recipient.text.trim()),
          _confirmLine('مدينة المستفيد', recipientCity.text.trim()),
          _confirmLine('المبلغ', '${enteredAmount.toStringAsFixed(2)} $currency'),
          _confirmLine('العمولة التجريبية', '${fee.toStringAsFixed(2)} $currency'),
          _confirmLine('الإجمالي', '${(enteredAmount + fee).toStringAsFixed(2)} $currency'),
          const SizedBox(height: 12),
          const Text('هل تريد تأكيد إصدار هذه الحوالة التجريبية؟'),
          const SizedBox(height: 8),
          const Text('تنبيه: هذا إصدار تجريبي داخل التطبيق، وليس حوالة مالية حقيقية.',
            style: TextStyle(color: Colors.redAccent, fontSize: 12)),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('إلغاء')),
          ElevatedButton(onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(backgroundColor: _gold, foregroundColor: _navy),
            child: const Text('تأكيد الإصدار التجريبي')),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    setState(() => _submitting = true);
    try {
      // DEMO ONLY: random local reference, not a backend-issued unique identifier.
      final random = Random.secure();
      String hex(int count) => List.generate(count, (_) => random.nextInt(16).toRadixString(16)).join().toUpperCase();
      final reference = 'DEMO-FX-${hex(20)}';
      final verificationToken = hex(32);
      final record = TransferRecord(
        number: reference, sender: sender.text.trim(), recipient: recipient.text.trim(),
        senderCity: senderCity.text.trim(), recipientCity: recipientCity.text.trim(),
        recipientPhone: recipientPhone.text.trim(), currency: currency,
        notes: notes.text.trim(), method: method, amount: enteredAmount,
        fee: fee, createdAt: DateTime.now(),
      );
      transferRecords.value = [...transferRecords.value, record];
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (dialogContext) => AlertDialog(
          title: const Text('تم إنشاء حوالة تجريبية', textAlign: TextAlign.center),
          content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Text('غير صالحة للصرف أو التحويل المالي',
              style: TextStyle(color: Colors.redAccent, fontWeight: FontWeight.bold)),
            const SizedBox(height: 12),
            SelectableText(reference, textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.bold, color: _navy)),
            const SizedBox(height: 16),
            QrImageView(data: 'FINEX-DEMO:$reference:$verificationToken', size: 190,
              backgroundColor: Colors.white),
            const SizedBox(height: 8),
            const Text('QR تجريبي للتحقق لاحقاً؛ لا يحتوي على بيانات شخصية',
              textAlign: TextAlign.center, style: TextStyle(fontSize: 12)),
          ])),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('إغلاق')),
          ],
        ),
      );
      if (mounted) Navigator.pop(context);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  Widget _confirmLine(String label, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 5),
    child: Row(children: [
      Expanded(child: Text(value, textAlign: TextAlign.left)),
      const SizedBox(width: 12),
      Text(label, style: const TextStyle(fontWeight: FontWeight.bold)),
    ]),
  );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text(
          'إصدار حوالة',
          style: TextStyle(
            fontWeight: FontWeight.bold,
          ),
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

            field(
              'اسم المستفيد',
              recipient,
              hint: 'أدخل اسم المستفيد',
            ),

            field(
              'مدينة المستفيد',
              recipientCity,
              hint: 'أدخل مدينة المستفيد',
            ),

            field(
              'هاتف المستفيد',
              recipientPhone,
              hint: 'أدخل رقم الهاتف',
              type: TextInputType.phone,
            ),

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
                return DropdownMenuItem<String>(
                  value: c,
                  child: Text(c),
                );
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
                TextInputFormatter.withFunction((oldValue, newValue) =>
                  RegExp(r'^\d*(?:\.\d{0,2})?$').hasMatch(newValue.text)
                    ? newValue : oldValue),
              ],
              validator: (value) {
                final parsed = double.tryParse((value ?? '').trim());
                return parsed == null || parsed <= 0 || !parsed.isFinite
                  ? 'أدخل مبلغاً صحيحاً أكبر من صفر' : null;
              },
            ),

            DropdownButtonFormField<String>(
              initialValue: method,
              decoration: decoration('طريقة الاستلام'),
              items: [
                'استلام نقدي',
                'استلام من فرع',
              ].map((m) {
                return DropdownMenuItem<String>(
                  value: m,
                  child: Text(m),
                );
              }).toList(),
              onChanged: (value) {
                if (value != null) {
                  setState(() {
                    method = value;
                  });
                }
              },
            ),

            const SizedBox(height: 17),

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
                  _line(
                    'المبلغ',
                    enteredAmount.toStringAsFixed(2),
                  ),
                  _line(
                    'العمولة التجريبية',
                    fee.toStringAsFixed(2),
                  ),
                  const Divider(),
                  _line(
                    'الإجمالي $currency',
                    (enteredAmount + fee)
                        .toStringAsFixed(2),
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
              style: TextStyle(
                color: Colors.black54,
                fontSize: 12,
              ),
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
                  style: TextStyle(
                    fontWeight: FontWeight.bold,
                    fontSize: 17,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _line(
    String label,
    String value, {
    bool bold = false,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(
            value,
            style: TextStyle(
              fontWeight: bold
                  ? FontWeight.bold
                  : FontWeight.normal,
            ),
          ),
          Text(
            label,
            style: TextStyle(
              fontWeight: bold
                  ? FontWeight.bold
                  : FontWeight.normal,
            ),
          ),
        ],
      ),
    );
  }
}
