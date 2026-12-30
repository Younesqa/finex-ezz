import 'package:flutter/material.dart';
import 'app_theme.dart';
import 'session_context.dart';

/// Read-only AI alerts. Backend must enforce branch and cashbox scope and permissions.
class AiAnomaly {
  final String id;
  final String title;
  final String description;
  final String branchId;
  final String branchName;
  final String? cashboxId;
  final String? cashboxName;
  final String severity; // low, medium, high
  final String status; // new, reviewing, resolved
  final DateTime detectedAt;
  final String? transactionReference;
  const AiAnomaly({
    required this.id, required this.title, required this.description,
    required this.branchId, required this.branchName,
    required this.severity, required this.status, required this.detectedAt,
    this.transactionReference, this.cashboxId, this.cashboxName,
  });
}

/// Temporary UI adapter. Populate ONLY with verified backend responses.
class AiAnomaliesStore {
  static final ValueNotifier<List<AiAnomaly>> alerts = ValueNotifier([]);
  static void updateFromBackend(Iterable<AiAnomaly> values) {
    alerts.value = List.unmodifiable(values);
  }
}

class AiAnomaliesScreen extends StatefulWidget {
  const AiAnomaliesScreen({super.key});
  @override
  State<AiAnomaliesScreen> createState() => _AiAnomaliesScreenState();
}

class _AiAnomaliesScreenState extends State<AiAnomaliesScreen> {
  String severity = 'all';
  String status = 'all';
  String branch = 'all';
  DateTimeRange? period;

