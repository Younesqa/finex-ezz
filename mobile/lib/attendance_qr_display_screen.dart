import 'dart:async';

import 'package:flutter/material.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'services/attendance_service.dart';
import 'session_context.dart';

class AttendanceQrDisplayScreen extends StatefulWidget {
  const AttendanceQrDisplayScreen({
    super.key,
    required this.branchId,
    required this.branchName,
    this.attendanceService,
  });

  final int branchId;
  final String branchName;
  final AttendanceService? attendanceService;

  @override
  State<AttendanceQrDisplayScreen> createState() =>
      _AttendanceQrDisplayScreenState();
}

class _AttendanceQrDisplayScreenState extends State<AttendanceQrDisplayScreen> {
  late final AttendanceService _service =
      widget.attendanceService ?? AttendanceService();
  AttendanceQrCode? _qrCode;
  String? _error;
  bool _loading = true;
  bool _requestInProgress = false;
  Timer? _refreshTimer;
  Timer? _clockTimer;

  @override
  void initState() {
    super.initState();
    _loadCode();
    _refreshTimer = Timer.periodic(
      const Duration(seconds: 30),
      (_) => _loadCode(),
    );
    _clockTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _clockTimer?.cancel();
    super.dispose();
  }

  Future<void> _loadCode() async {
    if (_requestInProgress) return;
    _requestInProgress = true;
    if (mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final code = await _service.createQrCode(widget.branchId);
      if (mounted) {
        setState(() {
          _qrCode = code;
          _loading = false;
        });
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = error.toString().replaceFirst('Exception: ', '').trim();
        });
      }
    } finally {
      _requestInProgress = false;
    }
  }

  String _remainingTime() {
    final remaining = _qrCode?.expiresAt.difference(DateTime.now());
    if (remaining == null || remaining.isNegative) return 'انتهت صلاحية الرمز';
    return 'يتجدد الرمز خلال ${remaining.inSeconds} ثانية';
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return const Scaffold(body: Center(child: Text('هذا القسم للمدير فقط')));
    }
    final qrCode = _qrCode;
    final codeExpired =
        qrCode == null || !qrCode.expiresAt.isAfter(DateTime.now());
    return Scaffold(
      appBar: AppBar(
        title: Text('رمز حضور ${widget.branchName}'),
        actions: [
          IconButton(
            onPressed: _loading ? null : _loadCode,
            icon: const Icon(Icons.refresh),
            tooltip: 'تجديد الرمز',
          ),
        ],
      ),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(
                widget.branchName,
                style: Theme.of(context).textTheme.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 16),
              if (!codeExpired)
                QrImageView(
                  data: qrCode.payload,
                  version: QrVersions.auto,
                  size: 280,
                  backgroundColor: Colors.white,
                )
              else if (_loading)
                const SizedBox(
                  height: 280,
                  child: Center(child: CircularProgressIndicator()),
                )
              else
                const SizedBox(
                  height: 280,
                  child: Center(child: Text('سيظهر رمز جديد بعد الاتصال')),
                ),
              const SizedBox(height: 16),
              Text(
                codeExpired ? 'الرمز غير متاح حالياً' : _remainingTime(),
                textAlign: TextAlign.center,
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
                Text(
                  _error!,
                  style: const TextStyle(color: Colors.red),
                  textAlign: TextAlign.center,
                ),
              ],
              const SizedBox(height: 12),
              const Text(
                'رمز مؤقت يتجدد تلقائياً؛ يجب مسحه من داخل الفرع.',
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
