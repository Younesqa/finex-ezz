import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';

/// Preview only. Actual expected balances and shift closure must come from Backend.
class CashboxClosingScreen extends StatefulWidget {
  const CashboxClosingScreen({super.key});

  @override
  State<CashboxClosingScreen> createState() => _CashboxClosingScreenState();
}

class _CashboxClosingScreenState extends State<CashboxClosingScreen> {
  // These are illustrative values, NOT the cashbox balances in PostgreSQL.
  final Map<String, double> demoExpected = const {
    'USD': 100000.00,
    'ILS': 0.00,
    'JOD': 0.00,
    'EUR': 0.00,
  };
  late final Map<String, TextEditingController> counted = {
    for (final currency in demoExpected.keys) currency: TextEditingController(),
  };

  @override
  void dispose() {
    for (final controller in counted.values) {
      controller.dispose();
    }
    super.dispose();
  }

  double? difference(String currency) {
    final text = counted[currency]!.text.trim();
    final value = double.tryParse(text);
    if (text.isEmpty || value == null || !value.isFinite || value < 0) return null;
    return ((value - demoExpected[currency]!) * 100).round() / 100;
  }

  bool get allMatched => demoExpected.keys.every((currency) => difference(currency) == 0);

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(
      title: const Text('إغلاق الصندوق / نهاية الوردية'),
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(child: Padding(
          padding: EdgeInsets.all(14),
          child: Text(
            'واجهة تجريبية للمطابقة فقط. الأرصدة المعروضة أمثلة وليست أرصدة صندوقك الحقيقية. لا يمكن إغلاق وردية مالية حتى ربط النظام بالـ Backend وقاعدة البيانات.',
            textDirection: TextDirection.rtl,
            style: TextStyle(color: context.colors.warning, fontWeight: FontWeight.w600),
          ),
        )),
        const SizedBox(height: 12),
        for (final currency in demoExpected.keys) ...[
          Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(currency, style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: context.colors.ink)),
                const SizedBox(height: 8),
                Text('رصيد النظام (مثال): ${demoExpected[currency]!.toStringAsFixed(2)} $currency', textDirection: TextDirection.rtl),
                const SizedBox(height: 12),
                TextField(
                  controller: counted[currency],
                  textDirection: TextDirection.ltr,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  inputFormatters: [
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                    TextInputFormatter.withFunction((oldValue, newValue) =>
                      RegExp(r'^\d*(?:\.\d{0,2})?$').hasMatch(newValue.text) ? newValue : oldValue),
                  ],
                  onChanged: (_) => setState(() {}),
                  decoration: InputDecoration(
                    labelText: 'المبلغ النقدي المعدود فعلياً ($currency)',
                    border: const OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                Builder(builder: (_) {
                  final diff = difference(currency);
                  final message = diff == null ? 'أدخل الرصيد الفعلي' : diff == 0
                    ? 'مطابق (تجريبي)' : diff < 0 ? 'عجز: ${(-diff).toStringAsFixed(2)} $currency'
                    : 'زيادة: ${diff.toStringAsFixed(2)} $currency';
                  return Text(message, textDirection: TextDirection.rtl,
                    style: TextStyle(fontWeight: FontWeight.bold,
                      color: diff == 0 ? context.colors.success : context.colors.danger));
                }),
              ]),
            ),
          ),
          const SizedBox(height: 8),
        ],
        const SizedBox(height: 10),
        Text(allMatched
          ? 'جميع الأرصدة المدخلة مطابقة للأمثلة. الإغلاق الفعلي غير متاح قبل الربط.'
          : 'يجب مطابقة جميع العملات، ومعالجة أي عجز أو زيادة قبل إغلاق الصندوق.',
          textAlign: TextAlign.center, textDirection: TextDirection.rtl),
        const SizedBox(height: 14),
        ElevatedButton.icon(
          onPressed: null,
          icon: const Icon(Icons.lock_outline),
          label: const Text('تأكيد إغلاق الصندوق (بعد ربط Backend)'),
          style: ElevatedButton.styleFrom(backgroundColor: AppColors.gold, foregroundColor: AppColors.onGold,
            padding: const EdgeInsets.symmetric(vertical: 15)),
        ),
      ],
    ),
  );
}