  String _severityLabel(String value) => switch (value) {
    'high' => 'مرتفعة', 'medium' => 'متوسطة', _ => 'منخفضة'
  };
  String _statusLabel(String value) => switch (value) {
    'new' => 'جديد', 'reviewing' => 'قيد المراجعة',
    'resolved' => 'تمت المراجعة', _ => value
  };

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(
      title: const Text('تنبيهات الذكاء الاصطناعي'), centerTitle: true,
      backgroundColor: context.colors.bar, foregroundColor: Colors.white,
    ),
    body: ValueListenableBuilder<List<AiAnomaly>>(
      valueListenable: AiAnomaliesStore.alerts,
      builder: (context, alerts, _) {
        // Defense in depth for display only. The backend must independently
        // enforce employee cashbox access on every request.
        final scoped = alerts.where((a) => FinExSession.isManager ||
          (FinExSession.hasActiveCashbox && a.branchId == FinExSession.branchId &&
            a.cashboxId == FinExSession.cashboxId)).toList();
        final branches = <String, String>{for (final a in scoped) a.branchId: a.branchName};
        final selectedBranch = branches.containsKey(branch) ? branch : 'all';
        final filtered = scoped.where((a) {
          if (selectedBranch != 'all' && a.branchId != selectedBranch) return false;
          if (severity != 'all' && a.severity != severity) return false;
          if (status != 'all' && a.status != status) return false;
          if (period != null) {
            final day = DateUtils.dateOnly(a.detectedAt);
            if (day.isBefore(period!.start) || day.isAfter(period!.end)) return false;
          }
          return true;
        }).toList()..sort((a, b) => b.detectedAt.compareTo(a.detectedAt));
        return ListView(padding: const EdgeInsets.all(16), children: [
          Card(color: context.colors.notice, child: Padding(
            padding: EdgeInsets.all(14),
            child: Text('تنبيهات للمراجعة فقط، ولا تثبت وقوع مخالفة. منع العمليات المكررة والتحقق من الصلاحيات والرصيد مسؤولية Backend.', textAlign: TextAlign.right),
          )),
          const SizedBox(height: 12),
          if (FinExSession.isManager) ...[
            DropdownButtonFormField<String>(
              key: ValueKey('branch-$selectedBranch'), initialValue: selectedBranch,
              decoration: const InputDecoration(labelText: 'الفرع', border: OutlineInputBorder()),
              items: [const DropdownMenuItem(value: 'all', child: Text('جميع الفروع')),
                for (final e in branches.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
              onChanged: (v) => setState(() => branch = v ?? 'all'),
            ),
            const SizedBox(height: 12),
          ],
          DropdownButtonFormField<String>(
            initialValue: severity,
            decoration: const InputDecoration(labelText: 'درجة التنبيه', border: OutlineInputBorder()),
            items: const [
              DropdownMenuItem(value: 'all', child: Text('جميع الدرجات')),
              DropdownMenuItem(value: 'high', child: Text('مرتفعة')),
              DropdownMenuItem(value: 'medium', child: Text('متوسطة')),
              DropdownMenuItem(value: 'low', child: Text('منخفضة')),
            ],
            onChanged: (v) => setState(() => severity = v ?? 'all'),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: status,
            decoration: const InputDecoration(labelText: 'الحالة', border: OutlineInputBorder()),
            items: const [
              DropdownMenuItem(value: 'all', child: Text('جميع الحالات')),
              DropdownMenuItem(value: 'new', child: Text('جديد')),
              DropdownMenuItem(value: 'reviewing', child: Text('قيد المراجعة')),
              DropdownMenuItem(value: 'resolved', child: Text('تمت المراجعة')),
            ],
            onChanged: (v) => setState(() => status = v ?? 'all'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            icon: const Icon(Icons.date_range),
            label: Text(period == null ? 'كل التواريخ — اختر فترة' :
              '${period!.start.day}/${period!.start.month}/${period!.start.year} - ${period!.end.day}/${period!.end.month}/${period!.end.year}'),
            onPressed: () async {
              final result = await showDateRangePicker(
                context: context,
                firstDate: DateTime(2020), lastDate: DateTime(2100),
                initialDateRange: period,
              );
              if (result != null && mounted) setState(() => period = result);
            },
          ),
          if (period != null) TextButton(
            onPressed: () => setState(() => period = null),
            child: const Text('مسح الفترة الزمنية'),
          ),
          const SizedBox(height: 14),
          Text('التنبيهات (${filtered.length})',
            textAlign: TextAlign.right,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          if (filtered.isEmpty) Card(child: Padding(
            padding: EdgeInsets.all(28),
            child: Column(children: [
              Icon(Icons.shield_outlined, size: 42, color: context.colors.muted),
              SizedBox(height: 12),
              Text('لا توجد تنبيهات متاحة حالياً', textAlign: TextAlign.center),
              SizedBox(height: 8),
              Text('ستظهر التنبيهات هنا عند ربط Backend بنظام اكتشاف العمليات غير المعتادة.',
                textAlign: TextAlign.center),
            ]),
          )),
          for (final a in filtered) Card(child: ExpansionTile(
            leading: Icon(Icons.warning_amber_rounded,
              color: a.severity == 'high' ? context.colors.danger : context.colors.warning),
            title: Text(a.title, textAlign: TextAlign.right),
            subtitle: Text('${a.branchName} • ${_severityLabel(a.severity)} • ${_statusLabel(a.status)}',
              textAlign: TextAlign.right),
            children: [Padding(padding: const EdgeInsets.all(16), child: Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(a.description, textAlign: TextAlign.right),
                const SizedBox(height: 8),
                Text('تاريخ الاكتشاف: ${a.detectedAt.day}/${a.detectedAt.month}/${a.detectedAt.year} ${a.detectedAt.hour.toString().padLeft(2, '0')}:${a.detectedAt.minute.toString().padLeft(2, '0')}'),
                if (a.transactionReference != null) Text('مرجع العملية: ${a.transactionReference}'),
                if (a.cashboxName != null || a.cashboxId != null) Text('الصندوق: ${a.cashboxName ?? a.cashboxId}'),
                Text('رقم التنبيه: ${a.id}'),
              ],
            ))],
          )),
        ]);
      },
    ),
  );
}
