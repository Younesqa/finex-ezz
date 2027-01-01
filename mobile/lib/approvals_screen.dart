import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/payout_authorization_service.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';
import 'transfer_details_screen.dart';

/// Requests to pay a transfer at another branch than the receiving one. The
/// manager of the receiving branch decides them; the branch that asked follows
/// its own ones and opens the transfer to pay it.
class ApprovalsScreen extends StatefulWidget {
  const ApprovalsScreen({
    super.key,
    this.service,
    this.transferService,
    this.ownRequests = false,
  });

  final PayoutAuthorizationService? service;
  final TransferService? transferService;

  /// Starts with what the own branch asked for, rather than what a manager has
  /// to decide.
  final bool ownRequests;

  @override
  State<ApprovalsScreen> createState() => _ApprovalsScreenState();
}

class _ApprovalsScreenState extends State<ApprovalsScreen> {
  late final PayoutAuthorizationService _service =
      widget.service ?? PayoutAuthorizationService();
  late final TransferService _transfers =
      widget.transferService ?? TransferService();

  List<PayoutAuthorization> _requests = [];
  late bool _incoming = FinExSession.isManager && !widget.ownRequests;
  late String? _status = _incoming ? 'pending' : null;
  int _skip = 0;
  bool _hasMore = false;
  bool _loading = false;
  bool _busy = false;
  String? _error;
  int _generation = 0;

  bool get _allowed => FinExSession.hasPermission('payout_transfers');

  @override
  void initState() {
    super.initState();
    if (_allowed) _load();
  }

  bool _shown(PayoutAuthorization item) =>
      _incoming ? item.isIncoming : item.isOutgoing;

