import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'attendance_qr_display_screen.dart';
import 'login.dart';
import 'hebron_time.dart';
import 'services/attendance_display.dart';
import 'services/attendance_service.dart';
import 'services/auth_service.dart';
import 'session_context.dart';

/// The branch screens of the signed-in manager. A manager registers the device
/// in hand, so the credential goes from the server to this device's secure
/// storage and is never shown or copied.
class AttendanceDisplayDevicesScreen extends StatefulWidget {
  const AttendanceDisplayDevicesScreen({
    super.key,
    this.attendanceService,
    this.store = const DisplayCredentialStore(),
    this.authService,
  });

  final AttendanceService? attendanceService;
  final DisplayCredentialStore store;
  final AuthService? authService;

  @override
  State<AttendanceDisplayDevicesScreen> createState() =>
      _AttendanceDisplayDevicesScreenState();
}

class _AttendanceDisplayDevicesScreenState
    extends State<AttendanceDisplayDevicesScreen> {
  late final AttendanceService _service =
      widget.attendanceService ?? AttendanceService();
  final _name = TextEditingController();
  List<AttendanceDisplayDevice>? _devices;
  int? _thisDeviceId;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (FinExSession.isManager) _run(() async {});
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  bool get _thisDeviceActive =>
      _devices?.any((d) => d.id == _thisDeviceId && d.isActive) ?? false;

  /// Runs [action], then shows its error, if any, and the devices as they are.
  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    String? error;
    List<AttendanceDisplayDevice>? devices;
    try {
      await action();
    } on AttendanceException catch (failure) {
      error = failure.message;
    }
    try {
      devices = await _service.getDisplays();
    } on AttendanceException catch (failure) {
      error ??= failure.message;
    }
    final credential = await widget.store.read();
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = error;
      _devices = devices;
      _thisDeviceId = credential?.deviceId;
    });
  }

  Future<void> _register() async {
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = 'أدخل اسماً لشاشة العرض.');
      return;
    }
    await _run(() async {
      final ({AttendanceDisplayDevice device, String token}) registered;
      try {
        registered = await _service.registerDisplay(name);
      } on AttendanceException catch (error) {
        if (error.kind != AttendanceErrorKind.unconfirmed) rethrow;
        throw AttendanceException(
          error.kind,
          '${error.message}\nلم يكتمل التسجيل. إن ظهر «$name» في القائمة '
          'فألغه ثم سجّل الجهاز من جديد.',
        );
      }
      try {
        await widget.store.save(
          DisplayCredential(
            deviceId: registered.device.id,
            deviceName: registered.device.name,
            token: registered.token,
          ),
        );
      } catch (_) {
        // Nobody holds the credential now, so the registration is withdrawn.
        try {
          await _service.revokeDisplay(registered.device.id);
        } on AttendanceException catch (error) {
          throw AttendanceException(
            error.kind,
            'تعذر حفظ بيانات الجهاز بأمان. ألغِ «$name» من القائمة ثم سجّله '
            'من جديد.',
          );
        }
        throw const AttendanceException(
          AttendanceErrorKind.invalid,
          'تعذر حفظ بيانات الجهاز بأمان، فأُلغي تسجيله. حاول مجدداً.',
        );
      }
      _name.clear();
    });
  }

  Future<void> _revoke(AttendanceDisplayDevice device) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('إلغاء جهاز العرض'),
        content: Text(
          'سيتوقف «${device.name}» عن عرض رمز الحضور. لا يمكن التراجع، '
          'ويلزم تسجيل الجهاز من جديد لاستخدامه.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('تراجع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('إلغاء الجهاز'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await _run(() async {
      await _service.revokeDisplay(device.id);
      if (device.id != _thisDeviceId) return;
      try {
        await widget.store.clear();
      } catch (_) {
        // The server refuses this credential from now on.
      }
    });
  }

  /// The branch screen is left unattended, so no manager stays signed in on it.
  Future<void> _startDisplay() async {
    if (_busy) return;
    setState(() => _busy = true);
    final navigator = Navigator.of(context);
    final messenger = ScaffoldMessenger.of(context);
    final result = await (widget.authService ?? AuthService()).logout();
    FinExSession.clear();
    // Even if this screen was left meanwhile: the session is over.
    if (!navigator.mounted) return;
    navigator.pushAndRemoveUntil<void>(
      MaterialPageRoute<void>(
        settings: const RouteSettings(name: LoginScreen.routeName),
        builder: (_) => const LoginScreen(),
      ),
      (_) => false,
    );
    if (!result.localCredentialsCleared) {
      messenger.showSnackBar(
        const SnackBar(
          content: Text(
            'تعذر مسح بيانات دخول المدير من هذا الجهاز، فلم يبدأ العرض.',
          ),
        ),
      );
      return;
    }
    navigator.push<void>(
      MaterialPageRoute(
        builder: (_) => AttendanceQrDisplayScreen(store: widget.store),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return const Scaffold(body: Center(child: Text('هذا القسم للمدير فقط')));
    }
    final devices = _devices;
    final error = _error;
    return Scaffold(
      appBar: AppBar(
        title: const Text('أجهزة عرض رمز الحضور'),
        actions: [
          IconButton(
            onPressed: _busy ? null : () => _run(() async {}),
            icon: const Icon(Icons.refresh),
            tooltip: 'تحديث',
          ),
        ],
      ),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (_busy) const LinearProgressIndicator(),
            if (error != null)
              Card(
                color: context.colors.dangerSurface,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Text(error),
                ),
              ),
            if (devices != null) ...[
              _thisDeviceActive ? _startCard() : _registerCard(),
              const SizedBox(height: 16),
              const Text(
                'أجهزة فرعك',
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
              ),
              if (devices.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(16),
                  child: Text('لا توجد أجهزة مسجلة.'),
                ),
              for (final device in devices) _deviceCard(device),
            ],
          ],
        ),
      ),
    );
  }

  Widget _startCard() => Card(
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        children: [
          const Text(
            'هذا الجهاز مسجل كشاشة عرض. يبدأ العرض بعد تسجيل خروجك، '
            'حتى لا يبقى حسابك مفتوحاً على شاشة الفرع.',
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: _busy ? null : _startDisplay,
            icon: const Icon(Icons.qr_code_2),
            label: const Text('تسجيل الخروج وبدء العرض'),
          ),
        ],
      ),
    ),
  );

  Widget _registerCard() => Card(
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        children: [
          const Text(
            'سجّل الجهاز الذي بين يديك ليعرض رمز الحضور في فرعك. '
            'نفّذ ذلك من جهاز شاشة الفرع نفسه.',
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _name,
            maxLength: 100,
            decoration: const InputDecoration(
              labelText: 'اسم الجهاز، مثل: شاشة المدخل',
              border: OutlineInputBorder(),
            ),
          ),
          FilledButton.icon(
            onPressed: _busy ? null : _register,
            icon: const Icon(Icons.add_to_queue),
            label: const Text('تسجيل هذا الجهاز'),
          ),
        ],
      ),
    ),
  );

  Widget _deviceCard(AttendanceDisplayDevice device) {
    return Card(
      child: ListTile(
        leading: Icon(
          Icons.tv,
          color: device.isActive ? context.colors.success : context.colors.muted,
        ),
        title: Text(device.name),
        subtitle: Text(
          [
            device.isActive ? 'نشط' : 'ملغى',
            if (device.id == _thisDeviceId) 'هذا الجهاز',
            'سُجّل في ${formatHebronDate(device.createdAt)}',
          ].join(' • '),
        ),
        trailing: device.isActive
            ? TextButton(
                onPressed: _busy ? null : () => _revoke(device),
                child: const Text('إلغاء'),
              )
            : null,
      ),
    );
  }
}
