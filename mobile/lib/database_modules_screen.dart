import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'app_theme.dart';
import 'session_context.dart';
import 'users_screen.dart';
import 'branches_screen.dart';
import 'attendance_screen.dart';
import 'system_settings_screen.dart';
import 'cashboxes_screen.dart';
import 'approvals_screen.dart';
import 'audit_logs_screen.dart';

/// ERD module navigator. No database operations occur in this screen.
class DatabaseModulesScreen extends StatelessWidget {
  const DatabaseModulesScreen({super.key});

  static const modules = <_Module>[
    _Module('الفروع', 'branches', 'الإدارة', ['branch_name','location','phone'], 'إدارة الفروع للمدير'),
    _Module('المستخدمون والموظفون', 'users', 'الإدارة', ['full_name','username','branch_id','phone','role','is_active','can_manage_exchange_rates'], 'يوجد نموذج موظفين'),
    _Module('إدارة الصناديق', 'cashboxes', 'العملات والصناديق', [], 'إنشاء الصناديق وربطها بالفروع والعملات'),
    _Module('الموافقات', 'approvals', 'الرقابة والأمان', ['transaction_id','requested_by','reviewed_by','approval_status','request_reason','review_notes'], 'موافقات المدير'),
    _Module('سجل التدقيق', 'audit_logs', 'الرقابة والأمان', ['user_id','transaction_id','action','entity_type','entity_id','old_values','new_values','details'], 'للعرض المصرح فقط', true),
    _Module('الحضور والدوام', 'attendance', 'الإدارة', ['user_id','branch_id','check_in','check_out','attendance_status','check_in_latitude','check_in_longitude','notes'], 'دوام الموظفين'),
    _Module('إعدادات النظام', 'system_settings', 'الإدارة', [], 'معلومات الشركة والسندات والطباعة وحدود الحوالات والصرافة'),
  ];

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.hasPermission('manage_users')) {
      return Scaffold(
        appBar: AppBar(title: const Text('غير مصرح'), backgroundColor: context.colors.bar, foregroundColor: Colors.white),
        body: const Center(child: Text('هذا القسم مخصص للمدير فقط.')),
      );
    }
    return Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(title: const Text('وحدات قاعدة بيانات FinEx'), centerTitle: true, backgroundColor: context.colors.bar, foregroundColor: Colors.white),
    body: ListView(padding: const EdgeInsets.all(14), children: [
      for (final group in modules.map((m) => m.group).toSet()) ...[
        Padding(padding: const EdgeInsets.fromLTRB(8, 18, 8, 8), child: Text(group, textAlign: TextAlign.right, style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: context.colors.ink))),
        for (final m in modules.where((m) => m.group == group)) Card(child: ListTile(
          leading: Icon(m.internal ? Icons.shield_outlined : Icons.table_chart_outlined, color: context.colors.ink),
          title: Text(m.title, textAlign: TextAlign.right),
          subtitle: Text('${m.table}  •  ${m.note}', textAlign: TextAlign.right),
          trailing: const Icon(Icons.chevron_right),
          onTap: () {
            Widget page;
            if (m.table == 'approvals') { page = const ApprovalsScreen(); }
            else if (m.table == 'audit_logs') { page = const AuditLogsScreen(); }
            else if (m.table == 'system_settings') { page = const SystemSettingsScreen(); }
            else if (m.table == 'branches') { page = const BranchesScreen(); }
            else if (m.table == 'users') { page = const UsersScreen(); }
            else if (m.table == 'attendance') { page = const AttendanceScreen(); }
            else if (m.table == 'cashboxes') { page = const CashboxesScreen(); }
            else { page = _ModuleScreen(module: m); }
            Navigator.push(context, MaterialPageRoute(builder: (_) => page));
          },
        )),
      ],
    ]),
  );
  }
}

class _Module {
  final String title, table, group, note;
  final List<String> fields;
  final bool internal;
  const _Module(this.title, this.table, this.group, this.fields, this.note, [this.internal = false]);
}

class _ModuleScreen extends StatefulWidget {
  final _Module module;
  const _ModuleScreen({required this.module});
  @override
  State<_ModuleScreen> createState() => _ModuleScreenState();
}

class _ModuleScreenState extends State<_ModuleScreen> {
  final form = GlobalKey<FormState>();
  final controllers = <String, TextEditingController>{};
  @override
  void dispose() { for (final c in controllers.values) { c.dispose(); } super.dispose(); }
  @override
  Widget build(BuildContext context) {
    final m = widget.module;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(title: Text(m.title), centerTitle: true, backgroundColor: context.colors.bar, foregroundColor: Colors.white),
      body: ListView(padding: const EdgeInsets.all(18), children: [
        Card(color: context.colors.notice, child: Padding(padding: const EdgeInsets.all(14), child: Text(
          '${m.table}\n${m.note}\n${m.internal ? 'هذه بيانات داخلية للعرض المصرح فقط؛ لا تُعدّل يدوياً.' : 'حقول أولية للمعاينة فقط؛ لا توجد إضافة أو حفظ أو صلاحيات فعلية قبل Backend.'}', textAlign: TextAlign.right))),
        if (m.fields.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Text('هذا الجدول داخلي ولا تُعرض حقوله الحساسة.', textAlign: TextAlign.center)),
        if (m.fields.isNotEmpty) Form(key: form, child: Column(children: [
          for (final f in m.fields) Padding(padding: const EdgeInsets.only(top: 12), child: TextFormField(
            controller: controllers.putIfAbsent(f, TextEditingController.new),
            readOnly: m.internal || f == 'branch_id' || f == 'cashbox_id' || f == 'created_at',
            textAlign: TextAlign.right,
            inputFormatters: f.contains('amount') || f.contains('rate') ? [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))] : null,
            decoration: InputDecoration(labelText: f, border: const OutlineInputBorder(), filled: true, fillColor: context.colors.field,
              hintText: f == 'branch_id' ? (FinExSession.branchName ?? 'يُحدد من جلسة الموظف بعد الربط') :
                f == 'cashbox_id' ? (FinExSession.cashboxName ?? 'يُحدد من الصندوق النشط بعد الربط') : null),
          )),
        ])),
        const SizedBox(height: 18),
        if (!m.internal) ElevatedButton.icon(
          onPressed: () => ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('معاينة فقط: لا يمكن حفظ البيانات قبل ربط Backend والتحقق من الصلاحيات.'))),
          style: ElevatedButton.styleFrom(backgroundColor: AppColors.gold, foregroundColor: AppColors.onGold, minimumSize: const Size.fromHeight(50)),
          icon: const Icon(Icons.info_outline), label: const Text('معاينة — بدون حفظ'),
        ),
      ]),
    );
  }
}
