import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'notifications_controller.dart';
import 'services/notification_service.dart';

/// The stored events for the signed-in user, newest first.
class NotificationsPanel extends StatelessWidget {
  const NotificationsPanel({super.key, this.controller, this.onOpen});

  final NotificationsController? controller;

  /// Opens what the notification is about.
  final void Function(AppNotification item)? onOpen;

  static IconData _icon(String type) => switch (type) {
    'payout_request' || 'payout_decision' => Icons.verified_user_outlined,
    'transfer_request' || 'transfer_decision' => Icons.send_outlined,
    'closing_request' || 'closing_decision' => Icons.lock_outline,
    'vault_request' ||
    'vault_decision' ||
    'cashbox_deposit' => Icons.account_balance_wallet_outlined,
    'employee_transfer_request' ||
    'employee_transfer_result' => Icons.swap_horiz,
    'attendance_review' || 'attendance_decision' => Icons.schedule_outlined,
    'password_reset_request' => Icons.lock_reset,
    'ai_alert' => Icons.insights_outlined,
    'unusual_transfer' => Icons.warning_amber_rounded,
    'operation_cancelled' => Icons.undo,
    _ => Icons.notifications_outlined,
  };

  Widget _tile(BuildContext context, AppNotification item) => Card(
    key: ValueKey('notification-${item.id}'),
    color: item.isRead ? context.colors.surface : context.colors.notice,
    child: ListTile(
      leading: Icon(_icon(item.type), color: context.colors.ink),
      title: Text(
        item.title,
        style: TextStyle(
          fontWeight: item.isRead ? FontWeight.normal : FontWeight.bold,
        ),
      ),
      subtitle: Text(
        '${item.message}\n${formatHebronDateTime(item.createdAt)}',
      ),
      trailing: IconButton(
        tooltip: item.isRead ? 'تعليم كغير مقروء' : 'تعليم كمقروء',
        icon: Icon(
          item.isRead
              ? Icons.mark_email_read_outlined
              : Icons.mark_email_unread_outlined,
        ),
        onPressed: () => controller?.setRead(item, !item.isRead),
      ),
      onTap: () => onOpen?.call(item),
    ),
  );

  Widget _body(BuildContext context) {
    final state = controller;
    final items = state?.items;
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        if (state?.error != null)
          ListTile(
            title: Text(state!.error!),
            trailing: IconButton(
              tooltip: 'إعادة المحاولة',
              onPressed: state.refresh,
              icon: const Icon(Icons.refresh),
            ),
          )
        else if (state != null && items == null)
          const Center(child: CircularProgressIndicator()),
        if (state == null || (items != null && items.isEmpty))
          const Text('لا توجد إشعارات.', textAlign: TextAlign.center),
        if ((state?.unread ?? 0) > 0 && items != null)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton.icon(
              onPressed: state!.readAll,
              icon: const Icon(Icons.done_all),
              label: const Text('تعليم الكل كمقروء'),
            ),
          ),
        for (final item in items ?? const <AppNotification>[]) _tile(context, item),
        if (state != null && state.hasMore)
          TextButton(
            onPressed: state.loadingMore ? null : state.loadMore,
            child: const Text('تحميل المزيد'),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => Drawer(
    width: MediaQuery.sizeOf(context).width * .88,
    backgroundColor: context.colors.background,
    child: SafeArea(
      child: Column(
        children: [
          Container(
            color: context.colors.bar,
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                IconButton(
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close, color: Colors.white),
                ),
                const Expanded(
                  child: Text(
                    'الإشعارات',
                    textAlign: TextAlign.center,
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 20,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
                const Icon(Icons.notifications_active_outlined, color: AppColors.gold),
              ],
            ),
          ),
          Expanded(
            child: Directionality(
              textDirection: TextDirection.rtl,
              child: controller == null
                  ? _body(context)
                  : ListenableBuilder(
                      listenable: controller!,
                      builder: (context, _) => _body(context),
                    ),
            ),
          ),
        ],
      ),
    ),
  );
}
