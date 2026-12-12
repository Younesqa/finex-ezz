import 'package:flutter/material.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

/// Frontend-only schema-aligned user form. Never stores passwords locally.
/// Manager authorization and password hashing must be enforced by Backend.
class UsersScreen extends StatefulWidget {
  const UsersScreen({super.key});
  @override
  State<UsersScreen> createState() => _UsersScreenState();
}

class _UsersScreenState extends State<UsersScreen> {
  final _form = GlobalKey<FormState>();
  final fullName = TextEditingController();
  final username = TextEditingController();
  final phone = TextEditingController();
  final branch = TextEditingController();
  String role = 'employee';
  bool active = true;
  bool manageRates = false;

  @override
  void dispose() {
    fullName.dispose(); username.dispose(); phone.dispose(); branch.dispose(); super.dispose();
  }

  Widget field(String label, TextEditingController controller, {bool required = true}) =>
    Padding(padding: const EdgeInsets.only(bottom: 14), child: TextFormField(
      controller: controller, textAlign: TextAlign.right,
      decoration: InputDecoration(labelText: label, filled: true, fillColor: Colors.white,
        border: const OutlineInputBorder()),
      validator: (value) => required && (value == null || value.trim().isEmpty)
        ? 'هذا الحقل مطلوب' : null,
    ));

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFF8F9FB),
    appBar: AppBar(title: const Text('الموظفون والمستخدمون'), backgroundColor: _navy,
      foregroundColor: Colors.white, centerTitle: true),
    body: Form(key: _form, child: ListView(padding: const EdgeInsets.all(18), children: [
      const Card(child: Padding(padding: EdgeInsets.all(14), child: Text(
        'حقول نموذج المستخدم مطابقة لجدول users في نسخة FinEx. هذه معاينة فقط: إضافة المستخدمين وتعديل الصلاحيات للمدير عبر Backend بعد التحقق من الهوية.',
        textAlign: TextAlign.right))),
      const SizedBox(height: 16),
      field('الاسم الكامل (full_name)', fullName),
      field('اسم المستخدم (username)', username),
      field('رقم الفرع (branch_id) — سيصبح قائمة فروع', branch),
      field('الهاتف (phone)', phone, required: false),
      Padding(padding: const EdgeInsets.only(bottom: 12), child: DropdownButtonFormField<String>(
        value: role, decoration: const InputDecoration(labelText: 'الدور (role)', border: OutlineInputBorder()),
        items: const [DropdownMenuItem(value: 'employee', child: Text('موظف')),
          DropdownMenuItem(value: 'manager', child: Text('مدير'))],
        onChanged: (v) => setState(() => role = v ?? 'employee'),
      )),
      SwitchListTile(title: const Text('الحساب نشط (is_active)'), value: active,
        onChanged: (v) => setState(() => active = v)),
      SwitchListTile(title: const Text('صلاحية إدارة أسعار الصرف (can_manage_exchange_rates)'),
        value: manageRates, onChanged: (v) => setState(() => manageRates = v)),
      const SizedBox(height: 12),
      const Text('user_id وcreated_at يُنشئهما الخادم. كلمة المرور تُرسل بأمان عند إنشاء الحساب، ولا يُعرض password_hash في التطبيق.',
        textAlign: TextAlign.right, style: TextStyle(color: Colors.black54)),
      const SizedBox(height: 18),
      ElevatedButton.icon(
        style: ElevatedButton.styleFrom(backgroundColor: _gold, foregroundColor: _navy,
          minimumSize: const Size.fromHeight(52)),
        onPressed: () {
          if (_form.currentState!.validate()) {
            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
              content: Text('النموذج جاهز مبدئياً. حفظ المستخدم غير متاح قبل ربط Backend وصلاحيات المدير.')));
          }
        },
        icon: const Icon(Icons.fact_check_outlined),
        label: const Text('فحص البيانات (بدون حفظ)'),
      ),
    ])),
  );
}
