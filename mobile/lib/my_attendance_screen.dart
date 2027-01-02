import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'attendance_qr_scanner_screen.dart';
import 'hebron_time.dart';
import 'services/attendance_service.dart';
import 'session_context.dart';

class MyAttendanceScreen extends StatefulWidget {
  const MyAttendanceScreen({super.key, this.attendanceService});

  final AttendanceService? attendanceService;

  @override
  State<MyAttendanceScreen> createState() => _MyAttendanceScreenState();
}

class _MyAttendanceScreenState extends State<MyAttendanceScreen> {
  late final AttendanceService _service =
      widget.attendanceService ?? AttendanceService();
  final List<AttendanceRecord> _records = [];
  AttendanceStatus? _status;
  bool _loading = true;
  int _lastLoad = 0;
  String? _error;
  String _range = 'month';
  DateTime? _from;
  DateTime? _to;

  @override
  void initState() {
    super.initState();
    if (!FinExSession.isManager) _load();
  }

  DateTime get _periodStart {
    final today = hebronToday();
    if (_range == 'today') return today;
    if (_range == 'custom' && _from != null) return _from!;
    return DateTime(today.year, today.month);
  }

  DateTime get _periodEnd =>
      _range == 'custom' && _to != null ? _to! : hebronToday();

  Future<void> _load() async {
    final load = ++_lastLoad;
    setState(() {
      _loading = true;
      _error = null;
    });
    AttendanceStatus? status;
    var records = <AttendanceRecord>[];
    String? failure;
    try {
      status = await _service.getStatus();
      records = await _service.getMyAttendance(
        from: _periodStart,
        to: _periodEnd,
      );
    } on AttendanceException catch (error) {
      failure = error.message;
    }
    // Only the last request counts, e.g. after choosing two periods quickly.
    if (!mounted || load != _lastLoad) return;
    setState(() {
      _loading = false;
      _error = failure;
      _status = status;
      _records
        ..clear()
        ..addAll(records);
    });
  }

