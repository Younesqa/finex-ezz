import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'app_theme.dart';
import 'phone_number_field.dart';
import 'session_context.dart';

/// UI-only draft. No settings are persisted until the authenticated backend
/// GET/PATCH settings and logo-upload endpoints are integrated.
class SystemSettingsScreen extends StatefulWidget {
  const SystemSettingsScreen({super.key});
  @override
  State<SystemSettingsScreen> createState() => _SystemSettingsScreenState();
}

class _SystemSettingsScreenState extends State<SystemSettingsScreen> {
  final _companyAr = TextEditingController();
  final _companyEn = TextEditingController();
  final _phone = TextEditingController();
  final _address = TextEditingController();
  final _email = TextEditingController();
  final _receiptFooter = TextEditingController();
  final _transferFee = TextEditingController();
  final _transferLimit = TextEditingController();
  final _sessionMinutes = TextEditingController(text: '30');
  final _passwordLength = TextEditingController(text: '8');
  XFile? _logo;
  String _paper = 'A4';
  bool _showLogo = true;
  bool _showAddress = true;
  bool _requirePasswordChange = true;

  @override
  void dispose() {
    for (final c in [
      _companyAr, _companyEn, _phone, _address, _email, _receiptFooter,
      _transferFee, _transferLimit, _sessionMinutes, _passwordLength,
    ]) { c.dispose(); }
    super.dispose();
  }

