import 'package:flutter/material.dart';

import 'session_context.dart';
import 'services/branch_service.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class _Approval {
  final int id;
  final String branch, employee, type, details;
  final DateTime requestedAt;
  String status;
  String? reviewedBy, notes;
  DateTime? reviewedAt;
  _Approval(
    this.id,
    this.branch,
    this.employee,
    this.type,
    this.details,
    this.requestedAt,
    this.status,
  );
}

class ApprovalsScreen extends StatefulWidget {
  const ApprovalsScreen({super.key});
  @override
  State<ApprovalsScreen> createState() => _ApprovalsScreenState();
}

class _ApprovalsScreenState extends State<ApprovalsScreen> {
  String? _branch, _employee;
  String _status = 'all', _period = 'all';
  DateTimeRange? _range;
  String? _branchLoadError;
  final List<_Approval> _demo = [
    _Approval(
      1001,
      'شارع العدل',
      'عز',
      'طلب سند صرف',
      'طلب صرف 5,000 ILS للزبون أحمد محمود',
      DateTime(2026, 12, 14, 9, 20),
      'pending',
    ),
    _Approval(
      1002,
      'رام الله',
      'محيي',
      'إعادة تعيين كلمة المرور',
      'طلب إعادة تعيين بيانات الدخول (لا تُعرض كلمات المرور)',
      DateTime(2026, 12, 13, 11, 5),
      'approved',
    ),
    _Approval(
      1003,
      'شارع العدل',
      'فادي',
      'طلب سند صرف',
      'طلب صرف 5,000 USD',
      DateTime(2026, 12, 12, 13, 40),
      'rejected',
    ),
  ];