  Future<void> _load({bool more = false}) async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _requests = [];
        _skip = 0;
        _hasMore = false;
      }
    });
    try {
      // The backend lists both directions together, so a page may hold nothing
      // of the chosen one.
      bool found;
      do {
        final page = await _service.list(status: _status, skip: _skip);
        if (!mounted || generation != _generation) return;
        final known = {for (final item in _requests) item.id};
        final added = page.where((item) => !known.contains(item.id)).toList();
        found = added.any(_shown);
        _requests = [..._requests, ...added];
        _skip += page.length;
        _hasMore = page.length == PayoutAuthorizationService.pageSize;
      } while (_hasMore && !found);
    } on PayoutAuthorizationException catch (error) {
      if (mounted && generation == _generation) _error = error.message;
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
      }
    }
  }

  void _say(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  Future<void> _decide(
    PayoutAuthorization item, {
    required bool approve,
  }) async {
    if (_busy) return;
    final reason = await askPayoutReason(
      context,
      title: approve ? 'الموافقة على الصرف' : 'رفض طلب الصرف',
      message: approve
          ? 'يستطيع فرع ${item.payoutBranchName} صرف الحوالة ${item.reference} '
                'مرة واحدة بدلاً من فرعك.'
          : 'لن يستطيع فرع ${item.payoutBranchName} صرف الحوالة '
                '${item.reference} بهذا الطلب.',
      confirmLabel: approve ? 'تأكيد الموافقة' : 'تأكيد الرفض',
      required: !approve,
    );
    if (reason == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final decided = approve
          ? await _service.approve(
              item.id,
              reason: reason.isEmpty ? null : reason,
            )
          : await _service.reject(item.id, reason);
      if (!mounted) return;
      _say(
        decided.status == 'invalid'
            ? 'لم تعد الحوالة جاهزة للصرف، فأُغلق الطلب دون موافقة.'
            : 'الطلب #${decided.id}: ${decided.statusLabel}',
      );
    } on PayoutAuthorizationException catch (error) {
      if (mounted) _say(error.message);
    }
    if (!mounted) return;
    setState(() => _busy = false);
    await _load();
  }

  Future<void> _openTransfer(PayoutAuthorization item) async {
    if (_busy) return;
    setState(() => _busy = true);
    TransferView? transfer;
    try {
      transfer = await _transfers.findByReference(item.reference);
    } on TransferException catch (error) {
      if (mounted) _say(error.message);
    }
    if (!mounted) return;
    setState(() => _busy = false);
    if (transfer == null) return;
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => TransferDetailsScreen(
          transfer: transfer!,
          service: _transfers,
          authorizationService: _service,
        ),
      ),
    );
    if (mounted) await _load();
  }

  Color _color(PayoutAuthorization item) => switch (item.status) {
    'pending' => context.colors.warning,
    'approved' || 'used' => context.colors.success,
    _ => context.colors.danger,
  };

  Widget _card(PayoutAuthorization item) => Card(
    key: ValueKey('payout-request-${item.id}'),
    margin: const EdgeInsets.only(bottom: 10),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            '#${item.id} • ${item.statusLabel}',
            style: TextStyle(fontWeight: FontWeight.bold, color: _color(item)),
          ),
          const SizedBox(height: 6),
          SelectableText('رقم الحوالة: ${item.reference}'),
          Text('فرع الاستلام: ${item.receivingBranchName}'),
          Text('الفرع طالب الصرف: ${item.payoutBranchName}'),
          Text(
            'مقدم الطلب: ${item.requestedBy} — '
            '${formatHebronDateTime(item.requestedAt)}',
          ),
          Text('السبب: ${item.reason}'),
          if (item.decidedBy != null && item.decidedAt != null)
            Text(
              'القرار: ${item.decidedBy} — '
              '${formatHebronDateTime(item.decidedAt!)}',
            ),
          if (item.decisionReason != null)
            Text('سبب القرار: ${item.decisionReason}'),
          if (item.expiresAt != null)
            Text('صلاحية الموافقة: ${formatHebronDateTime(item.expiresAt!)}'),
          if (item.isPending && item.isIncoming && FinExSession.isManager)
            Wrap(
              spacing: 8,
              children: [
                FilledButton(
                  onPressed: _busy ? null : () => _decide(item, approve: true),
                  child: const Text('موافقة'),
                ),
                OutlinedButton(
                  onPressed: _busy ? null : () => _decide(item, approve: false),
                  child: const Text('رفض'),
                ),
              ],
            )
          else if (item.isOutgoing)
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: TextButton.icon(
                onPressed: _busy ? null : () => _openTransfer(item),
                icon: const Icon(Icons.receipt_long_outlined),
                label: Text(
                  item.isApproved ? 'متابعة صرف الحوالة' : 'فتح الحوالة',
                ),
              ),
            ),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final appBar = AppBar(
      title: const Text('موافقات الصرف في فرع آخر'),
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
    );
    if (!_allowed) {
      return Scaffold(
        appBar: appBar,
        body: const Center(child: Text('ليست لديك صلاحية صرف الحوالات.')),
      );
    }
    final shown = _requests.where(_shown).toList();
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: appBar,
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(14),
            children: [
              if (FinExSession.isManager) ...[
                SegmentedButton<bool>(
                  segments: const [
                    ButtonSegment(value: true, label: Text('واردة إلى فرعي')),
                    ButtonSegment(value: false, label: Text('طلبات فرعي')),
                  ],
                  selected: {_incoming},
                  onSelectionChanged: (value) {
                    _incoming = value.single;
                    _load();
                  },
                ),
                const SizedBox(height: 12),
              ],
              DropdownButtonFormField<String?>(
                initialValue: _status,
                decoration: const InputDecoration(
                  labelText: 'حالة الطلب',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem(child: Text('جميع الحالات')),
                  for (final entry in PayoutAuthorization.statusLabels.entries)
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
              else if (!_loading && shown.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(20),
                  child: Text('لا توجد طلبات.', textAlign: TextAlign.center),
                ),
              for (final item in shown) _card(item),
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
}
