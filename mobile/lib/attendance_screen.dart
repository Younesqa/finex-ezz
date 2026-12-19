import 'dart:async';

import 'package:flutter/material.dart';

import 'attendance_qr_display_screen.dart';
import 'services/attendance_service.dart';
import 'services/branch_service.dart';
import 'services/user_service.dart';
import 'session_context.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class AttendanceScreen extends StatefulWidget {
  const AttendanceScreen({super.key, this.attendanceService});

  final AttendanceService? attendanceService;

  @override
  State<AttendanceScreen> createState() => _AttendanceScreenState();
}

class _AttendanceScreenState extends State<AttendanceScreen> {
  late final AttendanceService _service =
      widget.attendanceService ?? AttendanceService();
  int? _branchId;
  int? _employeeId;
  late DateTime _from;
  late DateTime _to;
  List<AttendanceRecord> _records = [];
  bool _loading = true;
  final Set<int> _approving = {};
  String? _error;
  Timer? _presenceRefreshTimer;
  bool _refreshingPresence = false;

  @override
  void initState() {
    super.initState();
    final now = DateTime.now();
    _from = DateTime(now.year, now.month, 1);
    _to = DateTime(now.year, now.month, now.day);
    _load();
    _presenceRefreshTimer = Timer.periodic(
      const Duration(seconds: 15),
      (_) => _refreshPresence(),
    );
  }

