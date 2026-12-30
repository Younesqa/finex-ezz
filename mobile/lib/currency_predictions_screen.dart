import 'package:flutter/material.dart';
import 'app_theme.dart';
import 'exchange_rates_store.dart';

/// UI-only contract. Backend should supply direction, confidence and explanation
/// for a selected currency pair and a 1- or 2-day horizon.
class CurrencyPrediction {
  final String pair;
  final String direction; // up, down, stable
  final int days;
  final double? confidence;
  final String? explanation;
  const CurrencyPrediction({required this.pair, required this.direction,
    required this.days, this.confidence, this.explanation});
}

class CurrencyPredictionsStore {
  static final ValueNotifier<Map<String, CurrencyPrediction>> predictions =
      ValueNotifier<Map<String, CurrencyPrediction>>({});
  static void updateFromBackend(Iterable<CurrencyPrediction> values) {
    predictions.value = {for (final item in values) '${item.pair}:${item.days}': item};
  }
  static CurrencyPrediction? get(String pair, int days) => predictions.value['$pair:$days'];
}

class CurrencyPredictionsScreen extends StatefulWidget {
  const CurrencyPredictionsScreen({super.key});
  @override
  State<CurrencyPredictionsScreen> createState() => _CurrencyPredictionsScreenState();
}

class _CurrencyPredictionsScreenState extends State<CurrencyPredictionsScreen> {
  String pair = exchangeRatePairs.first;
  int days = 1;
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('توقع أسعار العملات'), centerTitle: true,
      backgroundColor: context.colors.bar, foregroundColor: Colors.white),
    backgroundColor: context.colors.background,
    body: ListView(padding: const EdgeInsets.all(18), children: [
      const Text('توقع اتجاه سعر الصرف', style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
      const SizedBox(height: 8),
      const Text('التوقع هو اتجاه الحركة فقط (ارتفاع / انخفاض / استقرار)، وليس سعراً مستقبلياً مضموناً.'),
      const SizedBox(height: 20),
      DropdownButtonFormField<String>(initialValue: pair,
        decoration: const InputDecoration(labelText: 'زوج العملات', border: OutlineInputBorder()),
        items: exchangeRatePairs.map((p) => DropdownMenuItem(value: p, child: Text(p))).toList(),
        onChanged: (v) { if (v != null) setState(() => pair = v); }),
      const SizedBox(height: 16),
      DropdownButtonFormField<int>(initialValue: days,
        decoration: const InputDecoration(labelText: 'الفترة المتوقعة', border: OutlineInputBorder()),
        items: const [DropdownMenuItem(value: 1, child: Text('اليوم التالي (يوم واحد)')),
          DropdownMenuItem(value: 2, child: Text('بعد يومين'))],
        onChanged: (v) { if (v != null) setState(() => days = v); }),
      const SizedBox(height: 20),
      ValueListenableBuilder<Map<String, CurrencyPrediction>>(
        valueListenable: CurrencyPredictionsStore.predictions,
        builder: (context, _, __) {
          final prediction = CurrencyPredictionsStore.get(pair, days);
          if (prediction == null) return Card(child: Padding(
            padding: EdgeInsets.all(20), child: Column(children: [
              Icon(Icons.query_stats, size: 38, color: context.colors.muted),
              SizedBox(height: 10),
              Text('لا يوجد توقع متاح حالياً', style: TextStyle(fontWeight: FontWeight.bold)),
              SizedBox(height: 8),
              Text('سيظهر توقع الخادم هنا بعد ربط Backend بنموذج التنبؤ أو API خارجي.', textAlign: TextAlign.center),
            ])));
          final (icon, label, color) = switch (prediction.direction) {
            'up' => (Icons.trending_up, 'ارتفاع', context.colors.success),
            'down' => (Icons.trending_down, 'انخفاض', context.colors.danger),
            _ => (Icons.trending_flat, 'استقرار', context.colors.neutral),
          };
          return Card(child: Padding(padding: const EdgeInsets.all(20), child: Column(children: [
            Icon(icon, color: color, size: 44),
            Text(label, style: TextStyle(fontSize: 22, color: color, fontWeight: FontWeight.bold)),
            if (prediction.confidence != null) Text('الثقة: ${(prediction.confidence! * 100).toStringAsFixed(1)}%'),
            if (prediction.explanation != null) Text(prediction.explanation!, textAlign: TextAlign.center),
          ])));
        }),
    ]),
  );
}
