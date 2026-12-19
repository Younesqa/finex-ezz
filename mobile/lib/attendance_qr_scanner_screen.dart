import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'services/attendance_service.dart';

class AttendanceQrScannerScreen extends StatefulWidget {
  const AttendanceQrScannerScreen({super.key, required this.attendanceService});

  final AttendanceService attendanceService;

  @override
  State<AttendanceQrScannerScreen> createState() =>
      _AttendanceQrScannerScreenState();
}

class _AttendanceQrScannerScreenState extends State<AttendanceQrScannerScreen> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.noDuplicates,
  );
  bool _submitting = false;
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _pauseWithError(String message) async {
    await _controller.stop();
    if (mounted) setState(() => _error = message);
  }

  Future<void> _onDetect(BarcodeCapture capture) async {
    if (_submitting) return;
    String? value;
    for (final barcode in capture.barcodes) {
      if (barcode.rawValue != null) {
        value = barcode.rawValue;
        break;
      }
    }
    if (value == null) return;
    if (!value.startsWith('finex-attendance:')) {
      await _pauseWithError('هذا الرمز ليس رمز حضور صالحاً.');
      return;
    }

    setState(() {
      _submitting = true;
      _error = null;
    });
    await _controller.stop();
    try {
      await widget.attendanceService.checkIn(value);
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _submitting = false;
        _error = error.toString().replaceFirst('Exception: ', '').trim();
      });
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('مسح رمز حضور الفرع')),
    body: Stack(
      fit: StackFit.expand,
      children: [
        MobileScanner(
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
        Align(
          alignment: Alignment.center,
          child: Container(
            width: 260,
            height: 260,
            decoration: BoxDecoration(
              border: Border.all(color: Colors.white, width: 3),
              borderRadius: BorderRadius.circular(20),
            ),
          ),
        ),
        Positioned(
          left: 20,
          right: 20,
          bottom: 32,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (_submitting) const CircularProgressIndicator(),
              if (_error != null)
                Column(
                  children: [
                    Card(
                      color: Colors.red.shade50,
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Text(_error!, textAlign: TextAlign.center),
                      ),
                    ),
                    TextButton.icon(
                      onPressed: () async {
                        setState(() => _error = null);
                        await _controller.start();
                      },
                      icon: const Icon(Icons.refresh),
                      label: const Text('إعادة المسح'),
                    ),
                  ],
                ),
              const Text(
                'وجّه الكاميرا إلى رمز QR المعروض في فرعك.',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: Colors.white,
                  fontWeight: FontWeight.bold,
                  shadows: [Shadow(blurRadius: 4, color: Colors.black)],
                ),
              ),
            ],
          ),
        ),
      ],
    ),
  );
}
