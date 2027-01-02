import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/vault_service.dart';
import 'services/voucher_service.dart';
import 'vault_movement_screen.dart';

/// What the owner put into the branch. A manager deposits it into the vault and
/// voids a deposit that was wrong.
class CapitalScreen extends StatefulWidget {
  const CapitalScreen({super.key, this.service, this.vaultService});

  final VoucherService? service;
  final VaultService? vaultService;

  @override
  State<CapitalScreen> createState() => _CapitalScreenState();
}

class _CapitalScreenState extends State<CapitalScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  List<String>? _totals;
  List<CapitalDeposit> _deposits = [];
  bool _loading = true, _more = false, _voiding = false;
  String? _error;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool next = false}) async {
    final request = ++_request;
    setState(() {
      if (!next) {
        // No old total is shown as if it were the present one.
        _totals = null;
        _deposits = [];
      }
      _more = false;
      _error = null;
      _loading = true;
    });
    Capital? capital;
    String? failure;
    try {
      capital = await _service.capital(skip: _deposits.length);
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      if (capital != null) {
        _totals = capital.totals;
        // One that was deposited meanwhile moves the others to the next page.
        final known = {for (final deposit in _deposits) deposit.id};
        _deposits = [
          ..._deposits,
          ...capital.deposits.where((deposit) => !known.contains(deposit.id)),
        ];
        _more = capital.deposits.length == VoucherService.pageSize;
      }
      _error = failure;
      _loading = false;
    });
  }

  Future<void> _deposit() async {
    await Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => VaultMovementScreen(
          operation: VaultOperation.capital,
          service: widget.vaultService,
        ),
      ),
    );
    if (mounted) await _load();
  }

  Future<void> _void(CapitalDeposit deposit) async {
    if (_voiding) return;
    final reason = await askPayoutReason(
      context,
      title: 'إلغاء إيداع رأس المال #${deposit.id}',
      message:
          'يخرج ${deposit.amount} من ${deposit.place} بقيد عكسي، ويبقى الإيداع '
          'ظاهراً بعلامة «ملغى». لا يمكن التراجع عن الإلغاء.',
      confirmLabel: 'إلغاء الإيداع',
    );
    if (reason == null || !mounted) return;
    setState(() => _voiding = true);
    var message = 'أُلغي إيداع رأس المال #${deposit.id}.';
    try {
      await _service.voidCapital(deposit.id, reason);
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    setState(() => _voiding = false);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    // Even after an error: the answer may have been lost on its way.
    await _load();
  }

  Widget _totalCard(List<String> totals) => Card(
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'رأس المال المسجل لفرعك',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const Divider(),
          for (final total in totals)
            Text(
              total,
              style: TextStyle(height: 1.7, color: context.colors.ink),
            ),
        ],
      ),
    ),
  );

  Widget _card(CapitalDeposit deposit) {
    final colors = context.colors;
    return Card(
      color: colors.surface,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'إيداع في ${deposit.place}',
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: colors.ink,
                    ),
                  ),
                ),
                Text('#${deposit.id}', style: TextStyle(color: colors.muted)),
              ],
            ),
            Text(
              deposit.amount,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: deposit.voidReason == null
                    ? colors.success
                    : colors.muted,
              ),
            ),
            if (deposit.notes != null)
              Text(deposit.notes!, style: TextStyle(color: colors.ink)),
            Text(
              '${formatHebronDateTime(deposit.createdAt)} — '
              '${deposit.performedBy}',
              style: TextStyle(fontSize: 12, color: colors.muted),
            ),
            if (deposit.voidReason != null)
              Text(
                'ملغى — ${deposit.voidReason}',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: colors.warning,
                ),
              )
            else
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: TextButton.icon(
                  onPressed: _voiding ? null : () => _void(deposit),
                  icon: const Icon(Icons.undo),
                  label: const Text('إلغاء الإيداع'),
                  style: TextButton.styleFrom(foregroundColor: colors.danger),
                ),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, totals = _totals;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('رأس مال الفرع'),
          centerTitle: true,
          backgroundColor: colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                'المال الذي وضعه المالك في الفرع. يدخل إلى الخزنة، ومنها تُغذّى '
                'صناديق الموظفين. لا تسجّل المبلغ نفسه في «الأرصدة الافتتاحية» '
                'أيضاً، حتى لا يُحتسب مرتين.',
                style: TextStyle(color: colors.muted),
              ),
              const SizedBox(height: 12),
              if (totals != null) _totalCard(totals),
              const SizedBox(height: 8),
              FilledButton.icon(
                onPressed: _voiding ? null : _deposit,
                style: FilledButton.styleFrom(
                  backgroundColor: AppColors.gold,
                  foregroundColor: AppColors.onGold,
                  padding: const EdgeInsets.all(14),
                ),
                icon: const Icon(Icons.savings_outlined),
                label: const Text('إيداع رأس مال في الخزنة'),
              ),
              const SizedBox(height: 12),
              for (final deposit in _deposits) _card(deposit),
              if (_loading) const LinearProgressIndicator(),
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: colors.danger),
                ),
                TextButton.icon(
                  onPressed: () => _load(next: true),
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ],
              if (!_loading && _error == null && _deposits.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    'لم يُسجَّل أي رأس مال لفرعك بعد.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: colors.muted),
                  ),
                ),
              if (_more)
                TextButton(
                  onPressed: () => _load(next: true),
                  child: const Text('عرض المزيد'),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
