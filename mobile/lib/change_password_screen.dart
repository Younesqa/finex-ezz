import 'dart:convert';

import 'package:flutter/material.dart';

import 'dashboards/employee_dashboard.dart';
import 'dashboards/manager_dashboard.dart';
import 'login.dart';
import 'services/api_client.dart';
import 'services/api_config.dart';
import 'services/auth_service.dart';
import 'session_context.dart';

String _passwordChangeErrorMessage(dynamic decoded) {
  final detail = decoded is Map ? decoded['detail'] : null;
  if (detail is String) return detail;
  if (detail is List) {
    for (final item in detail) {
      if (item is! Map) continue;
      final location = item['loc'];
      final field = location is List && location.isNotEmpty
          ? location.last
          : null;
      final type = item['type'];
      if (field == 'current_password') {
        if (type == 'missing' || type == 'string_too_short') {
          return 'أدخل كلمة المرور المؤقتة أو الحالية.';
        }
        if (type == 'string_too_long') {
          return 'كلمة المرور الحالية تتجاوز الحد المسموح.';
        }
      }
      if (field == 'new_password') {
        if (type == 'missing' || type == 'string_too_short') {
          return 'كلمة المرور الجديدة يجب ألا تقل عن 12 خانة.';
        }
        if (type == 'string_too_long') {
          return 'كلمة المرور الجديدة تتجاوز الحد المسموح.';
        }
      }
      final message = item['msg'];
      if (message is String && message.trim().isNotEmpty) {
        return 'بيانات تغيير كلمة المرور غير صالحة: ${message.trim()}';
      }
    }
  }
  return 'تعذر التحقق من بيانات تغيير كلمة المرور.';
}

class ChangePasswordScreen extends StatefulWidget {
  static const String routeName = '/password-change';

  const ChangePasswordScreen({super.key, this.apiClient});

