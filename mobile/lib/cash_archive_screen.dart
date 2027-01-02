import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'services/cashbox_service.dart' show cashboxCurrencies;
import 'services/voucher_service.dart';

/// Every cash movement of the branch, of all cashboxes and the vault. Read-only
/// and only for managers.
class CashArchiveScreen extends StatefulWidget {
  const CashArchiveScreen({super.key, this.service});

  final VoucherService? service;

  @override
  State<CashArchiveScreen> createState() => _CashArchiveScreenState();
}

class _CashArchiveScreenState extends State<CashArchiveScreen> {
  /// In the choice of the cashbox, next to the ids of employees.
  static const _vault = 0;

  late final VoucherService _service = widget.service ?? VoucherService();
  int? _cashbox;
  String? _currency;
  bool? _deposits;
  DateTime? _from, _to;
  List<(int, String)> _owners = [];
  CashArchive? _archive;
  List<CashArchiveMovement> _movements = [];
  bool _loading = true;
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
        // No old total is shown under a new filter.
        _archive = null;
        _movements = [];
      }
      _error = null;
      _loading = true;
    });
    final to = _to;
    CashArchive? archive;
    String? failure;
    try {
      archive = await _service.cashArchive(
        userId: _cashbox == _vault ? null : _cashbox,
        vault: _cashbox == _vault,
        currency: _currency,
        deposits: _deposits,
        from: _from,
        // The chosen day counts to its end.
        to: to == null ? null : DateTime(to.year, to.month, to.day + 1),
        skip: _movements.length,
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted || request != _request) return;
    setState(() {
      if (archive != null) {
        _archive = archive;
        _owners = archive.owners;
        // One that was recorded meanwhile moves the others to the next page.
        final known = {for (final movement in _movements) movement.id};
        _movements = [
          ..._movements,
          ...archive.movements.where((item) => !known.contains(item.id)),
        ];
      }
      _error = failure;
      _loading = false;
    });
  }

  Future<void> _chooseDate(bool start) async {
    final date = await showDatePicker(
      context: context,
      initialDate: (start ? _from : _to) ?? DateTime.now(),
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (date == null || !mounted) return;
    start ? _from = date : _to = date;
    await _load();
  }

  Widget _dateButton(String label, DateTime? date, bool start) => Expanded(
    child: OutlinedButton.icon(
      onPressed: () => _chooseDate(start),
      icon: const Icon(Icons.calendar_today_outlined, size: 17),
      label: Text(date == null ? label : '$label ${formatDate(date)}'),
    ),
  );

  Widget _choice<T>(
    String key,
    String label,
    T? value,
    List<(T?, String)> items,
    void Function(T?) choose,
  ) => DropdownButtonFormField<T?>(
    key: ValueKey(key),
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(
      labelText: label,
      border: const OutlineInputBorder(),
      filled: true,
      fillColor: context.colors.field,
    ),
    items: [
      for (final (value, text) in items)
        DropdownMenuItem(
          value: value,
          child: Text(text, overflow: TextOverflow.ellipsis),
        ),
    ],
    onChanged: (value) {
      choose(value);
      _load();
    },
  );

  List<Widget> _filters() => [
    _choice<int>('archive-cashbox', 'الصندوق', _cashbox, [
      (null, 'كل الصناديق والخزنة'),
      (_vault, 'خزنة الفرع'),
      for (final (id, name) in _owners) (id, 'صندوق $name'),
    ], (value) => _cashbox = value),
    const SizedBox(height: 10),
    Row(
      children: [
        Expanded(
          child: _choice<String>('archive-currency', 'العملة', _currency, [
            (null, 'الكل'),
            for (final (code, _) in cashboxCurrencies) (code, code),
          ], (value) => _currency = value),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: _choice<bool>('archive-type', 'الحركة', _deposits, const [
            (null, 'الكل'),
            (true, 'قبض'),
            (false, 'دفع'),
          ], (value) => _deposits = value),
        ),
      ],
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
  ];

  Widget _totals(CashArchive archive) {
    final colors = context.colors;
    return Card(
      color: colors.surface,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'عدد الحركات: ${archive.count}',
              style: TextStyle(fontWeight: FontWeight.bold, color: colors.ink),
            ),
            for (final total in archive.totals) ...[
              const Divider(),
              Text(
                total.currency,
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: colors.ink,
                ),
              ),
              Text(
                'مجموع القبض: ${total.totalIn}',
                style: TextStyle(color: colors.success),
              ),
              Text(
                'مجموع الدفع: ${total.totalOut}',
                style: TextStyle(color: colors.danger),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _card(CashArchiveMovement movement) {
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
                    movement.label,
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: colors.ink,
                    ),
                  ),
                ),
                if (movement.voucherId != null)
                  Text(
                    'سند #${movement.voucherId}',
                    style: TextStyle(color: colors.muted),
                  ),
              ],
            ),
            Text(
              '${movement.isDeposit ? 'قبض' : 'دفع'}: ${movement.amount}',
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: movement.isDeposit ? colors.success : colors.danger,
              ),
            ),
            Text(
              '${movement.place} — الرصيد بعدها: ${movement.balanceAfter}',
              style: TextStyle(color: colors.ink),
            ),
            if (movement.details.isNotEmpty)
              Text(movement.details, style: TextStyle(color: colors.ink)),
            Text(
              '${formatHebronDateTime(movement.createdAt)} — '
              '${movement.performedBy}',
              style: TextStyle(fontSize: 12, color: colors.muted),
            ),
            if (movement.voidReason != null)
              Text(
                'ملغى — ${movement.voidReason}',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  color: colors.warning,
                ),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, archive = _archive;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: colors.background,
        appBar: AppBar(
          title: const Text('أرشيف الحركات المالية'),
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
                'كل نقد دخل صناديق فرعك وخزنته أو خرج منها. النقل بين الخزنة '
                'وصندوق موظف يظهر مرتين: دفعاً من أحدهما وقبضاً في الآخر.',
                style: TextStyle(color: colors.muted),
              ),
              const SizedBox(height: 12),
              ..._filters(),
              const SizedBox(height: 12),
              if (archive != null && archive.count > 0) _totals(archive),
              for (final movement in _movements) _card(movement),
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
              ] else if (!_loading && archive != null)
                if (archive.count == 0)
                  Padding(
                    padding: const EdgeInsets.all(24),
                    child: Text(
                      'لا توجد حركات بهذه الشروط.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: colors.muted),
                    ),
                  )
                else if (_movements.length < archive.count)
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