  Future<void> _pickLogo() async {
    try {
      final result = await ImagePicker().pickImage(
        source: ImageSource.gallery, imageQuality: 85, maxWidth: 1200);
      if (result != null && mounted) setState(() => _logo = result);
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('تعذر اختيار الشعار. تحقق من صلاحية الوصول للصور.')));
    }
  }

  Widget _field(String label, TextEditingController controller,
      {TextInputType? type, String? hint}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextField(
        controller: controller,
        textAlign: TextAlign.right,
        keyboardType: type,
        decoration: InputDecoration(
          labelText: label, hintText: hint, filled: true,
          fillColor: context.colors.field, border: const OutlineInputBorder(),
        ),
      ),
    );
  }

  Widget _section({required IconData icon, required String title,
      required String subtitle, required List<Widget> children}) {
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        leading: Icon(icon, color: context.colors.ink),
        title: Text(title, textAlign: TextAlign.right,
          style: const TextStyle(fontWeight: FontWeight.bold)),
        subtitle: Text(subtitle, textAlign: TextAlign.right),
        childrenPadding: const EdgeInsets.fromLTRB(14, 8, 14, 16),
        children: children,
      ),
    );
  }

  Widget _numberField(String label, TextEditingController controller) =>
      _field(label, controller, type: const TextInputType.numberWithOptions(decimal: true));

  void _notConnected() {
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
      duration: Duration(seconds: 4),
      content: Text('هذه معاينة Frontend فقط. حفظ الإعدادات وتطبيقها على الفواتير والحوالات يحتاج ربط Backend.'),
    ));
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.hasPermission('manage_system_settings')) {
      return Scaffold(
        appBar: AppBar(title: const Text('غير مصرح'),
          backgroundColor: context.colors.bar, foregroundColor: Colors.white),
        body: const Center(child: Text('إعدادات النظام مخصصة للمدير فقط')),
      );
    }
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(title: const Text('إعدادات النظام'),
        centerTitle: true, backgroundColor: context.colors.bar, foregroundColor: Colors.white),
      body: ListView(padding: const EdgeInsets.all(14), children: [
        Card(color: context.colors.notice, child: Padding(
          padding: EdgeInsets.all(12),
          child: Text('إعدادات المدير — نموذج واجهة فقط. القيم التي تدخلها هنا لا تُحفظ بعد إغلاق الشاشة، ولا تغيّر رسوم الحوالات أو سياسات الأمان قبل ربط Backend.',
            textAlign: TextAlign.right),
        )),
        const SizedBox(height: 12),
        _section(icon: Icons.business_outlined, title: 'معلومات الشركة',
          subtitle: 'الاسم والشعار والعنوان ووسائل الاتصال', children: [
            _field('اسم الشركة بالعربي *', _companyAr, hint: 'اسم شركة الصرافة'),
            _field('اسم الشركة بالإنجليزي', _companyEn),
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: PhoneNumberField(
                controller: _phone,
                required: false,
                allowLandline: true,
                textAlign: TextAlign.right,
                decoration: InputDecoration(
                  labelText: 'رقم هاتف الشركة (محمول أو أرضي)', filled: true,
                  fillColor: context.colors.field, border: OutlineInputBorder(),
                ),
              ),
            ),
            _field('عنوان الشركة', _address),
            _field('البريد الإلكتروني', _email,
              type: TextInputType.emailAddress),
            OutlinedButton.icon(
              onPressed: _pickLogo,
              icon: const Icon(Icons.add_photo_alternate_outlined),
              label: Text(_logo == null ? 'اختيار شعار الشركة' : 'الشعار المختار: ${_logo!.name}'),
            ),
            Text('الشعار المختار محلياً للمعاينة؛ لم يُرفع إلى الخادم.',
              textAlign: TextAlign.right,
              style: TextStyle(color: context.colors.muted, fontSize: 12)),
          ]),
        _section(icon: Icons.receipt_long_outlined,
          title: 'إعدادات الفواتير والسندات',
          subtitle: 'بيانات الطباعة لفواتير الصرافة والحوالات', children: [
            SwitchListTile(title: const Text('إظهار شعار الشركة على السندات'),
              value: _showLogo, onChanged: (v) => setState(() => _showLogo = v)),
            SwitchListTile(title: const Text('إظهار عنوان الشركة'),
              value: _showAddress, onChanged: (v) => setState(() => _showAddress = v)),
            _field('نص أسفل الفاتورة / السند', _receiptFooter,
              hint: 'شكراً لتعاملكم معنا'),
            Text('تُطبق الإعدادات على قوالب PDF بعد الربط مع Backend.',
              textAlign: TextAlign.right,
              style: TextStyle(color: context.colors.muted, fontSize: 12)),
          ]),
        _section(icon: Icons.print_outlined, title: 'إعدادات الطباعة',
          subtitle: 'حجم الورق الافتراضي', children: [
            DropdownButtonFormField<String>(
              value: _paper,
              decoration: const InputDecoration(labelText: 'حجم الورق',
                border: OutlineInputBorder()),
              items: const [
                DropdownMenuItem(value: 'A4', child: Text('A4')),
                DropdownMenuItem(value: '80mm', child: Text('طابعة حرارية 80mm')),
              ],
              onChanged: (v) => setState(() => _paper = v ?? 'A4'),
            ),
          ]),
        _section(icon: Icons.swap_horiz_outlined, title: 'إعدادات الحوالات',
          subtitle: 'رسوم الحوالات والحدود العامة', children: [
            _numberField('رسوم الحوالة الافتراضية (قيمة مقترحة)', _transferFee),
            _numberField('الحد الأعلى للحوالة (قيمة مقترحة)', _transferLimit),
            Text('الرسوم والحدود لا تصبح نافذة إلا بعد تحقق Backend منها وحفظها؛ ولا تتجاوز قواعد التحقق الإلزامية.',
              textAlign: TextAlign.right,
              style: TextStyle(color: context.colors.muted, fontSize: 12)),
          ]),
        _section(icon: Icons.shield_outlined, title: 'إعدادات الأمان',
          subtitle: 'مدة الجلسة وسياسة كلمات المرور', children: [
            _numberField('مدة الجلسة بالدقائق', _sessionMinutes),
            _numberField('الحد الأدنى لطول كلمة المرور', _passwordLength),
            SwitchListTile(
              title: const Text('إلزام الموظف بتغيير كلمة المرور الأولية'),
              value: _requirePasswordChange,
              onChanged: (v) => setState(() => _requirePasswordChange = v),
            ),
            Text('تطبيق سياسات الأمان والتحقق من صلاحيات المدير مسؤولية Backend.',
              textAlign: TextAlign.right,
              style: TextStyle(color: context.colors.muted, fontSize: 12)),
          ]),
        const SizedBox(height: 8),
        ElevatedButton.icon(
          onPressed: _notConnected,
          icon: const Icon(Icons.info_outline),
          label: const Text('معاينة الإعدادات — الحفظ بانتظار Backend'),
          style: ElevatedButton.styleFrom(backgroundColor: AppColors.gold,
            foregroundColor: AppColors.onGold, minimumSize: const Size.fromHeight(52)),
        ),
        const SizedBox(height: 24),
      ]),
    );
  }
}
