import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/cashbox_service.dart';
import 'services/vault_service.dart';

/// Movements of one employee's cashbox, or of the [vault], with separate totals for each currency.
class CashboxStatementScreen extends StatefulWidget {
  const CashboxStatementScreen({
    super.key,
    this.service,
    this.userId,
    this.employeeName,
    this.vault,
  });

  final CashboxService? service;

  /// Null for the signed-in employee.
  final int? userId;
  final String? employeeName;

  /// Shows the vault of the branch instead of a cashbox.
  final VaultService? vault;

  @override
  State<CashboxStatementScreen> createState() => _CashboxStatementScreenState();
}

class _CashboxStatementScreenState extends State<CashboxStatementScreen> {
  late final CashboxService _service = widget.service ?? CashboxService();
  String? _currency;
  DateTime? _from, _to;
  CashboxStatement? _statement;
  List<CashboxMovement> _movements = [];
  bool _loading = true;
  String? _error;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool more = false}) async {
    final request = ++_request;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _statement = null;
        _movements = [];
      }
    });
    CashboxStatement? statement;
    String? failure;
    try {
      final to = _to;
      final end = to == null ? null : DateTime(to.year, to.month, to.day + 1);
      statement = await switch (widget.vault) {
        final vault? => vault.statement(
          currencyCode: _currency,
          from: _from,
          to: end,
          skip: _movements.length,
        ),
        null => _service.getStatement(
          userId: widget.userId,
          currencyCode: _currency,
          from: _from,
          to: end,
          skip: _movements.length,
        ),
      };
    } on CashboxException catch (error) {
      failure = error.message;
    } on TransferException catch (error) {
      failure = error.message;
    }
    // The filter may have changed meanwhile.
    if (!mounted || request != _request) return;
    setState(() {
      _loading = false;
      _error = failure;
      if (statement != null) {
        _statement = statement;
        // A movement recorded between two pages shifts them: skip repeated rows.
        final known = {for (final movement in _movements) movement.id};
        _movements = [
          ..._movements,
          ...statement.movements.where((m) => !known.contains(m.id)),
        ];
      }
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

  static String _two(int value) => value.toString().padLeft(2, '0');
  static String _date(DateTime value) =>
      '${value.year}-${_two(value.month)}-${_two(value.day)}';

  @override
  Widget build(BuildContext context) {
    final statement = _statement;
    final name = widget.employeeName;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: Text(
          widget.vault != null
              ? 'كشف حساب الخزنة'
              : name == null
              ? 'كشف حركة صندوقي'
              : 'كشف صندوق $name',
        ),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Wrap(
                spacing: 8,
                children: [
                  for (final code in [
                    null,
                    ...cashboxCurrencies.map((currency) => currency.$1),
                  ])
                    ChoiceChip(
                      label: Text(code ?? 'كل العملات'),
                      selected: _currency == code,
                      onSelected: (_) {
                        _currency = code;
                        _load();
                      },
                    ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _chooseDate(true),
                      child: Text(_from == null ? 'من تاريخ' : _date(_from!)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _chooseDate(false),
                      child: Text(_to == null ? 'إلى تاريخ' : _date(_to!)),
                    ),
                  ),
                  IconButton(
                    tooltip: 'مسح التواريخ',
                    onPressed: () {
                      _from = _to = null;
                      _load();
                    },
                    icon: const Icon(Icons.clear),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              if (statement != null) ...[
                for (final total in statement.currencies) _totals(total),
                const SizedBox(height: 8),
                Text(
                  'الحركات (${statement.movementCount})',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
                if (statement.movementCount == 0)
                  const Padding(
                    padding: EdgeInsets.all(24),
                    child: Text(
                      'لا توجد حركات في هذه الفترة.',
                      textAlign: TextAlign.center,
                    ),
                  ),
                for (final movement in _movements) _movement(movement),
              ],
              if (_loading) const LinearProgressIndicator(),
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
                TextButton.icon(
                  onPressed: () => _load(more: _movements.isNotEmpty),
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ] else if (!_loading &&
                  statement != null &&
                  _movements.length < statement.movementCount)
                TextButton(
                  onPressed: () => _load(more: true),
                  child: const Text('عرض المزيد'),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _totals(CurrencyStatement total) => Card(
    key: ValueKey('totals-${total.currencyCode}'),
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        children: [
          Text(
            total.currencyCode,
            style: TextStyle(fontWeight: FontWeight.bold, color: context.colors.ink),
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              for (final (label, value) in [
                ('أول المدة', total.opening),
                ('وارد', total.totalIn),
                ('صادر', total.totalOut),
                ('آخر المدة', total.closing),
              ])
                Expanded(
                  child: Column(
                    children: [
                      Text(
                        label,
                        style: TextStyle(
                          fontSize: 11,
                          color: context.colors.muted,
                        ),
                      ),
                      FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          value,
                          style: const TextStyle(fontWeight: FontWeight.bold),
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ],
      ),
    ),
  );

  Widget _movement(CashboxMovement movement) {
    final time = movement.createdAt;
    return Card(
      color: context.colors.surface,
      child: ListTile(
        leading: Icon(
          movement.isDeposit ? Icons.south_west : Icons.north_east,
          color: movement.isDeposit ? context.colors.success : context.colors.danger,
        ),
        title: Text(
          '${movement.isDeposit ? 'قبض' : 'صرف'} '
          '${movement.amount} ${movement.currencyCode}',
        ),
        subtitle: Text(
          [
            '${_date(time)} ${_two(time.hour)}:${_two(time.minute)}',
            'الرصيد بعدها: ${movement.balanceAfter} ${movement.currencyCode}',
            'المنفذ: ${movement.performedBy}',
            if (widget.vault != null && movement.notes != null)
              'البيان: ${movement.notes}',
            if (movement.transferReference != null)
              'الحوالة: ${movement.transferReference}',
            if (movement.journalEntryNumber != null)
              'القيد: ${movement.journalEntryNumber}',
          ].join('\n'),
        ),
      ),
    );
  }
}
