import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

/// Scans one QR code and returns its raw text. The backend verifies it.
class TransferQrScannerScreen extends StatefulWidget {
  const TransferQrScannerScreen({super.key});

  @override
  State<TransferQrScannerScreen> createState() =>
      _TransferQrScannerScreenState();
}

class _TransferQrScannerScreenState extends State<TransferQrScannerScreen> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.noDuplicates,
  );
  bool _done = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _onDetect(BarcodeCapture capture) {
    if (_done) return;
    for (final barcode in capture.barcodes) {
      final value = barcode.rawValue;
      if (value != null && value.isNotEmpty) {
        _done = true;
        Navigator.pop(context, value);
        return;
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('مسح رمز الحوالة')),
    body: MobileScanner(
      controller: _controller,
      onDetect: _onDetect,
      errorBuilder: (context, error) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(
            'تعذر تشغيل الكاميرا: ${error.errorCode.name}',
            textAlign: TextAlign.center,
          ),
        ),
      ),
    ),
  );
}
