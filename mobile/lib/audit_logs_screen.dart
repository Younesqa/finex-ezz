import 'dart:convert';

import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/api_client.dart';
import 'services/api_config.dart';
import 'services/api_errors.dart';

class AuditLogsScreen extends StatefulWidget {
  const AuditLogsScreen({super.key});

  @override
  State<AuditLogsScreen> createState() => _AuditLogsScreenState();
}

class _AuditLogsScreenState extends State<AuditLogsScreen> {
  final ApiClient _api = ApiClient();
  List<Map<String, dynamic>> _events = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadEvents();
  }

  Future<void> _loadEvents() async {
    setState(() {
      _loading = true;
      _error = null;
    });

    try {
      final response = await _api.get(
        Uri.parse(ApiConfig.authAuditLogEndpoint),
      );
      if (response.statusCode != 200) {
        throw ApiFailure(jsonDecode(response.body), 'تعذر تحميل سجل التدقيق.');
      }
      final decoded = jsonDecode(response.body);
      if (decoded is! List) {
        throw const FormatException('Invalid audit log response');
      }
      final events = decoded.map((item) {
        if (item is! Map<String, dynamic> ||
            item['event_id'] is! int ||
            item['event_type'] is! String ||
            item['created_at'] is! String) {
          throw const FormatException('Invalid audit event');
        }
        return Map<String, dynamic>.from(item);
      }).toList();
      if (mounted) setState(() => _events = events);
    } on ApiClientException catch (error) {
      if (mounted) setState(() => _error = describeApiError(error));
    } on Exception catch (error) {
      if (mounted) {
        setState(
          () => _error = errorMessage(error),
        );
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String _eventLabel(String type) => switch (type) {
    'login_succeeded' => 'تسجيل دخول ناجح',
    'login_failed' => 'محاولة دخول فاشلة',
    'login_rate_limited' => 'تقييد محاولات الدخول',
    'password_reset_requested' => 'طلب إعادة تعيين كلمة مرور',
    'password_reset_request_throttled' => 'تقييد طلبات إعادة التعيين',
    'password_reset_completed' => 'إعادة تعيين كلمة مرور بواسطة مدير',
    'password_reset_denied' => 'محاولة إعادة تعيين مرفوضة',
    'password_reset_expired' => 'انتهاء صلاحية طلب إعادة التعيين',
    'password_change_completed' => 'تغيير كلمة المرور اكتمل',
    'password_change_failed' => 'فشل التحقق عند تغيير كلمة المرور',
    'password_change_rate_limited' => 'تقييد محاولات تغيير كلمة المرور',
    _ => type,
  };

  String _dateTime(Object? value) {
    final parsed = DateTime.tryParse(value?.toString() ?? '');
    if (parsed == null) return 'وقت غير معروف';
    final local = parsed.toLocal();
    final date =
        '${local.day.toString().padLeft(2, '0')}/${local.month.toString().padLeft(2, '0')}/${local.year}';
    final time =
        '${local.hour.toString().padLeft(2, '0')}:${local.minute.toString().padLeft(2, '0')}';
    return '$date  $time';
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.colors.background,
    appBar: AppBar(
      title: const Text('سجل التدقيق الأمني'),
      centerTitle: true,
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
      actions: [
        IconButton(
          tooltip: 'تحديث',
          onPressed: _loading ? null : _loadEvents,
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: _loading
        ? const Center(child: CircularProgressIndicator())
        : _error != null
        ? Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(_error!, textAlign: TextAlign.center),
                  const SizedBox(height: 12),
                  OutlinedButton(
                    onPressed: _loadEvents,
                    child: const Text('إعادة المحاولة'),
                  ),
                ],
              ),
            ),
          )
        : _events.isEmpty
        ? const Center(child: Text('لا توجد أحداث تدقيق لهذا الفرع.'))
        : RefreshIndicator(
            onRefresh: _loadEvents,
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  color: context.colors.notice,
                  child: Padding(
                    padding: EdgeInsets.all(12),
                    child: Text(
                      'هذا السجل للقراءة فقط. لا تُسجل فيه كلمات المرور أو الرموز السرية.',
                      textDirection: TextDirection.rtl,
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                for (final event in _events)
                  Card(
                    margin: const EdgeInsets.only(bottom: 10),
                    child: ListTile(
                      leading: Icon(
                        event['event_type'] == 'login_failed' ||
                                event['event_type'] == 'password_change_failed'
                            ? Icons.warning_amber
                            : Icons.shield_outlined,
                        color: context.colors.ink,
                      ),
                      title: Text(
                        _eventLabel(event['event_type'] as String),
                        textDirection: TextDirection.rtl,
                      ),
                      subtitle: Text(
                        [
                          if (event['target_username'] is String)
                            'الحساب: ${event['target_username']}',
                          if (event['actor_username'] is String)
                            'المنفذ: ${event['actor_username']}',
                          if (event['branch_id'] != null)
                            'الفرع: ${event['branch_id']}',
                          if (event['ip_address'] is String)
                            'عنوان الشبكة: ${event['ip_address']}',
                          _dateTime(event['created_at']),
                        ].join('\n'),
                        textDirection: TextDirection.rtl,
                      ),
                      isThreeLine: true,
                    ),
                  ),
              ],
            ),
          ),
  );
}
