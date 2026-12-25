import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/valuation_rate_service.dart';
import 'session_context.dart';

/// Official accounting rates of the user's branch: 1 unit of a currency in USD.
/// The branch manager registers them; others read the rates in force. Never
/// suggests a rate.
class ValuationRatesScreen extends StatefulWidget {
  const ValuationRatesScreen({super.key, this.service});

  final ValuationRateService? service;

  @override
  State<ValuationRatesScreen> createState() => _ValuationRatesScreenState();
}

class _ValuationRatesScreenState extends State<ValuationRatesScreen> {
  late final ValuationRateService _service =
      widget.service ?? ValuationRateService();
  final _form = GlobalKey<FormState>();
  final _rate = TextEditingController();
  final _source = TextEditingController();
  final _notes = TextEditingController();
  ValuationRates? _data;
  int? _currencyId;

  /// Null: from the moment the backend registers the rate.
  DateTime? _effectiveAt;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _run(_service.load);
  }

  @override
  void dispose() {
    _rate.dispose();
    _source.dispose();
    _notes.dispose();
    super.dispose();
  }

  Future<bool> _run(Future<ValuationRates> Function() request) async {
    if (_busy) return false;
    setState(() {
      _busy = true;
      _error = null;
    });
    ValuationRates? data;
    String? failure;
    try {
      data = await request();
    } on ValuationRateException catch (error) {
      failure = error.message;
    }
    if (!mounted) return false;
    setState(() {
      _busy = false;
      _data = data ?? _data;
      _error = failure;
    });
    return failure == null;
  }

  Future<bool> _confirm(String title, String question) async =>
      await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text(title, textDirection: TextDirection.rtl),
          content: Text(question, textDirection: TextDirection.rtl),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('تراجع'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('تأكيد'),
            ),
          ],
        ),
      ) ??
      false;

  Future<void> _add() async {
    if (_busy || !_form.currentState!.validate()) return;
    final code = _data!.currencies
        .firstWhere((currency) => currency.id == _currencyId)
        .code;
    final rate = _rate.text.trim();
    // The inverse exposes a rate typed the wrong way round.
    final inverse = (1 / double.parse(rate)).toStringAsFixed(4);
    final confirmed = await _confirm(
      'اعتماد سعر تقييم',
      '1 $code = $rate USD\n'
          'أي 1 USD ≈ $inverse $code\n\n'
          'يبدأ: ${_effectiveAt == null ? 'فور التسجيل' : _time(_effectiveAt!)}\n'
          'مصدر الاعتماد: ${_source.text.trim()}\n\n'
          'يسري السعر على العمليات الجديدة في فرعك فقط، '
          'ولا يمكن تعديله أو حذفه بعد بدء سريانه.',
    );
    if (!confirmed || !mounted) return;
    final added = await _run(
      () => _service.add(
        currencyId: _currencyId!,
        usdPerUnit: rate,
        approvalSource: _source.text.trim(),
        effectiveAt: _effectiveAt,
        notes: _notes.text.trim().isEmpty ? null : _notes.text.trim(),
      ),
    );
    if (!added || !mounted) return;
    setState(() {
      _rate.clear();
      _source.clear();
      _notes.clear();
      _effectiveAt = null;
    });
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('سجّل الخادم السعر')));
  }

  Future<void> _cancel(ValuationRate rate) async {
    if (await _confirm(
      'إلغاء سعر مجدول',
      'إلغاء سعر ${rate.currencyCode} الذي يبدأ ${_time(rate.effectiveAt)}؟',
    )) {
      await _run(() => _service.cancel(rate.id));
    }
  }

  Future<void> _chooseStart() async {
    final now = DateTime.now();
    final date = await showDatePicker(
      context: context,
      initialDate: _effectiveAt ?? now,
      firstDate: now,
      lastDate: DateTime(now.year + 1, now.month, now.day),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: const TimeOfDay(hour: 0, minute: 0),
    );
    if (time == null || !mounted) return;
    setState(
      () => _effectiveAt = DateTime(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      ),
    );
  }

  static String _time(DateTime value) {
    String two(int number) => number.toString().padLeft(2, '0');
    return '${value.year}-${two(value.month)}-${two(value.day)} '
        '${two(value.hour)}:${two(value.minute)}';
  }

  @override
  Widget build(BuildContext context) {
    // The backend decides; this only hides what it would refuse.
    final manager = FinExSession.isManager;
    final data = _data;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('أسعار التقييم المحاسبي'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (_busy) const LinearProgressIndicator(),
            if (_error != null) ...[
              Text(
                _error!,
                textAlign: TextAlign.center,
                style: TextStyle(color: context.colors.danger),
              ),
              TextButton.icon(
                onPressed: () => _run(_service.load),
                icon: const Icon(Icons.refresh),
                label: const Text('تحديث الأسعار من الخادم'),
              ),
            ],
            if (data != null) ...[
              Card(
                color: context.colors.surface,
                child: Column(
                  children: [
                    for (final currency in data.currencies)
                      ListTile(
                        key: ValueKey('valuation-${currency.code}'),
                        dense: true,
                        title: Text(currency.code),
                        trailing: Text(
                          currency.code == 'USD'
                              ? 'عملة الأساس'
                              : currency.enabled
                              ? 'مفعّلة محاسبياً'
                              : 'غير مفعّلة محاسبياً',
                          style: TextStyle(
                            color: currency.enabled
                                ? context.colors.success
                                : context.colors.danger,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              if (manager)
                _addForm(data)
              else
                const Text(
                  'للاطلاع فقط: يسجّل أسعار الفرع مديره.',
                  textAlign: TextAlign.center,
                ),
              const SizedBox(height: 16),
              Text(
                manager ? 'سجل أسعار الفرع' : 'الأسعار السارية في فرعك',
                style: const TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 16,
                ),
              ),
              if (data.rates.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(20),
                  child: Text(
                    'لا توجد أسعار معتمدة بعد.',
                    textAlign: TextAlign.center,
                  ),
                ),
              for (final rate in data.rates) _rateCard(rate),
            ],
          ],
        ),
      ),
    );
  }

  Widget _addForm(ValuationRates data) => Card(
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Form(
        key: _form,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'إضافة سعر رسمي معتمد',
              style: TextStyle(fontWeight: FontWeight.bold, color: context.colors.ink),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<int>(
              key: const ValueKey('valuation-currency'),
              initialValue: _currencyId,
              decoration: const InputDecoration(
                labelText: 'العملة',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final currency in data.currencies)
                  if (currency.code != 'USD')
                    DropdownMenuItem(
                      value: currency.id,
                      child: Text(currency.code),
                    ),
              ],
              onChanged: (value) => setState(() => _currencyId = value),
              validator: (value) => value == null ? 'اختر العملة' : null,
            ),
            const SizedBox(height: 12),
            TextFormField(
              key: const ValueKey('valuation-rate'),
              controller: _rate,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              decoration: const InputDecoration(
                labelText: 'قيمة الوحدة الواحدة بالدولار',
                border: OutlineInputBorder(),
              ),
              validator: (value) {
                final input = (value ?? '').trim();
                return RegExp(r'^\d{1,10}(\.\d{1,8})?$').hasMatch(input) &&
                        double.parse(input) > 0
                    ? null
                    : 'أدخل سعراً أكبر من صفر، بثماني خانات عشرية على الأكثر';
              },
            ),
            const SizedBox(height: 12),
            TextFormField(
              key: const ValueKey('valuation-source'),
              controller: _source,
              maxLength: 300,
              decoration: const InputDecoration(
                labelText: 'مصدر الاعتماد',
                hintText: 'الجهة أو رقم القرار',
                border: OutlineInputBorder(),
              ),
              validator: (value) => (value ?? '').trim().length < 3
                  ? 'مصدر الاعتماد مطلوب'
                  : null,
            ),
            TextFormField(
              controller: _notes,
              maxLength: 500,
              decoration: const InputDecoration(
                labelText: 'ملاحظات (اختياري)',
                border: OutlineInputBorder(),
              ),
            ),
            Row(
              children: [
                Expanded(
                  child: Text(
                    _effectiveAt == null
                        ? 'يبدأ السريان: فور التسجيل'
                        : 'يبدأ السريان: ${_time(_effectiveAt!)}',
                  ),
                ),
                if (_effectiveAt != null)
                  TextButton(
                    onPressed: () => setState(() => _effectiveAt = null),
                    child: const Text('فور التسجيل'),
                  ),
                TextButton(
                  onPressed: _chooseStart,
                  child: const Text('موعد لاحق'),
                ),
              ],
            ),
            const SizedBox(height: 8),
            FilledButton(
              key: const ValueKey('valuation-add'),
              style: FilledButton.styleFrom(
              backgroundColor: context.colors.bar,
              foregroundColor: Colors.white,
            ),
              onPressed: _busy ? null : _add,
              child: const Text('تسجيل السعر'),
            ),
          ],
        ),
      ),
    ),
  );

  Widget _rateCard(ValuationRate rate) => Card(
    color: context.colors.surface,
    child: ListTile(
      title: Text(
        '1 ${rate.currencyCode} = ${rate.usdPerUnit} ${rate.baseCurrencyCode}',
        textDirection: TextDirection.ltr,
        textAlign: TextAlign.right,
        style: const TextStyle(fontWeight: FontWeight.bold),
      ),
      subtitle: Text(
        [
          'السريان من: ${_time(rate.effectiveAt)}',
          'مصدر الاعتماد: ${rate.approvalSource}',
          'سجّله ${rate.createdBy ?? '-'} في ${_time(rate.createdAt)}',
          if (rate.cancelledBy != null) 'ألغاه ${rate.cancelledBy}',
          if (rate.notes != null) rate.notes!,
        ].join('\n'),
      ),
      trailing:
          rate.status == ValuationRateStatus.scheduled && FinExSession.isManager
          ? TextButton(
              onPressed: _busy ? null : () => _cancel(rate),
              child: const Text('إلغاء المجدول'),
            )
          : Text(switch (rate.status) {
              ValuationRateStatus.current => 'ساري',
              ValuationRateStatus.superseded => 'سابق',
              _ => 'ملغى',
            }),
    ),
  );
}
