import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'services/voucher_service.dart';
import 'session_context.dart';

/// The posted cash vouchers: of the branch for a manager, else the own ones.
class VouchersScreen extends StatefulWidget {
  const VouchersScreen({super.key, this.service});

  final VoucherService? service;

  @override
  State<VouchersScreen> createState() => _VouchersScreenState();
}

class _VouchersScreenState extends State<VouchersScreen> {
  late final VoucherService _service = widget.service ?? VoucherService();
  final _number = TextEditingController();
  String? _kind;
  DateTime? _from, _to;
  List<Voucher> _vouchers = [];
  bool _loading = true, _more = false;
  String? _error;
  int _request = 0;
  bool _voiding = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  Future<void> _load({bool next = false}) async {
    final request = ++_request;
    setState(() {
      if (!next) _vouchers = [];
      _more = false;
      _error = null;
      _loading = true;
    });
    final to = _to;
    List<Voucher> page = [];
    String? failure;
    try {
      page = await _service.list(
        kind: _kind,
        from: _from,
        // The chosen day counts to its end.
        to: to == null ? null : DateTime(to.year, to.month, to.day + 1),
        number: int.tryParse(_number.text),
        skip: _vouchers.length,
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      // One that was posted meanwhile moves the others to the next page.
      final known = {for (final voucher in _vouchers) voucher.id};
      _vouchers = [
        ..._vouchers,
        ...page.where((voucher) => !known.contains(voucher.id)),
      ];
      _more = page.length == VoucherService.pageSize;
      _error = failure;
      _loading = false;
    });
  }

  Future<void> _void(Voucher voucher) async {
    if (_voiding) return;
    final reason = await askPayoutReason(
      context,
      title: 'إلغاء السند #${voucher.id}',
      message: voucher.isCustomerTransfer
          ? '${voucher.label}: ${voucher.description}\n'
                'يعود المبلغ إلى حساب الزبون المحوِّل، ويبقى السند ظاهراً '
                'بعلامة «ملغى». لا يمكن التراجع عن الإلغاء.'
          : '${voucher.category ?? voucher.label}: '
                '${voucher.movements.map((movement) => movement.text).join('، ')}\n'
                'يعود المبلغ إلى صندوق ${voucher.performedBy}، ويبقى السند ظاهراً '
                'بعلامة «ملغى». لا يمكن التراجع عن الإلغاء.',
      confirmLabel: 'إلغاء السند',
    );
    if (reason == null || !mounted) return;
    setState(() => _voiding = true);
    var message =
        'أُلغي السند #${voucher.id} وعاد المبلغ إلى '
        '${voucher.isCustomerTransfer ? 'حساب الزبون المحوِّل' : 'الصندوق'}.';
    try {
      await (voucher.isCustomerTransfer
          ? _service.voidCustomerTransfer(voucher.id, reason)
          : _service.voidExpense(voucher.id, reason));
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

  Future<void> _chooseDate(bool start) async {
    final date = await showDatePicker(
      context: context,
      initialDate: (start ? _from : _to) ?? DateTime.now(),
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (date == null || !mounted) return;
    setState(() => start ? _from = date : _to = date);
    await _load();
  }

  Widget _dateButton(String label, DateTime? date, bool start) => Expanded(
    child: OutlinedButton.icon(
      onPressed: () => _chooseDate(start),
      icon: const Icon(Icons.calendar_today_outlined, size: 17),
      label: Text(date == null ? label : '$label ${formatDate(date)}'),
    ),
  );

  Widget _card(Voucher voucher) {
    final colors = context.colors;
    final description = [
      voucher.category,
      voucher.transferReference,
      voucher.description,
      if (voucher.voidsId != null) 'السند الملغى #${voucher.voidsId}',
    ].nonNulls.join(' — ');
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
                    voucher.label,
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: colors.ink,
                    ),
                  ),
                ),
                Text('#${voucher.id}', style: TextStyle(color: colors.muted)),
              ],
            ),
            if (description.isNotEmpty)
              Text(description, style: TextStyle(color: colors.ink)),
            for (final movement in voucher.movements)
              Text(
                '${movement.isDeposit ? 'قبض' : 'دفع'}: ${movement.text}',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: movement.isDeposit ? colors.success : colors.danger,
                ),
              ),
            Text(
              '${formatHebronDateTime(voucher.createdAt)} — '
              '${voucher.performedBy}',
              style: TextStyle(fontSize: 12, color: colors.muted),
            ),
            if (voucher.voidReason != null)
              Text(
                'ملغى — ${voucher.voidReason}',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: colors.warning,
                ),
              ),
            // The server lets only managers do it.
            if (voucher.canBeVoided && FinExSession.isManager)
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: TextButton.icon(
                  onPressed: _voiding ? null : () => _void(voucher),
                  icon: const Icon(Icons.undo),
                  label: const Text('إلغاء السند'),
                  style: TextButton.styleFrom(foregroundColor: colors.danger),
                ),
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
        title: const Text('قائمة السندات'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(
              FinExSession.isManager
                  ? 'كل السندات المرحّلة في فرعك.'
                  : 'السندات التي نفذتها أنت.',
              style: TextStyle(color: context.colors.muted),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<String?>(
              initialValue: _kind,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: 'نوع السند',
                border: const OutlineInputBorder(),
                filled: true,
                fillColor: context.colors.field,
              ),
              items: [
                const DropdownMenuItem(child: Text('الكل')),
                for (final MapEntry(:key, :value) in voucherKinds.entries)
                  DropdownMenuItem(value: key, child: Text(value)),
              ],
              onChanged: (value) {
                _kind = value;
                _load();
              },
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                _dateButton('من', _from, true),
                const SizedBox(width: 8),
                _dateButton('إلى', _to, false),
                if (_from != null || _to != null)
                  IconButton(
                    tooltip: 'كل التواريخ',
                    onPressed: () {
                      _from = _to = null;
                      _load();
                    },
                    icon: const Icon(Icons.clear),
                  ),
              ],
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _number,
              keyboardType: TextInputType.number,
              inputFormatters: [
                FilteringTextInputFormatter.digitsOnly,
                LengthLimitingTextInputFormatter(15),
              ],
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => _load(),
              decoration: InputDecoration(
                labelText: 'رقم السند (اختياري)',
                border: const OutlineInputBorder(),
                filled: true,
                fillColor: context.colors.field,
                suffixIcon: IconButton(
                  tooltip: 'بحث',
                  onPressed: _load,
                  icon: const Icon(Icons.search),
                ),
              ),
            ),
            const SizedBox(height: 12),
            for (final voucher in _vouchers) _card(voucher),
            if (_loading) const LinearProgressIndicator(),
            if (_error != null) ...[
              Text(
                _error!,
                textAlign: TextAlign.center,
                style: TextStyle(color: context.colors.danger),
              ),
              TextButton.icon(
                onPressed: () => _load(next: true),
                icon: const Icon(Icons.refresh),
                label: const Text('إعادة المحاولة'),
              ),
            ],
            if (!_loading && _error == null && _vouchers.isEmpty)
              Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  'لا توجد سندات بهذه الشروط.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.muted),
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
