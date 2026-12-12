import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'session_context.dart';
import 'users_screen.dart';
import 'finance_screen.dart';
import 'customers_screen.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

/// ERD module navigator. No database operations occur in this screen.
class DatabaseModulesScreen extends StatelessWidget {
  const DatabaseModulesScreen({super.key});

  static const modules = <_Module>[
    _Module('الفروع', 'branches', 'الإدارة', ['branch_name','location','phone'], 'إدارة الفروع للمدير'),
    _Module('المستخدمون والموظفون', 'users', 'الإدارة', ['full_name','username','branch_id','phone','role','is_active','can_manage_exchange_rates'], 'يوجد نموذج موظفين'),
    _Module('العملاء', 'customers', 'الإدارة', ['full_name','full_name_en','street','city','phone','country','work_sector','customer_status','document_type','document_number'], 'يوجد قسم الزبائن'),
    _Module('المستفيدون', 'beneficiaries', 'الإدارة', ['customer_id','full_name','full_name_en','phone','country','city','address','document_type','document_number'], 'بيانات المستفيدين'),
    _Module('العملات', 'currencies', 'العملات والصناديق', ['currency_code','currency_name','currency_symbol','is_active'], 'تعريف العملات'),
    _Module('أسعار الصرف', 'exchange_rates', 'العملات والصناديق', ['base_currency_id','quote_currency_id','buy_rate','sell_rate'], 'أسعار يحددها المدير'),
    _Module('تاريخ أسعار الصرف', 'exchange_rate_history', 'العملات والصناديق', ['rate_id','base_currency_id','quote_currency_id','old_buy_rate','old_sell_rate','new_buy_rate','new_sell_rate','changed_by','change_reason'], 'سجل تدقيق للقراءة فقط', true),
    _Module('أسعار التقييم المحاسبي', 'accounting_valuation_rates', 'العملات والصناديق', ['currency_id','usd_per_unit','effective_at','created_by','notes'], 'تقييم مستقل مقابل USD'),
    _Module('الصناديق', 'cashboxes', 'العملات والصناديق', ['branch_id','currency_id','balance','is_active'], 'ربط الصندوق بالفرع والعملة'),
    _Module('حركات الصناديق', 'cashbox_transactions', 'العملات والصناديق', ['cashbox_id','transaction_id','user_id','transaction_type','amount','balance_before','balance_after','notes'], 'حركات مسجلة من الخادم فقط', true),
    _Module('العمليات المالية', 'transactions', 'الحركات والسندات', ['branch_id','user_id','customer_id','beneficiary_id','transaction_type','base_currency_id','quote_currency_id','amount','exchange_rate','converted_amount','transaction_status'], 'شراء وبيع وحركات أخرى'),
    _Module('تفاصيل العمليات', 'transaction_items', 'الحركات والسندات', ['transaction_id','currency_id','item_type','amount','exchange_rate','notes'], 'أسطر العملية', true),
    _Module('الحوالات', 'transfer_details', 'الحركات والسندات', ['transaction_id','amount','base_currency_id','sending_branch_id','payout_branch_id','payout_cashbox_id','payout_user_id','payout_status'], 'بيانات الحوالة وصرفها'),
    _Module('سندات العملاء', 'customer_vouchers', 'الحركات والسندات', ['voucher_type','branch_id','cashbox_id','customer_id','currency_id','amount','description','journal_entry_id','posted'], 'قبض وصرف؛ يوجد نموذج المالية'),
    _Module('القيود اليومية', 'journal_entries', 'المحاسبة', ['entry_number','entry_date','branch_id','transaction_id','created_by','description','entry_status'], 'يوجد نموذج قيد متعدد الأسطر'),
    _Module('أسطر القيود', 'journal_entry_lines', 'المحاسبة', ['entry_id','account_id','currency_id','debit','credit','exchange_rate','description','debit_usd','credit_usd'], 'سجلات محاسبية مرتبطة بالقيد', true),
    _Module('دليل الحسابات', 'accounts', 'المحاسبة', ['account_code','account_name','account_type','parent_account_id','is_active'], 'شجرة الحسابات'),
    _Module('أرصدة العملاء', 'customer_currency_balances', 'المحاسبة', ['customer_id','currency_id','balance'], 'أرصدة مشتقة/محكومة بالخادم', true),
    _Module('دفتر العملاء', 'customer_ledger_entries', 'المحاسبة', ['customer_id','currency_id','amount','created_at','ledger_id','voucher_id'], 'قيود دفتر العملاء', true),
    _Module('المصاريف', 'expenses', 'المحاسبة', ['branch_id','account_id','currency_id','amount','expense_date','description','payment_method','cashbox_id','journal_entry_id','created_by'], 'يوجد نموذج مصاريف في المالية'),
    _Module('روابط الصندوق والقيود', 'cashbox_journal_links', 'المحاسبة', ['cashbox_transaction_id','journal_entry_id','created_at'], 'ربط داخلي تلقائي', true),
    _Module('الموافقات', 'approvals', 'الرقابة والأمان', ['transaction_id','requested_by','reviewed_by','approval_status','request_reason','review_notes'], 'موافقات المدير'),
    _Module('سجل التدقيق', 'audit_logs', 'الرقابة والأمان', ['user_id','transaction_id','action','entity_type','entity_id','old_values','new_values','details'], 'للعرض المصرح فقط', true),
    _Module('تنبيهات الذكاء الاصطناعي', 'ai_anomalies', 'الرقابة والأمان', ['transaction_id','anomaly_type','description','severity','detection_method','anomaly_status','reviewed_by','review_notes'], 'مراجعة الحركات المشبوهة'),
    _Module('التنبؤات', 'ai_predictions', 'الرقابة والأمان', ['base_currency_id','quote_currency_id','prediction_days','predicted_direction','confidence_score','model_name','explanation','target_date'], 'اتجاه العملة ليوم أو يومين'),
    _Module('الحضور والدوام', 'attendance', 'الإدارة', ['user_id','branch_id','check_in','check_out','attendance_status','check_in_latitude','check_in_longitude','notes'], 'دوام الموظفين'),
    _Module('الإشعارات', 'notifications', 'الرقابة والأمان', ['user_id','transaction_id','title','message','notification_type','is_read','created_at','read_at'], 'إشعارات الموظف'),
    _Module('إعدادات النظام', 'system_settings', 'الإدارة', ['setting_key','setting_value','description'], 'للمدير فقط'),
    _Module('رموز تحديث الجلسات', 'auth_refresh_tokens', 'الرقابة والأمان', [], 'أمني داخلي: لا تعرض الرموز', true),
  ];

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFF8F9FB),
    appBar: AppBar(title: const Text('وحدات قاعدة بيانات FinEx'), centerTitle: true, backgroundColor: _navy, foregroundColor: Colors.white),
    body: ListView(padding: const EdgeInsets.all(14), children: [
      const Card(color: Color(0xFFFFF5D7), child: Padding(padding: EdgeInsets.all(14), child: Text(
        'هذه خريطة واجهات مبنية على ERD، وليست قاعدة بيانات محلية. المعرّفات الأساسية والعلاقات تنشأ وتتحقق في PostgreSQL عبر Backend. الحفظ المالي والصلاحيات غير مفعّلين هنا.', textAlign: TextAlign.right))),
      for (final group in const ['الإدارة','العملات والصناديق','الحركات والسندات','المحاسبة','الرقابة والأمان']) ...[
        Padding(padding: const EdgeInsets.fromLTRB(8, 18, 8, 8), child: Text(group, textAlign: TextAlign.right, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: _navy))),
        for (final m in modules.where((m) => m.group == group)) Card(child: ListTile(
          leading: Icon(m.internal ? Icons.shield_outlined : Icons.table_chart_outlined, color: _navy),
          title: Text(m.title, textAlign: TextAlign.right),
          subtitle: Text('${m.table}  •  ${m.note}', textAlign: TextAlign.right),
          trailing: const Icon(Icons.chevron_right),
          onTap: () {
            Widget page;
            if (m.table == 'users') { page = const UsersScreen(); }
            else if (m.table == 'customers') { page = const CustomersMenuScreen(); }
            else if (['customer_vouchers','journal_entries','expenses'].contains(m.table)) { page = const FinanceScreen(); }
            else { page = _ModuleScreen(module: m); }
            Navigator.push(context, MaterialPageRoute(builder: (_) => page));
          },
        )),
      ],
    ]),
  );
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
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(title: Text(m.title), centerTitle: true, backgroundColor: _navy, foregroundColor: Colors.white),
      body: ListView(padding: const EdgeInsets.all(18), children: [
        Card(color: const Color(0xFFFFF5D7), child: Padding(padding: const EdgeInsets.all(14), child: Text(
          '${m.table}\n${m.note}\n${m.internal ? 'هذه بيانات داخلية للعرض المصرح فقط؛ لا تُعدّل يدوياً.' : 'حقول أولية للمعاينة فقط؛ لا توجد إضافة أو حفظ أو صلاحيات فعلية قبل Backend.'}', textAlign: TextAlign.right))),
        if (m.fields.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Text('هذا الجدول داخلي ولا تُعرض حقوله الحساسة.', textAlign: TextAlign.center)),
        if (m.fields.isNotEmpty) Form(key: form, child: Column(children: [
          for (final f in m.fields) Padding(padding: const EdgeInsets.only(top: 12), child: TextFormField(
            controller: controllers.putIfAbsent(f, TextEditingController.new),
            readOnly: m.internal || f == 'branch_id' || f == 'cashbox_id' || f == 'created_at',
            textAlign: TextAlign.right,
            inputFormatters: f.contains('amount') || f.contains('rate') ? [FilteringTextInputFormatter.allow(RegExp(r'[0-9.]'))] : null,
            decoration: InputDecoration(labelText: f, border: const OutlineInputBorder(), filled: true, fillColor: Colors.white,
              hintText: f == 'branch_id' ? (FinExSession.branchName ?? 'يُحدد من جلسة الموظف بعد الربط') :
                f == 'cashbox_id' ? (FinExSession.cashboxName ?? 'يُحدد من الصندوق النشط بعد الربط') : null),
          )),
        ])),
        const SizedBox(height: 18),
        if (!m.internal) ElevatedButton.icon(
          onPressed: () => ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('معاينة فقط: لا يمكن حفظ البيانات قبل ربط Backend والتحقق من الصلاحيات.'))),
          style: ElevatedButton.styleFrom(backgroundColor: _gold, foregroundColor: _navy, minimumSize: const Size.fromHeight(50)),
          icon: const Icon(Icons.info_outline), label: const Text('معاينة — بدون حفظ'),
        ),
      ]),
    );
  }
}
