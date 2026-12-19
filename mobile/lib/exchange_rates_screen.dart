import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'exchange_rates_store.dart';
import 'currency_predictions_screen.dart';
import 'session_context.dart';

const _navy = Color(0xFF001329);

class ExchangeRatesScreen extends StatefulWidget {
  const ExchangeRatesScreen({super.key});
  @override
  State<ExchangeRatesScreen> createState() => _ExchangeRatesScreenState();
}

class _ExchangeRatesScreenState extends State<ExchangeRatesScreen> {
  Map<String, ExchangeRateEntry> rates = {};
  List<ExchangeRateEntry> records = [];
  bool loading = true;
  int predictionDays = 1;

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh() async {
    final loaded = await ExchangeRatesStore.load();
    final history = await ExchangeRatesStore.history();
    if (!mounted) return;
    setState(() {
      rates = loaded;
      records = history;
      loading = false;
    });
  }

  Future<void> edit(String pair) async {
    if (!FinExSession.hasPermission('manage_exchange_rates')) return;
    final buy = TextEditingController(
      text: rates[pair]?.buy.toStringAsFixed(4) ?? '',
    );
    final sell = TextEditingController(
      text: rates[pair]?.sell.toStringAsFixed(4) ?? '',
    );
    final formKey = GlobalKey<FormState>();
    final approved = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('تعديل أسعار $pair'),
        content: Form(
          key: formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Text(
                'الأسعار محفوظة محلياً للتجربة فقط، ولا تمثل أسعاراً رسمية.',
                style: TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 12),
              _rateField('سعر الشراء', buy),
              const SizedBox(height: 10),
              _rateField('سعر البيع', sell),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(ctx, true);
            },
            child: const Text('حفظ السعر'),
          ),
        ],
      ),
    );
    if (approved == true) {
      try {
        await ExchangeRatesStore.save(
          pair,
          double.parse(buy.text),
          double.parse(sell.text),
        );
        await refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('تم حفظ السعر محلياً في هذا الجهاز')),
          );
        }
      } catch (_) {
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(const SnackBar(content: Text('تعذر حفظ السعر')));
        }
      }
    }
    buy.dispose();
    sell.dispose();
  }

  Widget _rateField(String title, TextEditingController controller) =>
      TextFormField(
        controller: controller,
        decoration: InputDecoration(
          labelText: title,
          border: const OutlineInputBorder(),
        ),
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [
          FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
          TextInputFormatter.withFunction(
            (oldValue, newValue) =>
                RegExp(r'^\d*(\.\d{0,4})?$').hasMatch(newValue.text)
                ? newValue
                : oldValue,
          ),
        ],
        validator: (text) {
          final value = double.tryParse(text ?? '');
          return value == null || !value.isFinite || value <= 0
              ? 'أدخل سعراً صحيحاً أكبر من صفر'
              : null;
        },
      );

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFF8F9FB),
    appBar: AppBar(
      title: const Text('قائمة أسعار العملات'),
      backgroundColor: _navy,
      foregroundColor: Colors.white,
    ),
    body: loading
        ? const Center(child: CircularProgressIndicator())
        : ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                FinExSession.hasPermission('manage_exchange_rates')
                    ? 'الأسعار محفوظة محلياً للتجربة فقط. الحفظ الرسمي وتسجيل هوية المعدّل ينتظران ربط Backend.'
                    : 'عرض تجريبي فقط. لا تملك صلاحية تعديل الأسعار.',
                style: const TextStyle(color: Colors.deepOrange, fontSize: 12),
              ),
              const SizedBox(height: 14),
              DropdownButtonFormField<int>(
                initialValue: predictionDays,
                decoration: const InputDecoration(
                  labelText: 'مدة التوقع',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(value: 1, child: Text('يوم واحد')),
                  DropdownMenuItem(value: 2, child: Text('يومان')),
                ],
                onChanged: (v) {
                  if (v != null) setState(() => predictionDays = v);
                },
              ),
              const SizedBox(height: 12),
              Card(
                child: Column(
                  children: [
                    const Padding(
                      padding: EdgeInsets.all(12),
                      child: Row(
                        children: [
                          Expanded(
                            flex: 3,
                            child: Text(
                              'زوج العملات',
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ),
                          Expanded(
                            flex: 2,
                            child: Text(
                              'شراء',
                              textAlign: TextAlign.center,
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ),
                          Expanded(
                            flex: 2,
                            child: Text(
                              'بيع',
                              textAlign: TextAlign.center,
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ),
                          Expanded(
                            flex: 2,
                            child: Text(
                              'التوقع',
                              textAlign: TextAlign.center,
                              style: TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ),
                          SizedBox(width: 44),
                        ],
                      ),
                    ),
                    for (final pair in exchangeRatePairs) ...[
                      const Divider(height: 1),
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 7,
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              flex: 3,
                              child: Text(
                                pair,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                            Expanded(
                              flex: 2,
                              child: Text(
                                rates[pair]?.buy.toStringAsFixed(4) ?? '—',
                                textAlign: TextAlign.center,
                              ),
                            ),
                            Expanded(
                              flex: 2,
                              child: Text(
                                rates[pair]?.sell.toStringAsFixed(4) ?? '—',
                                textAlign: TextAlign.center,
                              ),
                            ),
                            Expanded(
                              flex: 2,
                              child:
                                  ValueListenableBuilder<
                                    Map<String, CurrencyPrediction>
                                  >(
                                    valueListenable:
                                        CurrencyPredictionsStore.predictions,
                                    builder: (context, _, _) {
                                      final p = CurrencyPredictionsStore.get(
                                        pair,
                                        predictionDays,
                                      );
                                      final label = switch (p?.direction) {
                                        'up' => 'ارتفاع',
                                        'down' => 'انخفاض',
                                        'stable' => 'استقرار',
                                        _ => '—',
                                      };
                                      return Text(
                                        label,
                                        textAlign: TextAlign.center,
                                        style: TextStyle(
                                          fontSize: 11,
                                          color: p?.direction == 'up'
                                              ? Colors.green
                                              : p?.direction == 'down'
                                              ? Colors.red
                                              : Colors.blueGrey,
                                        ),
                                      );
                                    },
                                  ),
                            ),
                            if (FinExSession.hasPermission(
                              'manage_exchange_rates',
                            ))
                              IconButton(
                                icon: const Icon(
                                  Icons.edit_outlined,
                                  color: _navy,
                                ),
                                onPressed: () => edit(pair),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: 22),
              const Text(
                'سجل تعديل الأسعار على هذا الجهاز',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
              ),
              const SizedBox(height: 10),
              if (records.isEmpty) const Text('لا توجد تعديلات محفوظة بعد.'),
              for (final item in records)
                Card(
                  child: ListTile(
                    title: Text(
                      '${item.pair}  |  شراء ${item.buy.toStringAsFixed(4)}  |  بيع ${item.sell.toStringAsFixed(4)}',
                    ),
                    subtitle: Text(
                      '${item.updatedAt.year}-${item.updatedAt.month.toString().padLeft(2, '0')}-${item.updatedAt.day.toString().padLeft(2, '0')}  ${item.updatedAt.hour.toString().padLeft(2, '0')}:${item.updatedAt.minute.toString().padLeft(2, '0')}',
                    ),
                  ),
                ),
            ],
          ),
  );
}
