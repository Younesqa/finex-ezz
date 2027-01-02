import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'app_theme.dart';
import 'services/attendance_display.dart';
import 'services/attendance_service.dart'
    show AttendanceErrorKind, AttendanceException;

/// Shows the attendance code on a registered branch screen. It works with the
/// credential of this device and needs no signed-in user.
class AttendanceQrDisplayScreen extends StatefulWidget {
  const AttendanceQrDisplayScreen({
    super.key,
    this.store = const DisplayCredentialStore(),
    this.client,
  });

  final DisplayCredentialStore store;
  final AttendanceDisplayClient? client;

  @override
  State<AttendanceQrDisplayScreen> createState() =>
      _AttendanceQrDisplayScreenState();
}

class _AttendanceQrDisplayScreenState extends State<AttendanceQrDisplayScreen>
    with WidgetsBindingObserver {
  /// Android's MainActivity answers it; elsewhere the screen may go dark.
  static const _screen = OptionalMethodChannel('finex/screen');
  static const _retryAfterLostConnection = Duration(seconds: 5);
  static const _retryAfterRefusal = Duration(seconds: 30);

  /// How long a code stays while the next one is on its way. The server accepts
  /// it for 5 seconds after its end, so that a scan of it still arrives in time.
  static const _overlap = Duration(seconds: 2);

  late final AttendanceDisplayClient _client =
      widget.client ?? AttendanceDisplayClient();
  DisplayCredential? _credential;
  bool _credentialRead = false;
  String? _payload;
  int _secondsLeft = 0;
  String? _error;
  int _lastLoad = 0;
  Timer? _nextLoad;
  Timer? _expiry;
  Timer? _countdown;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_screen.invokeMethod<void>('keepOn', true));
    _start();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    unawaited(_screen.invokeMethod<void>('keepOn', false));
    _stopTimers();
    if (widget.client == null) _client.close();
    super.dispose();
  }

  /// Timers may stand still while the device sleeps, so a code from before is
  /// never shown again: it is dropped and a new one is requested.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _load();
    } else if (state == AppLifecycleState.paused) {
      _lastLoad++;
      _stopTimers();
      setState(() => _payload = null);
    }
  }

  void _stopTimers() {
    _nextLoad?.cancel();
    _expiry?.cancel();
    _countdown?.cancel();
  }

  Future<void> _start() async {
    final credential = await widget.store.read();
    if (!mounted) return;
    setState(() {
      _credential = credential;
      _credentialRead = true;
    });
    await _load();
  }

  Future<void> _load() async {
    final credential = _credential;
    if (credential == null) return;
    final load = ++_lastLoad;
    _nextLoad?.cancel();

    final request = Stopwatch()..start();
    AttendanceQrCode? code;
    AttendanceException? failure;
    try {
      code = await _client.currentCode(credential);
    } on AttendanceException catch (error) {
      failure = error;
    }
    if (!mounted || load != _lastLoad) return;

    if (code == null) {
      final lost = failure!.kind == AttendanceErrorKind.unconfirmed;
      setState(() {
        _error = failure!.message;
        // After a lost connection the code goes when its time is over.
        if (!lost) _payload = null;
      });
      _nextLoad = Timer(
        lost
            ? _retryAfterLostConnection
            : _retryAfterRefusal,
        _load,
      );
      return;
    }
    // The server read its clock at some moment of the request. The code is
    // hidden as if that was at the start, and replaced as if it was at the end:
    // a refused code is never shown and the next request never comes too early.
    _stopTimers();
    final usable = code.remaining - request.elapsed + _overlap;
    _nextLoad = Timer(code.remaining, _load);
    setState(() {
      _error = null;
      _payload = usable > Duration.zero ? code!.payload : null;
      _secondsLeft = code!.remaining.inSeconds;
    });
    if (_payload == null) return;
    _expiry = Timer(usable, () => setState(() => _payload = null));
    _countdown = Timer.periodic(const Duration(seconds: 1), (_) {
      if (_secondsLeft > 0) setState(() => _secondsLeft--);
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('رمز الحضور')),
    body: Directionality(
      textDirection: TextDirection.rtl,
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: _credentialRead && _credential == null
              ? const Text(
                  'هذا الجهاز غير مسجل كشاشة عرض. يسجّله مدير الفرع من شاشة '
                  '«أجهزة عرض رمز الحضور».',
                  textAlign: TextAlign.center,
                )
              : _codePanel(context),
        ),
      ),
    ),
  );

  Widget _codePanel(BuildContext context) {
    final payload = _payload;
    final error = _error;
    return Column(
      children: [
        Text(
          _credential?.deviceName ?? '',
          style: Theme.of(context).textTheme.headlineSmall,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 16),
        SizedBox.square(
          dimension: 280,
          child: payload != null
              ? QrImageView(
                  data: payload,
                  version: QrVersions.auto,
                  size: 280,
                  backgroundColor: Colors.white,
                )
              : Center(
                  child: error == null
                      ? const CircularProgressIndicator()
                      : Icon(
                          Icons.cloud_off,
                          size: 96,
                          color: context.colors.muted,
                        ),
                ),
        ),
        const SizedBox(height: 16),
        if (payload != null)
          Text('يتجدد الرمز خلال $_secondsLeft ث')
        else if (error != null) ...[
          Text(
            error,
            style: TextStyle(color: context.colors.danger),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 8),
          const Text('تُعاد المحاولة تلقائياً.'),
          TextButton.icon(
            onPressed: () {
              setState(() => _error = null);
              _load();
            },
            icon: const Icon(Icons.refresh),
            label: const Text('إعادة المحاولة الآن'),
          ),
        ],
        const SizedBox(height: 12),
        const Text(
          'امسح الرمز من تطبيقك لتسجيل الدخول أو الانصراف.',
          textAlign: TextAlign.center,
        ),
      ],
    );
  }
}