  Future<void> _scan() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => AttendanceQrScannerScreen(attendanceService: _service),
      ),
    );
    // Whatever the scanner showed, the server knows the current state.
    if (mounted) await _load();
  }

  Future<void> _pickDates() async {
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2020),
      lastDate: hebronToday(),
      initialDateRange: _from != null && _to != null
          ? DateTimeRange(start: _from!, end: _to!)
          : null,
    );
    if (picked != null && mounted) {
      setState(() {
        _range = 'custom';
        _from = picked.start;
        _to = picked.end;
      });
      await _load();
    }
  }

  String _statusText() {
    final status = _status;
    if (status == null) {
      return _loading ? 'جارٍ تحميل حالتك…' : 'تعذر معرفة حالتك الحالية.';
    }
    final open = status.openSession;
    return open == null
        ? 'لا يوجد دوام مفتوح حالياً. المسح التالي يسجّل الدخول.'
        : 'بدأ دوامك في ${formatHebronDateTime(open.checkedInAt)} '
              'في الفرع ${open.branchId}. المسح التالي يسجّل الانصراف.'
              '${status.endsAt == null ? '' : ' ويتوقف احتساب الساعات تلقائياً '
                        'عند ساعة الإغلاق ${formatHebronTime(status.endsAt!)}.'}';
  }

  Widget _recordCard(AttendanceRecord record) {
    final (label, color) = switch (record.status) {
      AttendanceSessionStatus.open => ('مفتوح', context.colors.success),
      AttendanceSessionStatus.closed => ('مغلق', context.colors.neutral),
      AttendanceSessionStatus.needsReview => ('يحتاج مراجعة', context.colors.warning),
    };
    final checkedOutAt = record.checkedOutAt;
    return Card(
      child: ListTile(
        title: Text(formatHebronDateTime(record.checkedInAt)),
        subtitle: Text(
          [
            'الفرع: ${record.branchId}',
            if (checkedOutAt != null) 'الانصراف: ${formatHebronDateTime(checkedOutAt)}',
            if (record.status == AttendanceSessionStatus.needsReview)
              'لم يُسجَّل الانصراف. يحدد المدير وقته.',
            if (record.status == AttendanceSessionStatus.closed) ...[
              if (record.isApproved)
                'الساعات: ${record.approvedHours} (معتمدة)'
              else
                'الساعات: ${record.actualHours ?? '—'} (بانتظار الاعتماد)',
              if (record.payableIls != null)
                'المستحق: ${record.payableIls} ILS'
              else if (record.isApproved)
                'المستحق: غير محدد',
            ],
          ].join('\n'),
        ),
        trailing: Chip(
          label: Text(label),
          side: BorderSide(color: color),
        ),
      ),
    );
  }

  Widget _tile(String title, String value, IconData icon) => Card(
    child: ListTile(
      leading: Icon(icon, color: context.colors.ink),
      title: Text(title),
      subtitle: Text(value),
    ),
  );

  @override
  Widget build(BuildContext context) {
    if (FinExSession.isManager) {
      return const Scaffold(
        body: Center(child: Text('هذا القسم للموظفين فقط.')),
      );
    }
    final approved = _records.where((record) => record.isApproved);
    final earnings = approved.isEmpty
        ? 'لا يوجد دوام معتمد في هذه الفترة'
        : approved.any((record) => record.payableIls == null)
        ? 'غير محدد: يوجد دوام معتمد بلا أجر ساعة'
        : '${approved.fold<double>(0, (sum, record) => sum + (double.tryParse(record.payableIls!) ?? 0)).toStringAsFixed(2)} ILS';
    return Scaffold(
      appBar: AppBar(
        title: const Text('دوامي'),
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            onPressed: _loading ? null : _load,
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
            Card(
              color: context.colors.infoSurface,
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Text(_statusText()),
              ),
            ),
            if (_status?.hasSessionUnderReview ?? false)
              Card(
                color: context.colors.notice,
                child: ListTile(
                  leading: Icon(
                    Icons.warning_amber_rounded,
                    color: context.colors.warning,
                  ),
                  title: Text('لديك دوام يحتاج مراجعة'),
                  subtitle: Text(
                    'مرّت أكثر من 16 ساعة دون تسجيل الانصراف. راجع مدير فرعك '
                    'لتحديد وقت الانصراف؛ لا تُحتسب ساعاته قبل ذلك.',
                  ),
                ),
              ),
            const SizedBox(height: 10),
            FilledButton.icon(
              onPressed: _scan,
              icon: const Icon(Icons.qr_code_scanner),
              label: const Text('مسح رمز الحضور'),
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.gold,
                foregroundColor: AppColors.onGold,
                padding: const EdgeInsets.symmetric(vertical: 16),
              ),
            ),
            const SizedBox(height: 18),
            const Text(
              'أرشيف دوامي ومستحقاتي',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
            ),
            Wrap(
              spacing: 8,
              children: [
                ChoiceChip(
                  label: const Text('اليوم'),
                  selected: _range == 'today',
                  onSelected: (_) {
                    setState(() => _range = 'today');
                    _load();
                  },
                ),
                ChoiceChip(
                  label: const Text('هذا الشهر'),
                  selected: _range == 'month',
                  onSelected: (_) {
                    setState(() => _range = 'month');
                    _load();
                  },
                ),
                ChoiceChip(
                  label: const Text('فترة مخصصة'),
                  selected: _range == 'custom',
                  onSelected: (_) => _pickDates(),
                ),
              ],
            ),
            if (_range == 'custom' && _from != null && _to != null)
              Text('من ${formatDate(_from!)} إلى ${formatDate(_to!)}'),
            if (_loading) const LinearProgressIndicator(),
            if (_error != null)
              Card(
                child: ListTile(
                  title: Text(_error!),
                  trailing: IconButton(
                    onPressed: _load,
                    icon: const Icon(Icons.refresh),
                  ),
                ),
              ),
            _tile(
              'إجمالي الساعات المعتمدة',
              '${_records.fold<double>(0, (sum, record) => sum + (double.tryParse(record.approvedHours ?? '') ?? 0)).toStringAsFixed(2)} ساعة',
              Icons.schedule,
            ),
            _tile(
              'المستحق المعتمد',
              earnings,
              Icons.account_balance_wallet_outlined,
            ),
            if (!_loading && _error == null && _records.isEmpty)
              const Padding(
                padding: EdgeInsets.all(20),
                child: Text('لا توجد سجلات دوام للفترة المختارة.'),
              ),
            for (final record in _records) _recordCard(record),
          ],
        ),
      ),
    );
  }
}
