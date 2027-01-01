import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';
import 'transfer_details_screen.dart';

/// Large transfers of employees, which a manager of the branch has to approve
/// before their money enters the employee's cashbox. Managers decide them here; employees follow
/// their own ones.
class TransferRequestsScreen extends StatefulWidget {
  const TransferRequestsScreen({
    super.key,
    this.service,
    this.allStates = false,
  });

  final TransferService? service;

  /// Starts with every request, rather than what a manager has to decide.
  final bool allStates;

  @override
  State<TransferRequestsScreen> createState() => _TransferRequestsScreenState();
}

class _TransferRequestsScreenState extends State<TransferRequestsScreen> {
  late final TransferService _service = widget.service ?? TransferService();
  late String? _status = FinExSession.isManager && !widget.allStates
      ? 'pending'
      : null;

  List<TransferApproval> _requests = [];
  bool _hasMore = false;
  bool _loading = false;
  bool _busy = false;
  String? _error;
  int _generation = 0;

  bool get _allowed => FinExSession.hasPermission('issue_transfers');

  @override
  void initState() {
    super.initState();
    if (_allowed) _load();
  }

  Future<void> _load({bool more = false}) async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _requests = [];
        _hasMore = false;
      }
    });
    try {
      final page = await _service.approvals(
        status: _status,
        beforeId: more ? _requests.last.transfer.transactionId : null,
      );
      if (!mounted || generation != _generation) return;
      _requests = [..._requests, ...page];
      _hasMore = page.length == TransferService.listLimit;
    } on TransferException catch (error) {
      if (mounted && generation == _generation) _error = error.message;
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
      }
    }
  }

  void _say(String message) => ScaffoldMessenger.of(context)
      .showSnackBar(SnackBar(content: Text(message)));

  Future<void> _decide(TransferApproval item, {required bool approve}) async {
    if (_busy) return;
    final transfer = item.transfer;
    final money = '${transfer.amount} ${transfer.currencyCode}';
    final reason = await askPayoutReason(
      context,
      title: approve ? 'الموافقة على الحوالة' : 'رفض الحوالة',
      message: approve
          ? 'يُضاف ${transfer.total} ${transfer.currencyCode} إلى صندوق الموظف '
                '${item.requestedBy} فوراً: المبلغ ${transfer.amount} والعمولة '
                '${transfer.fee}. يستلمه الموظف نقداً من '
                '${transfer.senderName ?? 'المرسل'}.'
          : 'تُغلق حوالة بقيمة $money نهائياً، ولا يدخل مبلغها أي صندوق.',
      confirmLabel: approve ? 'تأكيد الموافقة' : 'تأكيد الرفض',
      required: !approve,
    );
    if (reason == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final decided = await _service.decideApproval(
        transfer.transactionId,
        approve: approve,
        reason: reason.isEmpty ? null : reason,
      );
      if (mounted) _say('حوالة بقيمة $money: ${decided.statusLabel}');
    } on TransferException catch (error) {
      if (mounted) _say(error.message);
    }
    if (!mounted) return;
    setState(() => _busy = false);
    await _load();
  }

  Future<void> _open(TransferApproval item) async {
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) =>
            TransferDetailsScreen(transfer: item.transfer, service: _service),
      ),
    );
    if (mounted) await _load();
  }

  Color _color(TransferApproval item) => switch (item.status) {
    'pending' => context.colors.warning,
    'approved' => context.colors.success,
    _ => context.colors.danger,
  };

  Widget _card(TransferApproval item) {
    final transfer = item.transfer;
    return Card(
      key: ValueKey('transfer-request-${transfer.transactionId}'),
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'طلب حوالة بقيمة ${transfer.amount} ${transfer.currencyCode}',
              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
            ),
            Text(
              item.statusLabel,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: _color(item),
              ),
            ),
            const SizedBox(height: 6),
            if (transfer.currencyCode != 'USD')
              Text('ما يعادل: ${item.amountUsd} USD'),
            Text('العمولة: ${transfer.fee} ${transfer.currencyCode}'),
            Text('المرسل: ${transfer.senderName ?? '-'}'),
            Text('المستفيد: ${transfer.beneficiaryName ?? '-'}'),
            Text('فرع الاستلام: ${transfer.receivingBranchName ?? '-'}'),
            Text(
              'الموظف: ${item.requestedBy} — '
              '${formatHebronDateTime(item.requestedAt)}',
            ),
            if (item.reviewedBy != null && item.reviewedAt != null)
              Text(
                'القرار: ${item.reviewedBy} — '
                '${formatHebronDateTime(item.reviewedAt!)}',
              ),
            if (item.reviewNotes != null)
              Text('سبب القرار: ${item.reviewNotes}'),
            const SizedBox(height: 6),
            Wrap(
              spacing: 8,
              children: [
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
                TextButton.icon(
                  onPressed: _busy ? null : () => _open(item),
                  icon: const Icon(Icons.receipt_long_outlined),
                  label: const Text('فتح الحوالة'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('موافقات إصدار الحوالات'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          if (_allowed)
            IconButton(
              tooltip: 'تحديث',
              onPressed: _loading ? null : _load,
              icon: const Icon(Icons.refresh),
            ),
        ],
      ),
      body: !_allowed
          ? const Center(child: Text('ليست لديك صلاحية إصدار الحوالات.'))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.all(14),
                children: [
                  DropdownButtonFormField<String?>(
                    initialValue: _status,
                    decoration: const InputDecoration(
                      labelText: 'حالة الطلب',
                      border: OutlineInputBorder(),
                    ),
                    items: [
                      const DropdownMenuItem(child: Text('جميع الحالات')),
                      for (final entry in TransferApproval.statusLabels.entries)
                        DropdownMenuItem(
                          value: entry.key,
                          child: Text(entry.value),
                        ),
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
                  else if (!_loading && _requests.isEmpty)
                    const Padding(
                      padding: EdgeInsets.all(20),
                      child: Text('لا توجد طلبات.', textAlign: TextAlign.center),
                    ),
                  for (final item in _requests) _card(item),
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
