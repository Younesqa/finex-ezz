import 'package:flutter/material.dart';
import 'app_theme.dart';
import 'exchange_rates_store.dart';
import 'services/currency_prediction_service.dart';

/// The direction that the server expects for a currency pair in 1 or 2 days.
class CurrencyPrediction {
  final String pair;
  final String direction; // up, down, stable
  final int days;
  final double? confidence;
  final String? explanation;
  const CurrencyPrediction({required this.pair, required this.direction,
    required this.days, this.confidence, this.explanation});
  CurrencyPrediction.fromJson(Map<String, dynamic> json)
    : pair = json['pair'] as String,
      direction = json['direction'] as String,
      days = json['days'] as int,
      confidence = (json['confidence'] as num?)?.toDouble(),
      explanation = json['explanation'] as String?;
}

class CurrencyPredictionsStore {
  static final ValueNotifier<Map<String, CurrencyPrediction>> predictions =
      ValueNotifier<Map<String, CurrencyPrediction>>({});
  static void updateFromBackend(Iterable<CurrencyPrediction> values) {
    predictions.value = {for (final item in values) '${item.pair}:${item.days}': item};
  }
  /// Fills the prediction columns of the other screens. They stay as they are
  /// while nothing can be loaded; only the screen below says why.
  static Future<void> refresh() async {
    try {
      updateFromBackend(await CurrencyPredictionService().load());
    } catch (_) {}
  }
  static CurrencyPrediction? get(String pair, int days) => predictions.value['$pair:$days'];
}

class CurrencyPredictionsScreen extends StatefulWidget {
  const CurrencyPredictionsScreen({super.key, this.service});
  final CurrencyPredictionService? service;
  @override
  State<CurrencyPredictionsScreen> createState() => _CurrencyPredictionsScreenState();
}

class _CurrencyPredictionsScreenState extends State<CurrencyPredictionsScreen> {
  String pair = exchangeRatePairs.first;
  int days = 1;
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    String? problem;
    try {
      CurrencyPredictionsStore.updateFromBackend(
        await (widget.service ?? CurrencyPredictionService()).load());
    } on CurrencyPredictionException catch (failure) {
      problem = failure.message;
    } catch (_) {
      problem = 'تعذر تحميل التوقعات.';
    }
    if (mounted) setState(() { loading = false; error = problem; });
  }

  void _retry() {
    setState(() { loading = true; error = null; });
    _load();
  }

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
          if (prediction == null && loading) {
            return const Padding(padding: EdgeInsets.all(20),
              child: Center(child: CircularProgressIndicator()));
          }
          if (prediction == null) return Card(child: Padding(
            padding: EdgeInsets.all(20), child: Column(children: [
              Icon(Icons.query_stats, size: 38, color: context.colors.muted),
              SizedBox(height: 10),
              Text('لا يوجد توقع متاح حالياً', style: TextStyle(fontWeight: FontWeight.bold)),
              SizedBox(height: 8),
              Text(error ?? 'يظهر التوقع للأزواج التي حدد المدير سعرها.', textAlign: TextAlign.center),
              TextButton.icon(onPressed: _retry, icon: const Icon(Icons.refresh),
                label: const Text('إعادة المحاولة')),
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
