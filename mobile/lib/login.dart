import 'package:flutter/material.dart';

import 'dashboards/manager_dashboard.dart';
import 'dashboards/employee_dashboard.dart';
import 'session_context.dart';
import 'services/auth_service.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  bool obscurePassword = true;
  bool rememberMe = false;

  final TextEditingController usernameController = TextEditingController();

  final TextEditingController passwordController = TextEditingController();

  final AuthService _authService = AuthService();
  bool _isLoading = false;

  static const Color navy = Color(0xFF001226);
  static const Color gold = Color(0xFFFFB900);

  // Temporary demo login - Frontend testing only
  Future<void> _login() async {
    final username = usernameController.text.trim();
    final password = passwordController.text;

    if (username.isEmpty || password.isEmpty) {
      _showMessage('يرجى إدخال اسم المستخدم وكلمة المرور');
      return;
    }

    setState(() => _isLoading = true);

    try {
      final user = await _authService.login(
        username: username,
        password: password,
      );

      if (!mounted) return;

      final role = user['role']?.toString();
      final branchId = user['branch_id'].toString();

      if (role != 'manager' && role != 'employee') {
        await _authService.logout();
        throw Exception('دور المستخدم غير معروف');
      }

      FinExSession.clear();

      FinExSession.setVerifiedSession(
        user: user['username'].toString(),
        branch: branchId,
        branchLabel: 'فرع رقم $branchId',
        manager: role == 'manager',
      );

      final Widget destination = role == 'manager'
          ? const ManagerDashboard()
          : const EmployeeDashboard();

      Navigator.pushReplacement(
        context,
        MaterialPageRoute(builder: (_) => destination),
      );
    } catch (e) {
      if (!mounted) return;

      final message = e.toString().replaceFirst('Exception: ', '');
      _showMessage(message);
    } finally {
      if (mounted) {
        setState(() => _isLoading = false);
      }
    }
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context).hideCurrentSnackBar();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(message, textDirection: TextDirection.rtl),
        backgroundColor: Colors.red,
      ),
    );
  }

  @override
  void dispose() {
    usernameController.dispose();
    passwordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: navy,
      body: SafeArea(
        child: SingleChildScrollView(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 30),
            child: Column(
              children: [
                const SizedBox(height: 65),

                // FinEx logo placeholder
                const Icon(
                  Icons.currency_exchange_rounded,
                  color: gold,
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
                        style: TextStyle(color: gold),
                      ),
                    ],
                  ),
                ),

                const Text(
                  'Mobile App',
                  style: TextStyle(
                    color: Colors.white,
                    fontSize: 19,
                    letterSpacing: 2,
                  ),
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

                const SizedBox(height: 42),

                // Username
                _inputField(
                  hint: 'اسم المستخدم',
                  icon: Icons.person_outline,
                  controller: usernameController,
                ),

                const SizedBox(height: 12),

                // Password
                _inputField(
                  hint: 'كلمة المرور',
                  icon: Icons.lock_outline,
                  controller: passwordController,
                  password: true,
                ),

                const SizedBox(height: 17),

                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      children: [
                        Checkbox(
                          value: rememberMe,
                          activeColor: gold,
                          checkColor: navy,
                          side: const BorderSide(color: Colors.white),
                          onChanged: (value) {
                            setState(() {
                              rememberMe = value ?? false;
                            });
                          },
                        ),
                        const Text(
                          'تذكرني',
                          style: TextStyle(color: Colors.white),
                        ),
                      ],
                    ),
                    const Text(
                      'نسيت كلمة المرور؟',
                      style: TextStyle(
                        color: Colors.white,
                        decoration: TextDecoration.underline,
                        decorationColor: Colors.white,
                      ),
                    ),
                  ],
                ),

                const SizedBox(height: 15),

                // Temporary demo login button
                SizedBox(
                  width: double.infinity,
                  height: 52,
                  child: ElevatedButton(
                    onPressed: _isLoading ? null : _login,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: gold,
                      foregroundColor: Colors.black,
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(9),
                      ),
                    ),
                    child: _isLoading
                        ? const SizedBox(
                            width: 24,
                            height: 24,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.black,
                            ),
                          )
                        : const Text(
                            'تسجيل الدخول',
                            style: TextStyle(
                              fontSize: 17,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                  ),
                ),

                const SizedBox(height: 26),

                const Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      'إنشاء حساب',
                      style: TextStyle(
                        color: gold,
                        fontSize: 14,
                        fontWeight: FontWeight.bold,
                        decoration: TextDecoration.underline,
                        decorationColor: gold,
                      ),
                    ),
                    SizedBox(width: 8),
                    Text(
                      'ليس لديك حساب؟',
                      style: TextStyle(color: Colors.white, fontSize: 14),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _inputField({
    required String hint,
    required IconData icon,
    required TextEditingController controller,
    bool password = false,
  }) {
    return Container(
      height: 54,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(11),
        border: Border.all(color: const Color(0xFF405065)),
      ),
      child: Row(
        children: [
          const SizedBox(width: 16),

          Icon(icon, color: Colors.white70),

          const SizedBox(width: 12),

          Expanded(
            child: TextField(
              controller: controller,
              textDirection: TextDirection.rtl,
              textAlign: TextAlign.right,
              obscureText: password && obscurePassword,
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                hintText: hint,
                hintStyle: const TextStyle(color: Colors.white60, fontSize: 14),
                border: InputBorder.none,
                isDense: true,
              ),
              onSubmitted: (_) {
                if (password) {
                  _login();
                }
              },
            ),
          ),

          if (password)
            IconButton(
              onPressed: () {
                setState(() {
                  obscurePassword = !obscurePassword;
                });
              },
              icon: Icon(
                obscurePassword
                    ? Icons.visibility_off_outlined
                    : Icons.visibility_outlined,
                color: Colors.white70,
              ),
            ),

          if (!password) const SizedBox(width: 16),
        ],
      ),
    );
  }
}
