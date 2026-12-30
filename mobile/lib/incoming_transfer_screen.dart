import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'pending_transfers_card.dart';
import 'services/transfer_service.dart';
import 'transfer_details_screen.dart';
import 'transfer_qr_scanner_screen.dart';

/// Finds a transfer by its number or QR code. The backend verifies both.
class IncomingTransferScreen extends StatefulWidget {
  const IncomingTransferScreen({super.key, this.transferService});

  final TransferService? transferService;

  @override
  State<IncomingTransferScreen> createState() => _IncomingTransferScreenState();
}

class _IncomingTransferScreenState extends State<IncomingTransferScreen> {
  late final TransferService _service =
      widget.transferService ?? TransferService();
  final _number = TextEditingController();
  bool _searching = false;
  String? _error;

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  Future<void> _find(Future<TransferView> Function() lookup) async {
    if (_searching) return;
    setState(() {
      _searching = true;
      _error = null;
    });
    try {
      final transfer = await lookup();
      if (mounted) {
        _open(TransferDetailsScreen(transfer: transfer, service: _service));
      }
    } on TransferException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } finally {
      if (mounted) setState(() => _searching = false);
    }
  }

  void _open(Widget screen) =>
      Navigator.push(context, MaterialPageRoute<void>(builder: (_) => screen));

  void _search() {
    if (_number.text.trim().isEmpty) {
      setState(() => _error = 'أدخل رقم الحوالة أولاً');
      return;
    }
    _find(() => _service.findByReference(_number.text));
  }

  Future<void> _scan() async {
    final token = await Navigator.push<String>(
      context,
      MaterialPageRoute(builder: (_) => const TransferQrScannerScreen()),
    );
    if (token != null && mounted) await _find(() => _service.findByQr(token));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text(
          'استلام حوالة',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          PendingTransfersCard(
            service: _service,
            filter: (operation) =>
                operation.type == TransferOperationType.payout,
            onSettled: (outcome) => _open(
              TransferDetailsScreen.fromOutcome(outcome, service: _service),
            ),
          ),
          Text(
            'البحث عن الحوالة',
            textAlign: TextAlign.right,
            style: TextStyle(
              fontSize: 20,
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const SizedBox(height: 8),
          const Text(
            'أدخل رقم الحوالة أو امسح رمز QR. يمكنك أيضاً اختيارها من '
            'أرشيف الحوالات.',
            textAlign: TextAlign.right,
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _number,
            textDirection: TextDirection.ltr,
            onSubmitted: (_) => _search(),
            decoration: InputDecoration(
              labelText: 'رقم الحوالة',
              prefixIcon: const Icon(Icons.confirmation_number_outlined),
              filled: true,
              fillColor: context.colors.field,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12),
              ),
            ),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _searching ? null : _scan,
            icon: const Icon(Icons.qr_code_scanner),
            label: const Text('مسح QR Code'),
            style: OutlinedButton.styleFrom(
              foregroundColor: context.colors.ink,
              padding: const EdgeInsets.symmetric(vertical: 14),
            ),
          ),
          const SizedBox(height: 12),
          SizedBox(
            height: 52,
            child: ElevatedButton.icon(
              onPressed: _searching ? null : _search,
              icon: _searching
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.search),
              label: const Text(
                'بحث وتحقق',
                style: TextStyle(fontWeight: FontWeight.bold),
              ),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.gold,
                foregroundColor: AppColors.onGold,
              ),
            ),
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 14),
              child: Text(
                _error!,
                textAlign: TextAlign.center,
                style: TextStyle(color: context.colors.danger),
              ),
            ),
        ],
      ),
    );
  }
}
