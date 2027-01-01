import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/vault_service.dart';
import 'session_context.dart';

/// Movements between the vault and the cashboxes. A manager decides here what
/// the employees of the branch ask for; employees follow their own requests.
class VaultRequestsScreen extends StatefulWidget {
  const VaultRequestsScreen({super.key, this.service, this.allStates = false});

  final VaultService? service;

  /// Starts with every request, rather than what a manager has to decide.
  final bool allStates;

  @override
  State<VaultRequestsScreen> createState() => _VaultRequestsScreenState();
}

class _VaultRequestsScreenState extends State<VaultRequestsScreen> {
  late final VaultService _service = widget.service ?? VaultService();
  late String? _status = FinExSession.isManager && !widget.allStates
      ? 'pending'
      : null;

  List<VaultRequest> _requests = [];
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
        _requests = [];
        _hasMore = false;
      }
    });
    List<VaultRequest>? page;
    String? failure;
    try {
      page = await _service.requests(
        status: _status,
        beforeId: more ? _requests.last.id : null,
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    // The filter may have changed meanwhile.
    if (!mounted || generation != _generation) return;
    setState(() {
      _loading = false;
      _error = failure;
      _requests = [..._requests, ...?page];
      _hasMore = page?.length == VaultService.pageSize;
    });
  }

  Future<void> _change(Future<VaultRequest> Function() send) async {
    setState(() => _busy = true);
    String message;
    try {
      final request = await send();
      message = '${request.title} ${request.money}: ${request.statusLabel}';
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    setState(() => _busy = false);
    await _load();
  }

  Future<void> _decide(VaultRequest item, {required bool approve}) async {
    final reason = await askPayoutReason(
      context,
      title: approve ? 'الموافقة على الطلب' : 'رفض الطلب',
      message: !approve
          ? 'لن يتحرك أي مبلغ.'
          : item.fromVault
          ? 'يُخصم ${item.money} من الخزنة ويُضاف إلى صندوق '
                '${item.requestedBy} فوراً. سلّمه المبلغ نقداً.'
          : 'يُخصم ${item.money} من صندوق ${item.requestedBy} ويُضاف إلى '
                'الخزنة فوراً. استلم المبلغ وعدّه قبل الموافقة.',
      confirmLabel: approve ? 'تأكيد الموافقة' : 'تأكيد الرفض',
      required: !approve,
    );
    if (reason == null || !mounted) return;
    await _change(
      () => _service.decide(
        item.id,
        approve: approve,
        reason: reason.isEmpty ? null : reason,
      ),
    );
  }

  Color _color(VaultRequest item) => switch (item.status) {
    'pending' => context.colors.warning,
    'approved' => context.colors.success,
    _ => context.colors.danger,
  };

  Widget _card(VaultRequest item) => Card(
    key: ValueKey('vault-request-${item.id}'),
    margin: const EdgeInsets.only(bottom: 10),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            '${item.title} بقيمة ${item.money}',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
          ),
          Text(
            item.statusLabel,
            style: TextStyle(fontWeight: FontWeight.bold, color: _color(item)),
          ),
          const SizedBox(height: 6),
          Text(
            'الموظف: ${item.requestedBy} — '
            '${formatHebronDateTime(item.createdAt)}',
          ),
          if (item.notes != null) Text('البيان: ${item.notes}'),
          if (item.decidedBy != null && item.decidedAt != null)
            Text(
              'القرار: ${item.decidedBy} — '
              '${formatHebronDateTime(item.decidedAt!)}',
            ),
          if (item.reason != null) Text('سبب القرار: ${item.reason}'),
          if (item.voucherId != null) Text('رقم السند: #${item.voucherId}'),
          if (item.isPending) ...[
            const SizedBox(height: 6),
            Wrap(
              spacing: 8,
              children: FinExSession.isManager
                  ? [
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
                    ]
                  : [
                      OutlinedButton(
                        onPressed: _busy
                            ? null
                            : () => _change(() => _service.cancel(item.id)),
                        child: const Text('إلغاء الطلب'),
                      ),
                    ],
            ),
          ],
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('طلبات الخزنة'),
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
                labelText: 'حالة الطلب',
                border: OutlineInputBorder(),
              ),
              items: [
                const DropdownMenuItem(child: Text('جميع الحالات')),
                for (final entry in VaultRequest.statusLabels.entries)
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
