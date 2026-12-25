import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'services/attendance_service.dart';
import 'session_context.dart';

/// Scans the branch code and shows what the server recorded. It never guesses:
/// without an answer the employee can only send the same scan again.
class AttendanceQrScannerScreen extends StatefulWidget {
  const AttendanceQrScannerScreen({
    super.key,
    required this.attendanceService,
    this.cameraBuilder,
  });

  final AttendanceService attendanceService;

  /// Replaces the camera in tests.
  @visibleForTesting
  final Widget Function(ValueChanged<String> onCode)? cameraBuilder;

  @override
  State<AttendanceQrScannerScreen> createState() =>
      _AttendanceQrScannerScreenState();
}

class _AttendanceQrScannerScreenState extends State<AttendanceQrScannerScreen> {
  /// The scan being sent, or sent without a confirmed result.
  AttendanceScanRequest? _scan;
  bool _sending = false;
  String? _error;
  AttendanceScanResult? _result;

  void _onCode(String value) {
    if (_scan != null || _error != null || _result != null) return;
    if (!value.startsWith('finex-attendance:')) {
      setState(() => _error = 'هذا الرمز ليس رمز حضور صالحاً.');
      return;
    }
    _scan = AttendanceScanRequest(value);
    _send();
  }

  Future<void> _send() async {
    final scan = _scan;
    if (scan == null || _sending) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    AttendanceScanResult? result;
    AttendanceException? failure;
    try {
      result = await widget.attendanceService.scan(scan);
    } on AttendanceException catch (error) {
      failure = error;
    }
    if (!mounted) return;
    setState(() {
      _sending = false;
      _result = result;
      _error = failure?.message;
      // Kept only while its result is unknown, to be sent again unchanged.
      if (failure?.kind != AttendanceErrorKind.unconfirmed) _scan = null;
    });
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_sending,
    child: Scaffold(
      appBar: AppBar(title: const Text('مسح رمز الحضور')),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: FinExSession.isManager
            ? const Center(child: Text('تسجيل الحضور متاح للموظفين فقط.'))
            : _body(),
      ),
    ),
  );

  Widget _body() {
    final result = _result;
    if (result != null) return _resultPanel(result);
    if (_sending) {
      return const _Panel(
        leading: CircularProgressIndicator(),
        title: 'جارٍ تأكيد المسح من الخادم…',
        details: 'لا تغلق هذه الشاشة.',
      );
    }
    final error = _error;
    if (error == null) {
      return widget.cameraBuilder?.call(_onCode) ?? _Camera(onCode: _onCode);
    }
    if (_scan != null) {
      return _Panel(
        leading: Icon(Icons.help_outline, size: 64, color: context.colors.warning),
        title: 'لم تتأكد نتيجة المسح',
        details:
            '$error\nأعد الإرسال لمعرفة النتيجة. لن يُسجَّل المسح مرتين.',
        action: FilledButton.icon(
          onPressed: _send,
          icon: const Icon(Icons.refresh),
          label: const Text('إعادة الإرسال'),
        ),
      );
    }
    return _Panel(
      leading: Icon(Icons.error_outline, size: 64, color: context.colors.danger),
      title: 'لم يُسجَّل المسح',
      details: error,
      action: FilledButton.icon(
        onPressed: () => setState(() => _error = null),
        icon: const Icon(Icons.qr_code_scanner),
        label: const Text('مسح جديد'),
      ),
    );
  }

  Widget _resultPanel(AttendanceScanResult result) {
    final checkedIn = result.eventType == AttendanceEventType.checkIn;
    return _Panel(
      leading: Icon(
        checkedIn ? Icons.login : Icons.logout,
        size: 64,
        color: context.colors.success,
      ),
      title: checkedIn ? 'تم تسجيل الدخول' : 'تم تسجيل الانصراف',
      details: [
        'الوقت: ${formatHebronTime(result.occurredAt)}',
        if (!checkedIn && result.attendance.actualHours != null)
          'ساعات العمل: ${result.attendance.actualHours}',
        if (result.hasSessionUnderReview)
          'لديك دوام سابق بلا انصراف بانتظار مراجعة المدير.',
      ].join('\n'),
      action: FilledButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('تم'),
      ),
    );
  }
}

class _Panel extends StatelessWidget {
  const _Panel({
    required this.leading,
    required this.title,
    required this.details,
    this.action,
  });

  final Widget leading;
  final String title;
  final String details;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Center(
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        children: [
          leading,
          const SizedBox(height: 16),
          Text(
            title,
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          Text(details, textAlign: TextAlign.center),
          const SizedBox(height: 20),
          ?action,
        ],
      ),
    ),
  );
}

/// The camera runs only while this widget is shown.
class _Camera extends StatefulWidget {
  const _Camera({required this.onCode});

  final ValueChanged<String> onCode;

  @override
  State<_Camera> createState() => _CameraState();
}

class _CameraState extends State<_Camera> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.noDuplicates,
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _onDetect(BarcodeCapture capture) {
    for (final barcode in capture.barcodes) {
      final value = barcode.rawValue;
      if (value != null && value.isNotEmpty) {
        widget.onCode(value);
        return;
      }
    }
  }

  @override
  Widget build(BuildContext context) => Stack(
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
      Center(
        child: Container(
          width: 260,
          height: 260,
          decoration: BoxDecoration(
            border: Border.all(color: Colors.white, width: 3),
            borderRadius: BorderRadius.circular(20),
          ),
        ),
      ),
      const Positioned(
        left: 20,
        right: 20,
        bottom: 32,
        child: Text(
          'وجّه الكاميرا إلى رمز QR المعروض في فرعك.',
          textAlign: TextAlign.center,
          style: TextStyle(
            color: Colors.white,
            fontWeight: FontWeight.bold,
            shadows: [Shadow(blurRadius: 4, color: Colors.black)],
          ),
        ),
      ),
    ],
  );
}
