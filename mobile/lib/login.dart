import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'app_theme.dart';
import 'dashboards/manager_dashboard.dart';
import 'dashboards/employee_dashboard.dart';
import 'change_password_screen.dart';
import 'session_context.dart';
import 'services/auth_service.dart';
import 'services/api_errors.dart';

Map<String, bool> _permissionGrants(Map<String, dynamic> profile) =>
    Map<String, bool>.fromEntries(
      profile.entries
          .where((entry) => entry.key.startsWith('can_') && entry.value is bool)
          .map(
            (entry) => MapEntry(entry.key.substring(4), entry.value as bool),
          ),
    );

class LoginScreen extends StatefulWidget {
  static const String routeName = '/login';

  const LoginScreen({super.key, this.authService});

  final AuthService? authService;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();
  bool _obscure = true;
  bool _rememberMe = false;
  bool _busy = false;

  late final AuthService _authService = widget.authService ?? AuthService();

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    if (_busy || !(_formKey.currentState?.validate() ?? false)) return;
    FocusScope.of(context).unfocus();
    setState(() => _busy = true);

    try {
      final user = await _authService.login(
        username: _username.text.trim(),
        password: _password.text,
        rememberMe: _rememberMe,
      );
      if (!mounted) return;

      final verified = AuthService.validateUserProfile(user);
      final username = verified['username'] as String;
      final branchId = verified['branch_id'].toString();
      final isManager = verified['role'] == 'manager';
      final mustChangePassword = verified['must_change_password'] == true;
      FinExSession.clear();
      FinExSession.setVerifiedSession(
        user: username,
        branch: branchId,
        branchLabel: branchId,
        manager: isManager,
        grants: _permissionGrants(verified),
      );

      Navigator.of(context).pushReplacement<void, void>(
        MaterialPageRoute<void>(
          settings: RouteSettings(
            name: mustChangePassword
                ? ChangePasswordScreen.routeName
                : '/dashboard',
          ),
          builder: (_) => mustChangePassword
              ? const ChangePasswordScreen()
              : isManager
              ? const ManagerDashboard()
              : const EmployeeDashboard(),
        ),
      );
    } on TimeoutException {
      if (!mounted) return;
      _password.clear();
      _showLoginError('انتهت مهلة الاتصال بالخادم. حاول مرة أخرى.');
    } on SocketException {
      if (!mounted) return;
      _password.clear();
      _showLoginError('تعذر الاتصال بالخادم. تحقق من الشبكة وحاول مرة أخرى.');
    } on http.ClientException {
      if (!mounted) return;
      _password.clear();
      _showLoginError('تعذر الاتصال بالخادم. تحقق من الشبكة وحاول مرة أخرى.');
    } on FormatException {
      if (!mounted) return;
      _password.clear();
      _showLoginError('استجابة غير صالحة من الخادم.');
    } on Exception catch (error) {
      if (!mounted) return;
      _password.clear();
      _showLoginError(_loginErrorMessage(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _loginErrorMessage(Exception error) {
    final details = error.toString().replaceFirst('Exception: ', '').trim();
    if (details == 'Invalid username or password') {
      return 'اسم المستخدم أو كلمة المرور غير صحيحة';
    }
    if (details.isEmpty || details == 'Login failed') {
      return 'تعذر تسجيل الدخول. حاول مرة أخرى.';
    }
    return describeDetail(details) ?? 'تعذر تسجيل الدخول. حاول مرة أخرى.';
  }

  void _showLoginError(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(message, textDirection: TextDirection.rtl),
          backgroundColor: context.colors.dangerFill,
        ),
      );
  }

  void _forgotPassword() {
    showDialog<void>(
      context: context,
      builder: (_) => _ForgotPasswordDialog(
        authService: _authService,
        username: _username.text.trim(),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: context.colors.brand,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 30, vertical: 35),
            child: Form(
              key: _formKey,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  ..._logo(),
                  const SizedBox(height: 42),
                  _field(
                    controller: _username,
                    hint: 'اسم المستخدم',
                    icon: Icons.person_outline,
                    validator: (v) => (v == null || v.trim().isEmpty)
                        ? 'يرجى إدخال اسم المستخدم'
                        : null,
                    action: TextInputAction.next,
                  ),
                  const SizedBox(height: 12),
                  _field(
                    controller: _password,
                    hint: 'كلمة المرور',
                    icon: Icons.lock_outline,
                    password: true,
                    validator: (v) => (v == null || v.isEmpty)
                        ? 'يرجى إدخال كلمة المرور'
                        : null,
                    action: TextInputAction.done,
                    onSubmitted: (_) => _login(),
                  ),
                  const SizedBox(height: 12),
                  _optionsRow(),
                  const SizedBox(height: 12),
                  _loginButton(),
                  const SizedBox(height: 20),
                  const Text(
                    'حسابات الموظفين تُنشأ بواسطة مدير الفرع',
                    textDirection: TextDirection.rtl,
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Colors.white54, fontSize: 12),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  /// The sign and the name of the app.
  List<Widget> _logo() => [
    const Icon(
      Icons.currency_exchange_rounded,
      color: AppColors.gold,
      size: 66,
    ),
    const SizedBox(height: 10),
    RichText(
      text: const TextSpan(
        style: TextStyle(
          fontSize: 44,
          fontWeight: FontWeight.bold,
          letterSpacing: 1,
        ),
        children: [
          TextSpan(
            text: 'Fin',
            style: TextStyle(color: Colors.white),
          ),
          TextSpan(
            text: 'Ex',
            style: TextStyle(color: AppColors.gold),
          ),
        ],
      ),
    ),
    const Text(
      'Mobile App',
      style: TextStyle(color: Colors.white, fontSize: 19, letterSpacing: 2),
    ),
    const SizedBox(height: 12),
    const Text(
      'تطبيق إدارة شركة صرافة',
      textDirection: TextDirection.rtl,
      style: TextStyle(
        color: Colors.white,
        fontSize: 16,
        fontWeight: FontWeight.bold,
      ),
    ),
  ];

  /// To stay signed in, or to ask for a new password.
  Widget _optionsRow() => Row(
    mainAxisAlignment: MainAxisAlignment.spaceBetween,
    children: [
      Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Checkbox(
            value: _rememberMe,
            activeColor: AppColors.gold,
            checkColor: AppColors.onGold,
            side: const BorderSide(color: Colors.white),
            onChanged: _busy
                ? null
                : (v) => setState(() => _rememberMe = v ?? false),
          ),
          const Text('تذكرني', style: TextStyle(color: Colors.white)),
        ],
      ),
      TextButton(
        onPressed: _busy ? null : _forgotPassword,
        child: const Text(
          'نسيت كلمة المرور؟',
          style: TextStyle(
            color: Colors.white,
            decoration: TextDecoration.underline,
            decorationColor: Colors.white,
          ),
        ),
      ),
    ],
  );

  /// Shows a circle while the server answers.
  Widget _loginButton() => SizedBox(
    width: double.infinity,
    height: 52,
    child: ElevatedButton(
      onPressed: _busy ? null : _login,
      style: ElevatedButton.styleFrom(
        backgroundColor: AppColors.gold,
        foregroundColor: Colors.black,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
      ),
      child: _busy
          ? const SizedBox(
              width: 23,
              height: 23,
              child: CircularProgressIndicator(
                strokeWidth: 2.5,
                color: AppColors.onGold,
              ),
            )
          : const Text(
              'تسجيل الدخول',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
            ),
    ),
  );

  Widget _field({
    required TextEditingController controller,
    required String hint,
    required IconData icon,
    required String? Function(String?) validator,
    required TextInputAction action,
    bool password = false,
    ValueChanged<String>? onSubmitted,
  }) {
    return Directionality(
      textDirection: TextDirection.rtl,
      child: TextFormField(
        controller: controller,
        validator: validator,
        textInputAction: action,
        onFieldSubmitted: onSubmitted,
        obscureText: password && _obscure,
        enableSuggestions: !password,
        autocorrect: !password,
        style: const TextStyle(color: Colors.white),
        decoration: InputDecoration(
          hintText: hint,
          hintStyle: const TextStyle(color: Colors.white60, fontSize: 14),
          prefixIcon: Icon(icon, color: Colors.white70),
          suffixIcon: password
              ? IconButton(
                  tooltip: _obscure ? 'إظهار كلمة المرور' : 'إخفاء كلمة المرور',
                  onPressed: () => setState(() => _obscure = !_obscure),
                  icon: Icon(
                    _obscure
                        ? Icons.visibility_off_outlined
                        : Icons.visibility_outlined,
                    color: Colors.white70,
                  ),
                )
              : null,
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(11),
            borderSide: BorderSide(color: context.colors.brandOutline),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(11),
            borderSide: const BorderSide(color: AppColors.gold),
          ),
          errorBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(11),
            borderSide: const BorderSide(color: AppColors.onBrandDanger),
          ),
          focusedErrorBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(11),
            borderSide: const BorderSide(color: AppColors.onBrandDanger),
          ),
          contentPadding: const EdgeInsets.symmetric(
            vertical: 17,
            horizontal: 12,
          ),
        ),
      ),
    );
  }
}