  @override
  void dispose() {
    _presenceRefreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      await Future.wait([
        BranchDirectory.refresh(force: true),
        UserDirectory.refresh(),
      ]);
      final records = await _service.getAttendance(
        branchId: _branchId,
        employeeId: _employeeId,
        from: _from,
        to: _to,
      );
      if (mounted) setState(() => _records = records);
    } catch (error) {
      if (mounted) setState(() => _error = _errorMessage(error));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _refreshPresence() async {
    if (_refreshingPresence || _loading) return;
    _refreshingPresence = true;
    try {
      final records = await _service.getAttendance(
        branchId: _branchId,
        employeeId: _employeeId,
        from: _from,
        to: _to,
      );
      if (mounted) {
        setState(() {
          _records = records;
          _error = null;
        });
      }
    } catch (error) {
      if (mounted) setState(() => _error = _errorMessage(error));
    } finally {
      _refreshingPresence = false;
    }
  }

  Future<void> _pickDate({required bool start}) async {
    final picked = await showDatePicker(
      context: context,
      initialDate: start ? _from : _to,
      firstDate: DateTime(2020),
      lastDate: DateTime.now(),
    );
    if (picked == null || !mounted) return;
    setState(() {
      if (start) {
        _from = picked;
      } else {
        _to = picked;
      }
    });
    await _load();
  }

  Future<void> _approve(AttendanceRecord record) async {
    final controller = TextEditingController(
      text: record.approvedHours ?? record.actualHours ?? '',
    );
    final hours = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('اعتماد ساعات الدوام'),
        content: TextField(
          controller: controller,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: const InputDecoration(
            labelText: 'الساعات المعتمدة',
            suffixText: 'ساعة',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('إلغاء'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, controller.text.trim()),
            child: const Text('اعتماد'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (hours == null) return;
    if (!RegExp(r'^\d{1,6}(\.\d{1,2})?$').hasMatch(hours)) {
      _showError('أدخل عدداً صحيحاً من الساعات حتى منزلتين عشريتين.');
      return;
    }
    setState(() => _approving.add(record.id));
    try {
      await _service.approve(record.id, hours);
      await _load();
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    } finally {
      if (mounted) setState(() => _approving.remove(record.id));
    }
  }

  Future<void> _showAttendanceQr() async {
    if (_branchId == null) {
      _showError('اختر الفرع لعرض رمز الحضور.');
      return;
    }
    final selected = BranchDirectory.records.value
        .where((branch) => branch.id == _branchId)
        .firstOrNull;
    if (selected == null || !selected.active) {
      _showError('الفرع المحدد غير متاح.');
      return;
    }
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => AttendanceQrDisplayScreen(
          branchId: selected.id,
          branchName: selected.name,
        ),
      ),
    );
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

  Widget _attendanceCard(AttendanceRecord record) {
    final approving = _approving.contains(record.id);
    return Card(
      child: ListTile(
        title: Text(
          '${record.employeeNumber} — ${record.employeeName}',
          textAlign: TextAlign.right,
        ),
        subtitle: Text(
          'الفرع وقت الدوام: ${record.branchId}\n'
          'الدخول: ${_dateTime(record.checkedInAt)}\n'
          'الخروج: ${record.checkedOutAt == null ? 'مفتوح' : _dateTime(record.checkedOutAt!)}\n'
          'الساعات الفعلية: ${record.actualHours ?? '—'}\n'
          'الساعات المعتمدة: ${record.approvedHours ?? 'بانتظار الاعتماد'}\n'
          'الأجر المعتمد: ${record.hourlyWageIls ?? '—'} ILS/ساعة\n'
          'المستحق: ${record.earnedIls ?? 'بانتظار الاعتماد'} ILS',
          textAlign: TextAlign.right,
        ),
        trailing: record.checkedOutAt == null
            ? const Chip(
                avatar: Icon(Icons.location_on, color: Colors.green, size: 18),
                label: Text('حاضر في المقر'),
              )
            : approving
            ? const SizedBox(
                width: 22,
                height: 22,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : IconButton(
                tooltip: record.isApproved
                    ? 'تعديل الاعتماد'
                    : 'اعتماد الساعات',
                onPressed: () => _approve(record),
                icon: Icon(
                  record.isApproved ? Icons.edit_outlined : Icons.check_circle,
                  color: record.isApproved ? _navy : Colors.green,
                ),
              ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return const Scaffold(body: Center(child: Text('هذا القسم للمدير فقط')));
    }
    final branches = BranchDirectory.records.value
        .where((branch) => branch.active)
        .toList();
    final employees = UserDirectory.records.value
        .where(
          (employee) => _branchId == null || employee.branchId == _branchId,
        )
        .toList();
    final presentCount = _records
        .where((record) => record.checkedOutAt == null)
        .length;
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('الحضور والدوام'),
        centerTitle: true,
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
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Card(
            color: Color(0xFFEAF2FF),
            child: Padding(
              padding: EdgeInsets.all(12),
              child: Text(
                'يسجل الموظف أوقات الدخول والانصراف من حسابه. '
                'يعتمد المدير الساعات قبل احتساب المستحقات، ويظل فرع الدوام محفوظاً كما كان عند تسجيل الدخول.',
                textAlign: TextAlign.right,
              ),
            ),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<int?>(
            initialValue: _branchId,
            decoration: const InputDecoration(
              labelText: 'الفرع',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<int?>(
                value: null,
                child: Text('كل الفروع'),
              ),
              ...branches.map(
                (branch) => DropdownMenuItem<int?>(
                  value: branch.id,
                  child: Text('${branch.id} — ${branch.name}'),
                ),
              ),
            ],
            onChanged: (value) {
              setState(() {
                _branchId = value;
                _employeeId = null;
              });
              _load();
            },
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            onPressed: _branchId == null ? null : _showAttendanceQr,
            icon: const Icon(Icons.qr_code_2),
            label: const Text('عرض QR الحضور على شاشة الفرع'),
          ),
          const SizedBox(height: 10),
          DropdownButtonFormField<int?>(
            initialValue: _employeeId,
            decoration: const InputDecoration(
              labelText: 'الموظف',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<int?>(
                value: null,
                child: Text('كل الموظفين'),
              ),
              ...employees.map(
                (employee) => DropdownMenuItem<int?>(
                  value: employee.id,
                  child: Text(
                    '${employee.employeeNumber} — ${employee.fullNameArabic}',
                  ),
                ),
              ),
            ],
            onChanged: (value) {
              setState(() => _employeeId = value);
              _load();
            },
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _pickDate(start: true),
                  child: Text('من: ${_date(_from)}'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _pickDate(start: false),
                  child: Text('إلى: ${_date(_to)}'),
                ),
              ),
            ],
          ),
          if (_from.isAfter(_to))
            const Text(
              'تاريخ البداية يجب أن يسبق النهاية.',
              style: TextStyle(color: Colors.red),
            ),
          if (_loading) const LinearProgressIndicator(),
          if (_error != null)
            Card(
              child: ListTile(
                title: Text(_error!, textDirection: TextDirection.rtl),
                trailing: IconButton(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            ),
          Card(
            color: const Color(0xFFE9F7EF),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                'الموظفون المسجلون حضورهم حالياً: $presentCount',
                textAlign: TextAlign.right,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
            ),
          ),
          if (!_loading && _records.isEmpty)
            const Padding(
              padding: EdgeInsets.all(20),
              child: Text(
                'لا توجد سجلات دوام للفترة المختارة.',
                textAlign: TextAlign.center,
              ),
            ),
          ..._records.map(_attendanceCard),
          const SizedBox(height: 12),
          ElevatedButton.icon(
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
            label: const Text('تحديث سجلات الدوام'),
            style: ElevatedButton.styleFrom(
              backgroundColor: _gold,
              foregroundColor: _navy,
            ),
          ),
        ],
      ),
    );
  }
}
