import 'dart:async';

import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'pending_transfers_card.dart';
import 'services/transfer_service.dart';
import 'transfer_details_screen.dart';

/// The newest transfers of the employee's branch, read from the backend.
class TransfersArchiveScreen extends StatefulWidget {
  const TransfersArchiveScreen({super.key, this.transferService});

  final TransferService? transferService;

  @override
  State<TransfersArchiveScreen> createState() => _TransfersArchiveScreenState();
}

class _TransfersArchiveScreenState extends State<TransfersArchiveScreen> {
  late final TransferService _service =
      widget.transferService ?? TransferService();
  final _search = TextEditingController();
  Timer? _debounce;
  int _request = 0;
  DateTime? _from, _to;
  List<TransferView> _transfers = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() {
      _loading = true;
      _error = null;
    });
    List<TransferView> transfers = [];
    String? failure;
    try {
      final to = _to;
      transfers = await _service.list(
        search: _search.text,
        from: _from,
        to: to == null ? null : DateTime(to.year, to.month, to.day + 1),
      );
    } on TransferException catch (error) {
      failure = error.message;
    }
    // A newer search may already be running.
    if (!mounted || request != _request) return;
    setState(() {
      _transfers = transfers;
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
    setState(() => start ? _from = date : _to = date);
    await _load();
  }

  Future<void> _open(Widget screen) async {
    await Navigator.push(
      context,
      MaterialPageRoute<void>(builder: (_) => screen),
    );
    if (mounted) await _load();
  }

  static String _date(DateTime value) =>
      '${value.year}-${value.month.toString().padLeft(2, '0')}-'
      '${value.day.toString().padLeft(2, '0')}';

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
      centerTitle: true,
      title: const Text('أرشيف الحوالات'),
    ),
    body: RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          PendingTransfersCard(
            service: _service,
            filter: (_) => true,
            onSettled: (outcome) => _open(
              TransferDetailsScreen.fromOutcome(outcome, service: _service),
            ),
          ),
          TextField(
            controller: _search,
            onChanged: (_) {
              _debounce?.cancel();
              _debounce = Timer(const Duration(milliseconds: 400), _load);
            },
            decoration: const InputDecoration(
              labelText: 'بحث برقم الحوالة أو اسم المرسل أو المستفيد',
              prefixIcon: Icon(Icons.search),
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 12),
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
          const SizedBox(height: 14),
          if (_loading) const LinearProgressIndicator(),
          if (_error != null)
            Text(
              _error!,
              textAlign: TextAlign.center,
              style: TextStyle(color: context.colors.danger),
            )
          else if (!_loading && _transfers.isEmpty)
            const Padding(
              padding: EdgeInsets.all(28),
              child: Text(
                'لا توجد حوالات مطابقة.',
                textAlign: TextAlign.center,
              ),
            ),
          if (_transfers.length == TransferService.listLimit)
            Text(
              'تظهر أحدث ${TransferService.listLimit} حوالة. '
              'استخدم البحث أو التاريخ لتضييق النتائج.',
              textAlign: TextAlign.right,
              style: TextStyle(fontSize: 12, color: context.colors.muted),
            ),
          for (final transfer in _transfers)
            Card(
              color: context.colors.surface,
              child: ListTile(
                title: Text(
                  '${transfer.amount} ${transfer.currencyCode} - '
                  '${transfer.statusLabel}',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
                subtitle: Text(
                  'من: ${transfer.senderName ?? '-'}  |  '
                  'إلى: ${transfer.beneficiaryName ?? '-'}\n'
                  '${_date(transfer.createdAt)}  •  ${transfer.reference}',
                  textDirection: TextDirection.rtl,
                ),
                isThreeLine: true,
                trailing: const Icon(Icons.chevron_right),
                onTap: () => _open(
                  TransferDetailsScreen(transfer: transfer, service: _service),
                ),
              ),
            ),
        ],
      ),
    ),
  );
}