  final ApiClient? apiClient;

  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {
  static const Color _navy = Color(0xFF001226);
  static const Color _gold = Color(0xFFFFB900);

  final _formKey = GlobalKey<FormState>();
  final _currentPassword = TextEditingController();
  final _newPassword = TextEditingController();
  final _confirmation = TextEditingController();
  bool _busy = false;
  bool _obscure = true;
  String? _error;

  @override
  void dispose() {
    _currentPassword.dispose();
    _newPassword.dispose();
    _confirmation.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !(_formKey.currentState?.validate() ?? false)) return;
    if (_currentPassword.text == _newPassword.text) {
      setState(() => _error = 'يجب أن تختلف كلمة المرور الجديدة عن المؤقتة.');
      return;
    }

    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });

    try {
      final response = await (widget.apiClient ?? ApiClient()).post(
        Uri.parse(ApiConfig.passwordChangeEndpoint),
        headers: const {'Content-Type': 'application/json'},
        body: jsonEncode({
          'current_password': _currentPassword.text,
          'new_password': _newPassword.text,
        }),
      );
      if (response.statusCode != 200) {
        final decoded = jsonDecode(response.body);
        throw Exception(_passwordChangeErrorMessage(decoded));
      }

      if (!mounted) return;
      Navigator.of(context).pushAndRemoveUntil<void>(
        MaterialPageRoute<void>(
          settings: const RouteSettings(name: '/dashboard'),
          builder: (_) => FinExSession.isManager
              ? const ManagerDashboard()
              : const EmployeeDashboard(),
        ),
        (_) => false,
      );
    } on ApiClientException catch (error) {
      if (!mounted) return;
      setState(() => _error = 'انتهت الجلسة أو تعذر الاتصال. ${error.message}');
    } on FormatException {
      if (!mounted) return;
      setState(() => _error = 'استجابة غير صالحة من الخادم.');
    } on Exception catch (error) {
      if (!mounted) return;
      final details = error.toString().replaceFirst('Exception: ', '');
      setState(() {
        _error = details.contains('Current password is incorrect')
            ? 'كلمة المرور المؤقتة غير صحيحة.'
            : details;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _logout() async {
    if (_busy) return;
    setState(() => _busy = true);
    final messenger = ScaffoldMessenger.of(context);
    final result = await AuthService().logout();
    FinExSession.clear();
    if (!mounted) return;
    if (!result.localCredentialsCleared) {
      messenger.showSnackBar(
        const SnackBar(
          content: Text('تعذر حذف بيانات الجلسة المحلية بالكامل.'),
        ),
      );
    }
    Navigator.of(context).pushAndRemoveUntil<void>(
      MaterialPageRoute<void>(
        settings: const RouteSettings(name: LoginScreen.routeName),
        builder: (_) => const LoginScreen(),
      ),
      (_) => false,
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: _navy,
    appBar: AppBar(
      title: const Text('تغيير كلمة المرور'),
      backgroundColor: _navy,
      foregroundColor: Colors.white,
      actions: [
        TextButton(
          onPressed: _busy ? null : _logout,
          child: const Text(
            'تسجيل الخروج',
            style: TextStyle(color: Colors.white),
          ),
        ),
      ],
    ),
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 480),
            child: Form(
              key: _formKey,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Icon(Icons.lock_reset, color: _gold, size: 56),
                  const SizedBox(height: 16),
                  const Text(
                    'يلزم تعيين كلمة مرور جديدة قبل استخدام النظام.',
                    textAlign: TextAlign.center,
                    textDirection: TextDirection.rtl,
                    style: TextStyle(color: Colors.white, fontSize: 18),
                  ),
                  const SizedBox(height: 24),
                  _passwordField(
                    controller: _currentPassword,
                    label: 'كلمة المرور المؤقتة / الحالية',
                  ),
                  const SizedBox(height: 12),
                  _passwordField(
                    controller: _newPassword,
                    label: 'كلمة المرور الجديدة',
                    validator: (value) {
                      if (value == null || value.length < 12) {
                        return 'يجب ألا تقل كلمة المرور عن 12 خانة.';
                      }
                      return null;
                    },
                  ),
                  const SizedBox(height: 12),
                  _passwordField(
                    controller: _confirmation,
                    label: 'تأكيد كلمة المرور الجديدة',
                    validator: (value) => value != _newPassword.text
                        ? 'كلمتا المرور غير متطابقتين.'
                        : null,
                  ),
                  if (_error != null) ...[
                    const SizedBox(height: 12),
                    Text(
                      _error!,
                      textAlign: TextAlign.center,
                      textDirection: TextDirection.rtl,
                      style: const TextStyle(color: Colors.redAccent),
                    ),
                  ],
                  const SizedBox(height: 20),
                  FilledButton(
                    onPressed: _busy ? null : _submit,
                    style: FilledButton.styleFrom(
                      backgroundColor: _gold,
                      foregroundColor: _navy,
                      padding: const EdgeInsets.symmetric(vertical: 15),
                    ),
                    child: _busy
                        ? const SizedBox(
                            width: 22,
                            height: 22,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Text('حفظ كلمة المرور'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    ),
  );

  Widget _passwordField({
    required TextEditingController controller,
    required String label,
    String? Function(String?)? validator,
  }) => Directionality(
    textDirection: TextDirection.rtl,
    child: TextFormField(
      controller: controller,
      obscureText: _obscure,
      enabled: !_busy,
      autocorrect: false,
      enableSuggestions: false,
      maxLength: 128,
      validator:
          validator ??
          (value) => value == null || value.isEmpty ? 'هذا الحقل مطلوب.' : null,
      decoration: InputDecoration(
        labelText: label,
        filled: true,
        fillColor: Colors.white,
        border: const OutlineInputBorder(),
        suffixIcon: IconButton(
          onPressed: () => setState(() => _obscure = !_obscure),
          icon: Icon(_obscure ? Icons.visibility_off : Icons.visibility),
        ),
      ),
    ),
  );
}
