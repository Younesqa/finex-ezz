import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'services/api_client.dart';
import 'services/api_config.dart';

class PasswordResetRequestsScreen extends StatefulWidget {
  const PasswordResetRequestsScreen({super.key});

  @override
  State<PasswordResetRequestsScreen> createState() =>
      _PasswordResetRequestsScreenState();
}

class _PasswordResetRequestsScreenState
    extends State<PasswordResetRequestsScreen> {
  final ApiClient _api = ApiClient();
  List<Map<String, dynamic>> _requests = [];
  bool _loading = true;
  final Set<int> _processing = {};
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadRequests();
  }

  Future<void> _loadRequests() async {
    setState(() {
      _loading = true;
      _error = null;
    });

    try {
      final response = await _api.get(
        Uri.parse(ApiConfig.passwordResetRequestsEndpoint),
      );
      if (response.statusCode != 200) {
        throw Exception(_responseMessage(response.body));
      }
      final decoded = jsonDecode(response.body);
      if (decoded is! List) {
        throw const FormatException('Invalid reset request list');
      }
      final requests = decoded.map((item) {
        if (item is! Map<String, dynamic> ||
            item['request_id'] is! int ||
            item['username'] is! String ||
            item['full_name'] is! String) {
          throw const FormatException('Invalid reset request');
        }
        return Map<String, dynamic>.from(item);
      }).toList();
      if (mounted) setState(() => _requests = requests);
    } on ApiClientException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } on Exception catch (error) {
      if (mounted) {
        setState(
          () => _error = error.toString().replaceFirst('Exception: ', ''),
        );
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _resetPassword(Map<String, dynamic> request) async {
    final requestId = request['request_id'] as int;
    if (!_processing.add(requestId)) return;
    setState(() {});

    try {
      final response = await _api.post(
        Uri.parse(
          '${ApiConfig.passwordResetRequestsEndpoint}/$requestId/reset',
        ),
      );
      if (response.statusCode != 200) {
        throw Exception(_responseMessage(response.body));
      }
      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic> ||
          decoded['temporary_password'] is! String ||
          decoded['must_change_password'] != true) {
        throw const FormatException('Invalid temporary password response');
      }
      final temporaryPassword = decoded['temporary_password'] as String;
      if (mounted) {
        setState(
          () =>
              _requests.removeWhere((item) => item['request_id'] == requestId),
        );
        await _showTemporaryPassword(temporaryPassword);
      }
    } on ApiClientException catch (error) {
      if (mounted) _showMessage(error.message);
    } on Exception catch (error) {
      if (mounted) {
        _showMessage(error.toString().replaceFirst('Exception: ', ''));
      }
    } finally {
      _processing.remove(requestId);
      if (mounted) setState(() {});
    }
  }

  String _responseMessage(String body) {
    final decoded = jsonDecode(body);
    final detail = decoded is Map ? decoded['detail'] : null;
    return detail is String ? detail : 'تعذر إكمال الطلب.';
  }

  Future<void> _showTemporaryPassword(String temporaryPassword) async {
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('كلمة المرور المؤقتة'),
        content: Directionality(
          textDirection: TextDirection.rtl,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                'انقلها للموظف عبر قناة موثوقة. ستُطلب منه كلمة مرور جديدة عند الدخول، ولن يمكن عرض هذه الكلمة مرة أخرى.',
              ),
              const SizedBox(height: 16),
              SelectableText(
                temporaryPassword,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  fontFamily: 'monospace',
                  fontSize: 17,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton.icon(
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: temporaryPassword));
              if (!dialogContext.mounted) return;
              Navigator.of(dialogContext).pop();
              _showMessage('تم نسخ كلمة المرور المؤقتة.');
            },
            icon: const Icon(Icons.copy),
            label: const Text('نسخ'),
          ),
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: const Text('إغلاق'),
          ),
        ],
      ),
    );
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message, textDirection: TextDirection.rtl)),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFF8F9FB),
    appBar: AppBar(
      title: const Text('طلبات إعادة تعيين كلمة المرور'),
      centerTitle: true,
      backgroundColor: const Color(0xFF001329),
      foregroundColor: Colors.white,
      actions: [
        IconButton(
          tooltip: 'تحديث',
          onPressed: _loading ? null : _loadRequests,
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
                    onPressed: _loadRequests,
                    child: const Text('إعادة المحاولة'),
                  ),
                ],
              ),
            ),
          )
        : _requests.isEmpty
        ? const Center(child: Text('لا توجد طلبات معلقة.'))
        : RefreshIndicator(
            onRefresh: _loadRequests,
            child: ListView.separated(
              padding: const EdgeInsets.all(16),
              itemCount: _requests.length,
              separatorBuilder: (_, _) => const SizedBox(height: 10),
              itemBuilder: (context, index) {
                final request = _requests[index];
                final requestId = request['request_id'] as int;
                return Card(
                  child: ListTile(
                    leading: const CircleAvatar(child: Icon(Icons.lock_reset)),
                    title: Text(request['full_name'] as String),
                    subtitle: Text(
                      '${request['username']} · الفرع ${request['branch_id']}',
                      textDirection: TextDirection.rtl,
                    ),
                    trailing: IconButton(
                      tooltip: 'إنشاء كلمة مؤقتة',
                      onPressed: _processing.contains(requestId)
                          ? null
                          : () => _resetPassword(request),
                      icon: _processing.contains(requestId)
                          ? const SizedBox(
                              width: 20,
                              height: 20,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.key),
                    ),
                  ),
                );
              },
            ),
          ),
  );
}
