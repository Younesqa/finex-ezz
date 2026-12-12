import 'package:flutter/material.dart';
import 'session_context.dart';

/// Preview-only notification drawer. Production notifications and approvals
/// must be fetched and authorized by the backend for the signed-in user.
class NotificationsPanel extends StatelessWidget {
  const NotificationsPanel({super.key});
  static const _navy = Color(0xFF001329);
  static const _gold = Color(0xFFFFB900);

  @override
  Widget build(BuildContext context) {
    final manager = FinExSession.isManager;
    final examples = manager
        ? <_ExampleNotification>[
            const _ExampleNotification(Icons.verified_user_outlined, 'طلب موافقة على عملية صرف',
                'مثال: الموظف أحمد يطلب الموافقة على عملية بقيمة 10,000 USD.', true),
            const _ExampleNotification(Icons.payments_outlined, 'طلب سحب نقدي',
                'مثال: موظف يطلب الموافقة على سحب 1,000 USD للزبون عمر.', true),
            const _ExampleNotification(Icons.warning_amber_outlined, 'تنبيه إداري',
                'مثال: توجد حركة تحتاج مراجعة المدير.', false),
          ]
        : <_ExampleNotification>[
            const _ExampleNotification(Icons.schedule_outlined, 'تنبيه دوام',
                'مثال: يرجى الالتزام بموعد بدء الدوام.', false),
            const _ExampleNotification(Icons.mark_email_unread_outlined, 'رسالة من المدير',
                'مثال: يرجى مراجعة إجراءات إغلاق الصندوق.', false),
            const _ExampleNotification(Icons.hourglass_top_outlined, 'حالة طلب الموافقة',
                'مثال: طلبك المالي قيد المراجعة من المدير.', false),
          ];

    return Drawer(
      width: MediaQuery.sizeOf(context).width * .88,
      backgroundColor: const Color(0xFFF8F9FB),
      child: SafeArea(
        child: Column(children: [
          Container(
            color: _navy,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
            child: Row(children: [
              IconButton(onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close, color: Colors.white)),
              const Expanded(child: Text('الإشعارات', textAlign: TextAlign.center,
                  style: TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.bold))),
              const Icon(Icons.notifications_active_outlined, color: _gold),
            ]),
          ),
          Expanded(child: ListView(padding: const EdgeInsets.all(14), children: [
            Text(manager ? 'إشعارات المدير' : 'إشعارات الموظف',
                textAlign: TextAlign.right,
                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17, color: _navy)),
            const SizedBox(height: 10),
            const Card(color: Color(0xFFFFF3D6), child: Padding(
              padding: EdgeInsets.all(12),
              child: Text('هذه أمثلة توضيحية فقط، وليست إشعارات واردة فعلياً. الإشعارات الحقيقية وعددها وحالة قراءتها تحتاج ربط Backend وصلاحيات المستخدم.',
                  textAlign: TextAlign.right),
            )),
            const SizedBox(height: 12),
            for (final item in examples) Card(
              color: Colors.white,
              margin: const EdgeInsets.only(bottom: 12),
              child: Padding(padding: const EdgeInsets.all(14), child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(children: [
                    Icon(item.icon, color: _navy),
                    const SizedBox(width: 9),
                    Expanded(child: Text(item.title, textAlign: TextAlign.right,
                        style: const TextStyle(fontWeight: FontWeight.bold, color: _navy))),
                  ]),
                  const SizedBox(height: 10),
                  Text(item.message, textAlign: TextAlign.right),
                  if (item.needsApproval) ...[
                    const SizedBox(height: 12),
                    const Row(children: [
                      Expanded(child: OutlinedButton(onPressed: null, child: Text('رفض'))),
                      SizedBox(width: 10),
                      Expanded(child: FilledButton(onPressed: null, child: Text('موافقة'))),
                    ]),
                    const Text('القرار معطّل حتى ربط الموافقات بالخادم.',
                        textAlign: TextAlign.right, style: TextStyle(fontSize: 11, color: Colors.black54)),
                  ],
                ],
              )),
            ),
          ])),
        ]),
      ),
    );
  }
}

class _ExampleNotification {
  final IconData icon;
  final String title;
  final String message;
  final bool needsApproval;
  const _ExampleNotification(this.icon, this.title, this.message, this.needsApproval);
}
