import 'dart:convert';

import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'dashboards/employee_dashboard.dart';
import 'dashboards/manager_dashboard.dart';
import 'login.dart';
import 'services/api_client.dart';
import 'services/api_config.dart';
import 'services/auth_service.dart';
import 'session_context.dart';

/// The Arabic reason for a refused password change. Never shows the server's
/// own text or raw JSON: it may be technical, English or unexpected.
@visibleForTesting
String passwordChangeErrorMessage(int statusCode, String? body) {
  Object? detail;
  try {
    final decoded = body == null || body.isEmpty ? null : jsonDecode(body);
    detail = decoded is Map ? decoded['detail'] : null;
  } on FormatException {
    detail = null;
  }
  if (statusCode == 422) return _validationMessage(detail);
  if (statusCode >= 500) {
    return 'حدث خطأ في الخادم، ولم تتغير كلمة المرور. أعد المحاولة لاحقاً.';
  }
  return switch ((statusCode, detail)) {
    (400, 'Current password is incorrect') => 'كلمة المرور المؤقتة غير صحيحة.',
    (409, _) =>
      'لا يوجد تغيير كلمة مرور مطلوب لهذا الحساب. سجّل الدخول من جديد.',
    (429, _) =>
      'محاولات كثيرة لتغيير كلمة المرور. انتظر 15 دقيقة ثم أعد المحاولة.',
    _ => 'تعذر تغيير كلمة المرور (رمز $statusCode). أعد المحاولة.',
  };
}

const _fallbackValidation =
    'رفض الخادم بيانات تغيير كلمة المرور. تحقق من الحقول وأعد المحاولة.';

String _validationMessage(Object? detail) {
  if (detail == 'New password must differ from the temporary password') {
    return 'يجب أن تختلف كلمة المرور الجديدة عن المؤقتة.';
  }
  if (detail is! List) return _fallbackValidation;
  for (final item in detail) {
    if (item is! Map) continue;
    final location = item['loc'];
    final field = location is List && location.isNotEmpty
        ? location.last
        : null;
    final type = item['type'];
    if (field == 'current_password') {
      return type == 'string_too_long'
          ? 'كلمة المرور الحالية تتجاوز الحد المسموح.'
          : 'أدخل كلمة المرور المؤقتة أو الحالية.';
    }
    if (field == 'new_password') {
      return type == 'string_too_long'
          ? 'كلمة المرور الجديدة تتجاوز الحد المسموح (128 خانة).'
          : 'كلمة المرور الجديدة يجب ألا تقل عن 12 خانة.';
    }
    if (field == 'body') {
      return 'لم يصل الطلب إلى الخادم بصيغة صحيحة. أعد المحاولة، '
          'وإن تكرر ذلك فأبلغ الدعم الفني.';
    }
  }
  return _fallbackValidation;
}

class ChangePasswordScreen extends StatefulWidget {
  static const String routeName = '/password-change';

  const ChangePasswordScreen({super.key, this.apiClient});

  final ApiClient? apiClient;

  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {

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
        if (!mounted) return;
        setState(
          () => _error = passwordChangeErrorMessage(
            response.statusCode,
            response.body,
          ),
        );
        return;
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
      setState(
        () => _error = switch (error) {
          ValidationError(:final responseBody) => passwordChangeErrorMessage(
            422,
            responseBody,
          ),
          SessionExpired() || Unauthorized() =>
            'انتهت الجلسة. سجّل الدخول من جديد ثم غيّر كلمة المرور.',
          Forbidden() => 'ليست لديك صلاحية لتنفيذ هذه العملية.',
          TimeoutError() =>
            'انتهت مهلة انتظار الخادم. تحقق من الاتصال وأعد المحاولة.',
          NetworkError() =>
            'تعذر الاتصال بالخادم. تحقق من الشبكة وأعد المحاولة.',
        },
      );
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
    backgroundColor: context.colors.brand,
    appBar: AppBar(
      title: const Text('تغيير كلمة المرور'),
      backgroundColor: context.colors.brand,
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
                  const Icon(Icons.lock_reset, color: AppColors.gold, size: 56),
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
                      style: TextStyle(color: AppColors.onBrandDanger),
                    ),
                  ],
                  const SizedBox(height: 20),
                  FilledButton(
                    onPressed: _busy ? null : _submit,
                    style: FilledButton.styleFrom(
                      backgroundColor: AppColors.gold,
                      foregroundColor: AppColors.onGold,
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
        fillColor: context.colors.field,
        border: const OutlineInputBorder(),
        suffixIcon: IconButton(
          onPressed: () => setState(() => _obscure = !_obscure),
          icon: Icon(_obscure ? Icons.visibility_off : Icons.visibility),
        ),
      ),
    ),
  );
}
