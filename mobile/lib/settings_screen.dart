import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'attendance_display_devices_screen.dart';
import 'branches_screen.dart';
import 'session_context.dart';
import 'transfer_fees_screen.dart';
import 'users_screen.dart';

/// The account in use, the theme of this device, and what this user may set up
/// on the server.
class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final manager = FinExSession.isManager;
    final entries = <(IconData, String, String, Widget Function())>[
      // GET/POST /api/users: require_permission("manage_users").
      if (FinExSession.hasPermission('manage_users'))
        (
          Icons.people_outline,
          'إدارة الموظفين والمستخدمين',
          'إضافة موظف وتعديل بياناته وصلاحياته',
          () => const UsersScreen(),
        ),
      if (FinExSession.hasPermission('manage_branches'))
        (
          Icons.store_outlined,
          'إدارة الفروع',
          'إضافة فرع وتعديل بياناته وحالته',
          () => const BranchesScreen(),
        ),
      // PUT /transfers/fees: require_manager.
      if (manager)
        (
          Icons.percent,
          'عمولة الحوالات',
          'تحديد عمولة ثابتة أو مئوية لحوالات الفرع',
          () => const TransferFeesScreen(),
        ),
      if (manager)
        (
          Icons.qr_code_2,
          'أجهزة عرض رمز الحضور',
          'تسجيل الشاشات التي تعرض رمز QR وإلغاؤها',
          () => const AttendanceDisplayDevicesScreen(),
        ),
    ];
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
          centerTitle: true,
          title: const Text('الإعدادات'),
        ),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Card(
              color: context.colors.surface,
              child: ListTile(
                leading: Icon(Icons.account_circle, color: context.colors.ink),
                title: Text(FinExSession.username ?? 'غير محدد'),
                subtitle: Text(
                  '${manager ? 'مدير' : 'موظف'} — الفرع: '
                  '${FinExSession.branchName ?? 'غير محدد'}',
                ),
              ),
            ),
            const SizedBox(height: 12),
            const _ThemeCard(),
            const SizedBox(height: 12),
            for (final (icon, title, subtitle, open) in entries)
              Card(
                color: context.colors.surface,
                child: ListTile(
                  leading: Icon(icon, color: context.colors.ink),
                  title: Text(
                    title,
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  subtitle: Text(subtitle),
                  trailing: const Icon(Icons.chevron_left),
                  onTap: () => Navigator.push(
                    context,
                    MaterialPageRoute<void>(builder: (_) => open()),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _ThemeCard extends StatelessWidget {
  const _ThemeCard();

  Future<void> _choose(BuildContext context, ThemeMode mode) async {
    final messenger = ScaffoldMessenger.of(context);
    if (await ThemeChoice.choose(mode)) return;
    messenger.showSnackBar(
      const SnackBar(
        content: Text('تغيّرت السمة الآن، لكن تعذر حفظها على هذا الجهاز.'),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Card(
    color: context.colors.surface,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(Icons.palette_outlined, color: context.colors.ink),
              const SizedBox(width: 16),
              const Text('السمة', style: TextStyle(fontWeight: FontWeight.bold)),
            ],
          ),
          const SizedBox(height: 12),
          ValueListenableBuilder(
            valueListenable: ThemeChoice.mode,
            builder: (context, mode, _) => SegmentedButton<ThemeMode>(
              segments: const [
                ButtonSegment(
                  value: ThemeMode.light,
                  icon: Icon(Icons.light_mode_outlined),
                  label: Text('فاتح'),
                ),
                ButtonSegment(
                  value: ThemeMode.dark,
                  icon: Icon(Icons.dark_mode_outlined),
                  label: Text('داكن'),
                ),
              ],
              selected: {mode},
              onSelectionChanged: (chosen) => _choose(context, chosen.single),
            ),
          ),
        ],
      ),
    ),
  );
}
