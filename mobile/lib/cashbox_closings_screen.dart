import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/cashbox_closing_service.dart';
import 'session_context.dart';

/// The closings of the branch, where a manager decides about differences;
/// employees see their own.
class CashboxClosingsScreen extends StatefulWidget {
  const CashboxClosingsScreen({super.key, this.service, this.allStates = false});

  final CashboxClosingService? service;

  /// Starts with every closing, rather than what a manager has to decide.
  final bool allStates;

  @override
  State<CashboxClosingsScreen> createState() => _CashboxClosingsScreenState();
}

class _CashboxClosingsScreenState extends State<CashboxClosingsScreen> {
  late final CashboxClosingService _service =
      widget.service ?? CashboxClosingService();
  late String? _status = FinExSession.isManager && !widget.allStates
      ? 'pending'
      : null;

  List<CashboxClosing> _closings = [];
  bool _hasMore = false;
  bool _loading = false;
  bool _busy = false;
  String? _error;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool more = false}) async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _closings = [];
        _hasMore = false;
      }
    });
    List<CashboxClosing>? page;
    String? failure;
    try {
      page = await _service.closings(
        status: _status,
        beforeId: more ? _closings.last.id : null,
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    // The filter may have changed meanwhile.
    if (!mounted || generation != _generation) return;
    setState(() {
      _loading = false;
      _error = failure;
      _closings = [..._closings, ...?page];
      _hasMore = page?.length == CashboxClosingService.pageSize;
    });
  }

  Future<void> _decide(CashboxClosing item, {required bool approve}) async {
    final reason = await askPayoutReason(
      context,
      title: approve ? 'الموافقة على الإغلاق' : 'رفض الإغلاق',
      message: approve
          ? 'يُسجل على صندوق ${item.employee}: ${item.differences}. '
                'تُرحّل الفروقات محاسبياً فوراً ويُغلق الصندوق.'
          : 'يعود صندوق ${item.employee} مفتوحاً ليعيد العد، '
                'ولن تُسجل أي فروقات.',
      confirmLabel: approve ? 'تأكيد الموافقة' : 'تأكيد الرفض',
      required: !approve,
    );
    if (reason == null || !mounted) return;
    setState(() => _busy = true);
    String message;
    try {
      final done = await _service.decide(
        item.id,
        approve: approve,
        reason: reason.isEmpty ? null : reason,
      );
      message = 'إغلاق صندوق ${done.employee}: ${done.statusLabel}';
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    setState(() => _busy = false);
    await _load();
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('إغلاقات الصناديق'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(14),
          children: [
            DropdownButtonFormField<String?>(
              initialValue: _status,
              decoration: const InputDecoration(
                labelText: 'حالة الإغلاق',
                border: OutlineInputBorder(),
              ),
              items: [
                const DropdownMenuItem(child: Text('جميع الحالات')),
                for (final entry in CashboxClosing.statusLabels.entries)
                  DropdownMenuItem(value: entry.key, child: Text(entry.value)),
              ],
              onChanged: (value) {
                _status = value;
                _load();
              },
            ),
            const SizedBox(height: 14),
            if (_error != null)
              ListTile(
                title: Text(_error!),
                trailing: IconButton(
                  tooltip: 'إعادة المحاولة',
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                ),
              )
            else if (!_loading && _closings.isEmpty)
              const Padding(
                padding: EdgeInsets.all(20),
                child: Text('لا توجد إغلاقات.', textAlign: TextAlign.center),
              ),
            for (final item in _closings)
              CashboxClosingCard(
                closing: item,
                actions: [
                  if (item.isPending && FinExSession.isManager) ...[
                    FilledButton(
                      onPressed: _busy
                          ? null
                          : () => _decide(item, approve: true),
                      child: const Text('موافقة'),
                    ),
                    OutlinedButton(
                      onPressed: _busy
                          ? null
                          : () => _decide(item, approve: false),
                      child: const Text('رفض'),
                    ),
                  ],
                ],
              ),
            if (_loading)
              const Center(child: CircularProgressIndicator())
            else if (_hasMore)
              TextButton(
                onPressed: () => _load(more: true),
                child: const Text('تحميل المزيد'),
              ),
          ],
        ),
      ),
    ),
  );
}

class CashboxClosingCard extends StatelessWidget {
  const CashboxClosingCard({
    super.key,
    required this.closing,
    this.actions = const [],
  });

  final CashboxClosing closing;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'إغلاق #${closing.id} — ${closing.employee}',
              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
            ),
            Text(
              closing.statusLabel,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: switch (closing.status) {
                  'pending' => colors.warning,
                  'closed' => colors.success,
                  _ => colors.danger,
                },
              ),
            ),
            Text(
              closing.differences.isEmpty
                  ? 'النقد مطابق'
                  : 'الفروقات: ${closing.differences}',
            ),
            const SizedBox(height: 6),
            if (closing.openedAt case final time?)
              Text('بداية الوردية: ${formatHebronDateTime(time)}'),
            Text('وقت الإغلاق: ${formatHebronDateTime(closing.createdAt)}'),
            if (closing.reopenedAt case final time?)
              Text('الوردية التالية: ${formatHebronDateTime(time)}'),
            if (closing.notes != null) Text('ملاحظات: ${closing.notes}'),
            if (closing.decidedBy != null)
              Text(
                'القرار: ${closing.decidedBy} — '
                '${formatHebronDateTime(closing.decidedAt!)}',
              ),
            if (closing.reason != null) Text('سبب القرار: ${closing.reason}'),
            if (closing.voucherId != null)
              Text('رقم السند: #${closing.voucherId}'),
            for (final item in closing.currencies) ...[
              const Divider(),
              ShiftCurrencyLines(item),
            ],
            if (actions.isNotEmpty) ...[
              const SizedBox(height: 10),
              Wrap(spacing: 8, children: actions),
            ],
          ],
        ),
      ),
    );
  }
}

/// How the balance of one currency came about, and what was counted.
class ShiftCurrencyLines extends StatelessWidget {
  const ShiftCurrencyLines(this.item, {super.key});

  final ShiftCurrency item;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(item.currency, style: const TextStyle(fontWeight: FontWeight.bold)),
      for (final (label, amount) in [
        ('أول الوردية', item.opening),
        ('الداخل', item.totalIn),
        ('الخارج', item.totalOut),
        ('رصيد النظام', item.expected),
        if (item.counted case final counted?) ('المعدود', counted),
      ])
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Flexible(child: Text(label)),
            Text(amount, textDirection: TextDirection.ltr),
          ],
        ),
    ],
  );
}
