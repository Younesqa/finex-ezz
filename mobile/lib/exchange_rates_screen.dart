import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'exchange_rates_store.dart';
import 'currency_predictions_screen.dart';
import 'services/exchange_service.dart';
import 'session_context.dart';

class ExchangeRatesScreen extends StatefulWidget {
  const ExchangeRatesScreen({super.key, this.service});

  final ExchangeService? service;

  @override
  State<ExchangeRatesScreen> createState() => _ExchangeRatesScreenState();
}

class _ExchangeRatesScreenState extends State<ExchangeRatesScreen> {
  late final ExchangeService _service = widget.service ?? ExchangeService();
  ExchangeOptions? options;
  List<ExchangeRateChange> records = [];
  String? error;
  bool loading = true;
  int predictionDays = 1;

  @override
  void initState() {
    super.initState();
    refresh();
    unawaited(CurrencyPredictionsStore.refresh());
  }

  Map<String, ExchangeRate> get rates => options?.rates ?? const {};

  Future<void> refresh() async {
    try {
      final loaded = await _service.options();
      final history = await _service.rateHistory(loaded);
      if (!mounted) return;
      setState(() {
        options = loaded;
        records = history;
        error = null;
        loading = false;
      });
    } on TransferException catch (problem) {
      if (!mounted) return;
      setState(() {
        error = problem.message;
        loading = false;
      });
    }
  }

  Future<void> edit(String pair) async {
    final current = options;
    if (current == null ||
        !FinExSession.hasPermission('manage_exchange_rates')) {
      return;
    }
    final entered = await showDialog<({String buy, String sell, String margin})>(
      context: context,
      builder: (_) => _RateDialog(pair: pair, rate: rates[pair]),
    );
    if (entered == null) return;
    var message = 'تم حفظ السعر';
    try {
      await _service.saveRate(
        options: current,
        pair: pair,
        buy: entered.buy,
        sell: entered.sell,
        margin: entered.margin,
      );
    } on TransferException catch (problem) {
      message = problem.message;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(message)));
    await refresh();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(
      title: const Text('قائمة أسعار العملات'),
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
    ),
    body: loading
        ? const Center(child: CircularProgressIndicator())
        : ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (error != null)
                ListTile(
                  title: Text(
                    error!,
                    style: TextStyle(color: context.colors.danger),
                  ),
                  trailing: IconButton(
                    onPressed: refresh,
                    icon: const Icon(Icons.refresh),
                  ),
                )
              else
                Text(
                  FinExSession.hasPermission('manage_exchange_rates')
                      ? 'الأسعار مشتركة بين جميع الفروع، ويبدأ العمل بها فور حفظها.'
                      : 'يحدد المدير هذه الأسعار.',
                  style: TextStyle(color: context.colors.neutral, fontSize: 12),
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
                                rates[pair]?.buy ?? '—',
                                textAlign: TextAlign.center,
                              ),
                            ),
                            Expanded(
                              flex: 2,
                              child: Text(
                                rates[pair]?.sell ?? '—',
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
                                              ? context.colors.success
                                              : p?.direction == 'down'
                                              ? context.colors.danger
                                              : context.colors.neutral,
                                        ),
                                      );
                                    },
                                  ),
                            ),
                            if (FinExSession.hasPermission(
                              'manage_exchange_rates',
                            ))
                              IconButton(
                                icon: Icon(
                                  Icons.edit_outlined,
                                  color: context.colors.ink,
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
                'سجل تعديل الأسعار',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
              ),
              const SizedBox(height: 10),
              if (records.isEmpty) const Text('لا توجد تعديلات محفوظة بعد.'),
              for (final item in records)
                Card(
                  child: ListTile(
                    title: Text(
                      '${item.pair}  |  شراء ${item.buy}  |  بيع ${item.sell}'
                      '${item.margin == null ? '' : '  |  هامش ${item.margin}%'}',
                    ),
                    subtitle: Text(
                      '${item.changedAt.year}-${item.changedAt.month.toString().padLeft(2, '0')}-${item.changedAt.day.toString().padLeft(2, '0')}  ${item.changedAt.hour.toString().padLeft(2, '0')}:${item.changedAt.minute.toString().padLeft(2, '0')}',
                    ),
                  ),
                ),
            ],
          ),
  );
}

class _RateDialog extends StatefulWidget {
  const _RateDialog({required this.pair, required this.rate});

  final String pair;
  final ExchangeRate? rate;

  @override
  State<_RateDialog> createState() => _RateDialogState();
}

class _RateDialogState extends State<_RateDialog> {
  final _form = GlobalKey<FormState>();
  late final _buy = TextEditingController(text: widget.rate?.buy);
  late final _sell = TextEditingController(text: widget.rate?.sell);
  late final _margin = TextEditingController(text: widget.rate?.margin ?? '0');

  @override
  void dispose() {
    _buy.dispose();
    _sell.dispose();
    _margin.dispose();
    super.dispose();
  }

  Widget _field(
    String title,
    TextEditingController controller, {
    int decimals = 8,
    bool allowZero = false,
    String? Function(double value)? validator,
  }) => Padding(
    padding: const EdgeInsets.only(top: 10),
    child: TextFormField(
      controller: controller,
      decoration: InputDecoration(
        labelText: title,
        border: const OutlineInputBorder(),
      ),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      inputFormatters: [
        TextInputFormatter.withFunction(
          (before, after) =>
              RegExp('^\\d{0,9}(\\.\\d{0,$decimals})?\$').hasMatch(after.text)
              ? after
              : before,
        ),
      ],
      validator: (text) {
        final value = double.tryParse(text ?? '');
        if (value == null || (value == 0 && !allowZero)) {
          return 'أدخل رقماً صحيحاً${allowZero ? '' : ' أكبر من صفر'}';
        }
        return validator?.call(value);
      },
    ),
  );

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('تعديل أسعار ${widget.pair}'),
    content: Form(
      key: _form,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            _field('سعر الشراء', _buy),
            _field(
              'سعر البيع',
              _sell,
              validator: (value) => value < (double.tryParse(_buy.text) ?? 0)
                  ? 'سعر البيع أقل من سعر الشراء'
                  : null,
            ),
            _field(
              'هامش الموظف % (من 0 إلى 5)',
              _margin,
              decimals: 2,
              allowZero: true,
              validator: (value) => value > 5 ? 'أقصى هامش مسموح 5%' : null,
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('إلغاء'),
      ),
      ElevatedButton(
        onPressed: () {
          if (_form.currentState!.validate()) {
            Navigator.pop(context, (
              buy: _buy.text,
              sell: _sell.text,
              margin: _margin.text,
            ));
          }
        },
        child: const Text('حفظ السعر'),
      ),
    ],
  );
}
