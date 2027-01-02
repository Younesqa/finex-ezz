import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'exchange_receipt.dart';
import 'payout_reason_dialog.dart';
import 'services/exchange_service.dart';
import 'session_context.dart';

/// The user's own exchanges and, for a manager, those of the branch. Managers
/// decide the pending ones here; employees may cancel their own.
class ExchangeRecordsScreen extends StatefulWidget {
  const ExchangeRecordsScreen({
    super.key,
    this.pendingOnly = false,
    this.service,
  });

  final bool pendingOnly;
  final ExchangeService? service;

  @override
  State<ExchangeRecordsScreen> createState() => _ExchangeRecordsScreenState();
}

class _ExchangeRecordsScreenState extends State<ExchangeRecordsScreen> {
  late final ExchangeService _service = widget.service ?? ExchangeService();
  List<ExchangeRecord>? _records;
  String? _error;
  int? _deciding;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final records = await _service.list(pendingOnly: widget.pendingOnly);
      if (mounted) {
        setState(() {
          _records = records;
          _error = null;
        });
      }
    } on TransferException catch (error) {
      if (mounted) setState(() => _error = error.message);
    }
  }

  Future<void> _decide(ExchangeRecord record, String decision) async {
    final title = switch (decision) {
      'approve' => 'الموافقة على العملية وتنفيذها',
      'reject' => 'رفض العملية',
      _ => 'إلغاء الطلب',
    };
    var notes = '';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(_describe(record)),
              if (decision == 'approve') ...[
                const SizedBox(height: 8),
                Text('تتحرك الأموال الآن من صندوق ${record.employeeName}.'),
              ],
              const SizedBox(height: 12),
              TextField(
                maxLength: 500,
                decoration: const InputDecoration(
                  labelText: 'ملاحظات (اختياري)',
                  border: OutlineInputBorder(),
                ),
                onChanged: (value) => notes = value,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تأكيد'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await _settle(
      record,
      () => _service.decide(record.id, decision, notes: notes),
    );
  }

  /// Takes a completed exchange back, for a manager on the same day.
  Future<void> _cancel(ExchangeRecord record) async {
    final reason = await askPayoutReason(
      context,
      title: 'إلغاء العملية #${record.id}',
      message:
          'يعود ${record.paid} إلى صندوق ${record.employeeName}، ويخرج منه '
          '${record.received} ليُسلَّم إلى الزبون. تبقى العملية في السجل '
          'بعلامة «ملغاة»، ولا يمكن التراجع عن الإلغاء.',
      confirmLabel: 'إلغاء العملية',
    );
    if (reason == null || !mounted) return;
    await _settle(record, () => _service.cancel(record.id, reason));
  }

  Future<void> _settle(
    ExchangeRecord record,
    Future<ExchangeRecord> Function() send,
  ) async {
    setState(() => _deciding = record.id);
    String message;
    try {
      final done = await send();
      message = 'العملية #${done.id}: ${done.statusLabel}';
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
    await _load();
    if (mounted) setState(() => _deciding = null);
  }

  String _describe(ExchangeRecord record) => [
    'الشركة تستلم: ${record.received}',
    'الشركة تدفع: ${record.paid}',
    'سعر الصرف: ${record.rate}',
    if (record.isPending)
      'السعر المعتمد الآن: ${record.currentRate ?? 'غير موجود'}',
    if (record.customerName != null) 'الزبون: ${record.customerName}',
    'الموظف: ${record.employeeName}',
    if (record.notes != null) 'ملاحظات: ${record.notes}',
    if (record.reviewedBy != null) 'المراجعة: ${record.reviewedBy}',
    if (record.reviewNotes != null)
      'ملاحظات المراجعة: ${record.reviewNotes}',
    if (record.cancelReason != null) 'سبب الإلغاء: ${record.cancelReason}',
  ].join('\n');

  Widget _card(ExchangeRecord record) {
    final time = record.createdAt;
    String two(int value) => value.toString().padLeft(2, '0');
    final busy = _deciding != null;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '#${record.id} • ${record.isBuy ? 'شراء' : 'بيع'} '
              '${record.base}/${record.quote}',
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            Text(
              '${record.statusLabel} • ${time.year}-${two(time.month)}-'
              '${two(time.day)} ${two(time.hour)}:${two(time.minute)}',
              style: TextStyle(
                color: record.isPending ? context.colors.warning : context.colors.neutral,
              ),
            ),
            const SizedBox(height: 6),
            Text(_describe(record)),
            if (record.isPending)
              Wrap(
                spacing: 8,
                children: [
                  if (FinExSession.isManager) ...[
                    FilledButton(
                      onPressed: busy ? null : () => _decide(record, 'approve'),
                      child: const Text('موافقة'),
                    ),
                    OutlinedButton(
                      onPressed: busy ? null : () => _decide(record, 'reject'),
                      child: const Text('رفض'),
                    ),
                  ] else
                    OutlinedButton(
                      onPressed: busy ? null : () => _decide(record, 'cancel'),
                      child: const Text('إلغاء الطلب'),
                    ),
                ],
              )
            else if (record.isCompleted)
              Wrap(
                spacing: 8,
                children: [
                  TextButton.icon(
                    onPressed: () => printExchangeReceipt(context, record),
                    icon: const Icon(Icons.print_outlined),
                    label: const Text('طباعة السند'),
                  ),
                  if (record.canCancel)
                    TextButton.icon(
                      onPressed: busy ? null : () => _cancel(record),
                      icon: const Icon(Icons.undo),
                      label: const Text('إلغاء العملية'),
                      style: TextButton.styleFrom(
                        foregroundColor: context.colors.danger,
                      ),
                    ),
                ],
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final records = _records;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            widget.pendingOnly ? 'موافقات بيع وشراء العملات' : 'سجل عمليات الصرافة',
          ),
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (_error != null)
                ListTile(
                  title: Text(_error!),
                  trailing: IconButton(
                    onPressed: _load,
                    icon: const Icon(Icons.refresh),
                  ),
                )
              else if (records == null)
                const Center(child: CircularProgressIndicator())
              else if (records.isEmpty)
                Center(
                  child: Text(
                    widget.pendingOnly
                        ? 'لا توجد طلبات بانتظار الموافقة'
                        : 'لا توجد عمليات صرافة بعد',
                  ),
                ),
              for (final record in records ?? const <ExchangeRecord>[])
                _card(record),
            ],
          ),
        ),
      ),
    );
  }
}
