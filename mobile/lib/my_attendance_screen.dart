import 'package:flutter/material.dart';

import 'attendance_qr_scanner_screen.dart';
import 'services/attendance_service.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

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
  bool _loading = true;
  bool _saving = false;
  String? _error;
  String _range = 'month';
  DateTime? _from;
  DateTime? _to;

  AttendanceRecord? get _openRecord {
    for (final record in _records) {
      if (record.isOpen) return record;
    }
    return null;
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  DateTime get _periodStart {
    if (_range == 'today') {
      final now = DateTime.now();
      return DateTime(now.year, now.month, now.day);
    }
    if (_range == 'custom' && _from != null) return _from!;
    final now = DateTime.now();
    return DateTime(now.year, now.month, 1);
  }

  DateTime get _periodEnd {
    if (_range == 'custom' && _to != null) return _to!;
    final now = DateTime.now();
    return DateTime(now.year, now.month, now.day);
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final records = await _service.getMyAttendance(
        from: _periodStart,
        to: _periodEnd,
      );
      if (!mounted) return;
      setState(() {
        _records
          ..clear()
          ..addAll(records);
      });
    } catch (error) {
      if (mounted) setState(() => _error = _errorMessage(error));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _toggleAttendance() async {
    if (_saving) return;
    final openRecord = _openRecord;
    setState(() => _saving = true);
    try {
      if (openRecord == null) {
        final checkedIn = await Navigator.of(context).push<bool>(
          MaterialPageRoute(
            builder: (_) =>
                AttendanceQrScannerScreen(attendanceService: _service),
          ),
        );
        if (checkedIn == true) await _load();
      } else {
        await _service.checkOut();
        await _load();
      }
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _pickDates() async {
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2020),
      lastDate: DateTime.now(),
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

  String _date(DateTime value) =>
      '${value.day.toString().padLeft(2, '0')}/'
      '${value.month.toString().padLeft(2, '0')}/${value.year}';

  String _dateTime(DateTime value) {
    final local = value.toLocal();
    return '${_date(local)} '
        '${local.hour.toString().padLeft(2, '0')}:'
        '${local.minute.toString().padLeft(2, '0')}';
  }

  String _errorMessage(Object error) =>
      error.toString().replaceFirst('Exception: ', '').trim();

  void _showError(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Widget _tile(String title, String value, IconData icon) => Card(
    child: ListTile(
      leading: Icon(icon, color: _navy),
      title: Text(title),
      subtitle: Text(value),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final openRecord = _openRecord;
    final approvedEarnings = _records
        .where((record) => record.earnedIls != null)
        .fold<double>(
          0,
          (sum, record) => sum + (double.tryParse(record.earnedIls!) ?? 0),
        );
    return Scaffold(
      appBar: AppBar(
        title: const Text('دوامي'),
        backgroundColor: _navy,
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
              color: const Color(0xFFEAF2FF),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Text(
                  openRecord == null
                      ? 'لا يوجد دوام مفتوح حالياً.'
                      : 'بدأ دوامك في ${_dateTime(openRecord.checkedInAt)} '
                            'في الفرع ${openRecord.branchId}.',
                ),
              ),
            ),
            const SizedBox(height: 10),
            FilledButton.icon(
              onPressed: _saving ? null : _toggleAttendance,
              icon: _saving
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Icon(
                      openRecord == null ? Icons.qr_code_scanner : Icons.logout,
                    ),
              label: Text(
                openRecord == null ? 'مسح QR لتسجيل الحضور' : 'تسجيل الانصراف',
              ),
              style: FilledButton.styleFrom(
                backgroundColor: _gold,
                foregroundColor: _navy,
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
              Text('من ${_date(_from!)} إلى ${_date(_to!)}'),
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
              '${approvedEarnings.toStringAsFixed(2)} ILS',
              Icons.account_balance_wallet_outlined,
            ),
            if (!_loading && _records.isEmpty)
              const Padding(
                padding: EdgeInsets.all(20),
                child: Text('لا توجد سجلات دوام للفترة المختارة.'),
              ),
            for (final record in _records)
              Card(
                child: ListTile(
                  title: Text(_dateTime(record.checkedInAt)),
                  subtitle: Text(
                    'الفرع: ${record.branchId}\n'
                    'الانصراف: ${record.checkedOutAt == null ? 'ما زال الدوام مفتوحاً' : _dateTime(record.checkedOutAt!)}\n'
                    'الساعات: ${record.approvedHours ?? record.actualHours ?? 'بانتظار الاعتماد'}'
                    '${record.approvedHours == null ? ' (غير معتمدة)' : ' (معتمدة)'}\n'
                    'الأجر المحسوب: ${record.earnedIls ?? 'بانتظار الاعتماد'} ILS',
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