  @override
  void initState() {
    super.initState();
    _loadBranches();
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(force: true);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = error.toString());
    }
  }

  String _date(DateTime d) =>
      '${d.day.toString().padLeft(2, '0')}/${d.month.toString().padLeft(2, '0')}/${d.year}';
  String _dateTime(DateTime d) =>
      '${_date(d)} ${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
  String _statusLabel(String s) => s == 'pending'
      ? 'قيد الانتظار'
      : s == 'approved'
      ? 'مقبول'
      : 'مرفوض';
  Color _statusColor(String s) => s == 'pending'
      ? Colors.orange.shade800
      : s == 'approved'
      ? Colors.green.shade700
      : Colors.red.shade700;

  Future<void> _review(_Approval a) async {
    final note = TextEditingController();
    final decision = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('مراجعة الطلب #${a.id}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(a.details, textAlign: TextAlign.right),
            const SizedBox(height: 12),
            TextField(
              controller: note,
              maxLines: 2,
              textAlign: TextAlign.right,
              decoration: const InputDecoration(
                labelText: 'ملاحظة القرار (إلزامية للرفض)',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('إلغاء'),
          ),
          TextButton(
            onPressed: () {
              if (note.text.trim().isEmpty) {
                ScaffoldMessenger.of(
                  ctx,
                ).showSnackBar(const SnackBar(content: Text('أدخل سبب الرفض')));
                return;
              }
              Navigator.pop(ctx, 'rejected');
            },
            child: const Text('رفض'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, 'approved'),
            child: const Text('موافقة تجريبية'),
          ),
        ],
      ),
    );
    if (!mounted) {
      note.dispose();
      return;
    }
    if (decision != null && a.status == 'pending') {
      setState(() {
        a.status = decision;
        a.reviewedBy = FinExSession.username ?? 'مدير تجريبي';
        a.reviewedAt = DateTime.now();
        a.notes = note.text.trim();
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'تم تحديث حالة الطلب في الشاشة التجريبية فقط؛ لم تُنفذ أي عملية مالية.',
          ),
        ),
      );
    }
    // Do not dispose immediately: dialog exit animation can still reference its controller.
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return Scaffold(
        appBar: AppBar(title: const Text('غير مصرح')),
        body: const Center(child: Text('الموافقات مخصصة للمدير فقط')),
      );
    }
    final branches =
        BranchDirectory.records.value
            .where((branch) => branch.active)
            .map((branch) => branch.name)
            .toList()
          ..sort();
    final employees =
        _demo
            .where((a) => _branch == null || a.branch == _branch)
            .map((a) => a.employee)
            .toSet()
            .toList()
          ..sort();
    final now = DateTime.now();
    final startOfMonth = DateTime(now.year, now.month, 1);
    final filtered = _demo.where((a) {
      if (_branch != null && a.branch != _branch) return false;
      if (_employee != null && a.employee != _employee) return false;
      if (_status != 'all' && a.status != _status) return false;
      final d = DateUtils.dateOnly(a.requestedAt);
      if (_period == 'today' && d != DateUtils.dateOnly(now)) return false;
      if (_period == 'month' && (d.isBefore(startOfMonth) || d.isAfter(now)))
        return false;
      if (_period == 'custom') {
        if (_range == null) return false;
        if (d.isBefore(_range!.start) || d.isAfter(_range!.end)) return false;
      }
      return true;
    }).toList()..sort((a, b) => b.requestedAt.compareTo(a.requestedAt));
    final pending = filtered.where((a) => a.status == 'pending').length;
    final approved = filtered.where((a) => a.status == 'approved').length;
    final rejected = filtered.where((a) => a.status == 'rejected').length;

    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('مركز الموافقات'),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          const Card(
            color: Color(0xFFFFF5D7),
            child: Padding(
              padding: EdgeInsets.all(12),
              child: Text(
                'عرض تجريبي فقط: الطلبات والأسماء والأرقام أمثلة، ولا توجد موافقات فعلية أو إشعارات أو صرف أموال قبل ربط Backend.',
                textAlign: TextAlign.right,
              ),
            ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              _count('قيد الانتظار', pending, Colors.orange.shade800),
              _count('مقبول', approved, Colors.green.shade700),
              _count('مرفوض', rejected, Colors.red.shade700),
            ],
          ),
          const SizedBox(height: 16),
          if (_branchLoadError != null)
            ListTile(
              title: Text(_branchLoadError!, textDirection: TextDirection.rtl),
              trailing: IconButton(
                onPressed: _loadBranches,
                icon: const Icon(Icons.refresh),
              ),
            ),
          DropdownButtonFormField<String>(
            value: _branch,
            decoration: const InputDecoration(
              labelText: 'الفرع (اختياري)',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<String>(
                value: null,
                child: Text('جميع الفروع'),
              ),
              ...branches.map(
                (b) => DropdownMenuItem(value: b, child: Text(b)),
              ),
            ],
            onChanged: (v) => setState(() {
              _branch = v;
              _employee = null;
            }),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            key: ValueKey(_branch),
            value: _employee,
            decoration: const InputDecoration(
              labelText: 'الموظف (اختياري)',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<String>(
                value: null,
                child: Text('جميع الموظفين'),
              ),
              ...employees.map(
                (e) => DropdownMenuItem(value: e, child: Text(e)),
              ),
            ],
            onChanged: (v) => setState(() => _employee = v),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: _period,
            decoration: const InputDecoration(
              labelText: 'الفترة',
              border: OutlineInputBorder(),
            ),
            items: const [
              DropdownMenuItem(value: 'all', child: Text('كل الفترات')),
              DropdownMenuItem(value: 'today', child: Text('اليوم')),
              DropdownMenuItem(
                value: 'month',
                child: Text('من أول الشهر إلى اليوم'),
              ),
              DropdownMenuItem(value: 'custom', child: Text('فترة مخصصة')),
            ],
            onChanged: (v) => setState(() => _period = v ?? 'all'),
          ),
          if (_period == 'custom')
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: OutlinedButton.icon(
                icon: const Icon(Icons.date_range),
                label: Text(
                  _range == null
                      ? 'اختر تاريخ البداية والنهاية'
                      : '${_date(_range!.start)} — ${_date(_range!.end)}',
                ),
                onPressed: () async {
                  final result = await showDateRangePicker(
                    context: context,
                    firstDate: DateTime(2020),
                    lastDate: DateTime(2100),
                    initialDateRange: _range,
                  );
                  if (result != null && mounted)
                    setState(() => _range = result);
                },
              ),
            ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: _status,
            decoration: const InputDecoration(
              labelText: 'حالة الموافقة',
              border: OutlineInputBorder(),
            ),
            items: const [
              DropdownMenuItem(value: 'all', child: Text('جميع الحالات')),
              DropdownMenuItem(value: 'pending', child: Text('قيد الانتظار')),
              DropdownMenuItem(value: 'approved', child: Text('مقبول')),
              DropdownMenuItem(value: 'rejected', child: Text('مرفوض')),
            ],
            onChanged: (v) => setState(() => _status = v ?? 'all'),
          ),
          const SizedBox(height: 18),
          Text(
            'سجل الموافقات (${filtered.length})',
            textAlign: TextAlign.right,
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
          ),
          const SizedBox(height: 8),
          if (filtered.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(20),
                child: Text(
                  'لا توجد طلبات تطابق خيارات البحث',
                  textAlign: TextAlign.center,
                ),
              ),
            ),
          for (final a in filtered)
            Card(
              margin: const EdgeInsets.only(bottom: 10),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Text(
                          '#${a.id}',
                          style: const TextStyle(color: Colors.black54),
                        ),
                        const Spacer(),
                        Text(
                          a.type,
                          style: const TextStyle(fontWeight: FontWeight.bold),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(a.details, textAlign: TextAlign.right),
                    const SizedBox(height: 6),
                    Text(
                      'الفرع: ${a.branch}  |  الموظف: ${a.employee}',
                      textAlign: TextAlign.right,
                    ),
                    Text(
                      'تاريخ الطلب: ${_dateTime(a.requestedAt)}',
                      textAlign: TextAlign.right,
                    ),
                    Align(
                      alignment: Alignment.centerRight,
                      child: Chip(
                        label: Text(_statusLabel(a.status)),
                        labelStyle: TextStyle(color: _statusColor(a.status)),
                      ),
                    ),
                    if (a.reviewedBy != null)
                      Text(
                        'قرار: ${a.reviewedBy} — ${_dateTime(a.reviewedAt!)}\n${a.notes ?? ''}',
                        textAlign: TextAlign.right,
                      ),
                    if (a.status == 'pending')
                      ElevatedButton(
                        onPressed: () => _review(a),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: _gold,
                          foregroundColor: _navy,
                        ),
                        child: const Text('مراجعة الطلب — تجربة'),
                      ),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _count(String label, int count, Color color) => Expanded(
    child: Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 4),
        child: Column(
          children: [
            Text(
              '$count',
              style: TextStyle(
                fontSize: 23,
                fontWeight: FontWeight.bold,
                color: color,
              ),
            ),
            Text(
              label,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 11),
            ),
          ],
        ),
      ),
    ),
  );
}