/// Sends a request for a new password to the manager of the branch.
class _ForgotPasswordDialog extends StatefulWidget {
  const _ForgotPasswordDialog({
    required this.authService,
    required this.username,
  });

  final AuthService authService;

  /// What was typed on the login screen.
  final String username;

  @override
  State<_ForgotPasswordDialog> createState() => _ForgotPasswordDialogState();
}

class _ForgotPasswordDialogState extends State<_ForgotPasswordDialog> {
  late final _name = TextEditingController(text: widget.username);
  bool _sending = false;
  bool _submitted = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final username = _name.text.trim();
    if (username.isEmpty) {
      setState(() => _error = 'يرجى إدخال اسم المستخدم.');
      return;
    }
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      await widget.authService.requestPasswordReset(username: username);
      if (mounted) setState(() => _submitted = true);
    } on Exception {
      if (!mounted) return;
      setState(() => _error = 'تعذر إرسال الطلب حالياً. حاول مرة أخرى لاحقاً.');
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    // The keyboard leaves little room on a small phone.
    scrollable: true,
    title: const Text('استعادة كلمة المرور', textDirection: TextDirection.rtl),
    content: Directionality(
      textDirection: TextDirection.rtl,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('أرسل طلباً إلى مدير فرعك لإعادة تعيين كلمة المرور.'),
          const SizedBox(height: 8),
          // Shown to everyone, so that it tells nothing about an account.
          Text(
            'إذا كنت مدير فرع، فتواصل مع مالك النظام.',
            style: TextStyle(color: context.colors.muted),
          ),
          if (!_submitted) ...[
            const SizedBox(height: 16),
            TextField(
              controller: _name,
              enabled: !_sending,
              decoration: const InputDecoration(
                labelText: 'اسم المستخدم',
                prefixIcon: Icon(Icons.person_outline),
                border: OutlineInputBorder(),
              ),
            ),
          ],
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(_error!, style: TextStyle(color: context.colors.danger)),
          ],
          if (_submitted) ...[
            const SizedBox(height: 12),
            const Text(
              'إذا كان الحساب موجوداً ونشطاً، فسيصل الطلب إلى مدير الفرع. لن نكشف حالة الحساب هنا.',
            ),
          ],
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: _sending ? null : () => Navigator.of(context).pop(),
        child: const Text('إغلاق'),
      ),
      if (!_submitted)
        FilledButton(
          onPressed: _sending ? null : _send,
          child: _sending
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('إرسال الطلب'),
        ),
    ],
  );
}
