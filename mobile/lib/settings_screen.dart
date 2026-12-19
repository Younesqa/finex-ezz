import 'package:flutter/material.dart';
import 'session_context.dart';
import 'system_settings_screen.dart';

const _navy = Color(0xFF001329);

/// Personal settings UI. Account changes require authenticated backend APIs.
class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  String _language = 'العربية';
  bool _darkMode = false;
  bool _notifications = true;

  void _backendNotice() {
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
      content: Text('هذه الوظيفة تحتاج ربط Backend آمن قبل تفعيل التعديل والحفظ.'),
    ));
  }

  Widget _tile(IconData icon, String title, {String? subtitle, VoidCallback? onTap}) {
    return Card(
      margin: const EdgeInsets.only(bottom: 9),
      child: ListTile(
        leading: Icon(icon, color: _navy),
        title: Text(title, textAlign: TextAlign.right),
        subtitle: subtitle == null ? null : Text(subtitle, textAlign: TextAlign.right),
        trailing: const Icon(Icons.chevron_left),
        onTap: onTap ?? _backendNotice,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final manager = FinExSession.isManager;
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        backgroundColor: _navy,
        foregroundColor: Colors.white,
        centerTitle: true,
        title: const Text('الإعدادات'),
      ),
      body: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Card(
            color: const Color(0xFFFFF5D7),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                'واجهة إعدادات تجريبية. بيانات الحساب والشركة وتغيير كلمة المرور لا تُحفظ قبل ربط Backend. خيارات العرض أدناه محلية لهذه الشاشة فقط.',
                textAlign: TextAlign.right,
              ),
            ),
          ),
          const SizedBox(height: 12),
          const Text('الإعدادات الشخصية', textAlign: TextAlign.right,
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          _tile(Icons.person_outline, 'الملف الشخصي',
              subtitle: 'المستخدم: ${FinExSession.username ?? 'غير محدد'} | الفرع: ${FinExSession.branchName ?? 'غير محدد'}'),
          _tile(Icons.lock_outline, 'تغيير كلمة المرور',
              subtitle: 'تتطلب التحقق من كلمة المرور الحالية'),
          Card(child: ListTile(
            leading: const Icon(Icons.language, color: _navy),
            title: const Text('اللغة', textAlign: TextAlign.right),
            trailing: DropdownButton<String>(
              value: _language,
              items: ['العربية', 'English'].map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(),
              onChanged: (v) {
                if (v == null) return;
                setState(() => _language = v);
                _backendNotice();
              },
            ),
          )),
          Card(child: SwitchListTile(
            secondary: const Icon(Icons.dark_mode_outlined, color: _navy),
            title: const Text('الوضع الداكن', textAlign: TextAlign.right),
            value: _darkMode,
            onChanged: (v) { setState(() => _darkMode = v); _backendNotice(); },
          )),
          Card(child: SwitchListTile(
            secondary: const Icon(Icons.notifications_outlined, color: _navy),
            title: const Text('تفضيلات الإشعارات', textAlign: TextAlign.right),
            value: _notifications,
            onChanged: (v) { setState(() => _notifications = v); _backendNotice(); },
          )),
          if (manager) ...[
            const SizedBox(height: 18),
            const Text('إعدادات الشركة — المدير فقط', textAlign: TextAlign.right,
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            _tile(Icons.business_outlined, 'معلومات الشركة والشعار',
                subtitle: 'الاسم بالعربي والإنجليزي والعنوان والاتصال',
                onTap: () => Navigator.push(context, MaterialPageRoute(
                  builder: (_) => const SystemSettingsScreen()))),
            _tile(Icons.print_outlined, 'إعدادات الطباعة والمستندات',
                subtitle: 'A4 / 80mm وترويسة الإيصالات',
                onTap: () => Navigator.push(context, MaterialPageRoute(
                  builder: (_) => const SystemSettingsScreen()))),
          ],
          const SizedBox(height: 12),
          const Text('لتسجيل الخروج من الحساب استخدم زر «تسجيل الخروج» في القائمة الجانبية.\nتسجيل الخروج من التطبيق لا ينهي الدوام.',
              textAlign: TextAlign.center, style: TextStyle(color: Colors.black54)),
        ],
      ),
    );
  }
}
