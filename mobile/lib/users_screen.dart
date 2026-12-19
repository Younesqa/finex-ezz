import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import 'services/branch_service.dart';
import 'services/user_service.dart';
import 'session_context.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);
const _defaultEmployeeTransferPermissions = {
  'can_issue_transfers',
  'can_payout_transfers',
};

class UsersScreen extends StatefulWidget {
  const UsersScreen({super.key, this.userService});

  final UserService? userService;

  @override
  State<UsersScreen> createState() => _UsersScreenState();
}

class _UsersScreenState extends State<UsersScreen> {
  final _form = GlobalKey<FormState>();
  final _search = TextEditingController();
  final _arabic = TextEditingController();
  final _english = TextEditingController();
  final _identity = TextEditingController();
  final _phone = TextEditingController();
  final _address = TextEditingController();
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _hourlyWage = TextEditingController();
  late final UserService _userService = widget.userService ?? UserService();

  final Map<String, bool> _permissions = {
    for (final permission in userPermissionLabels.keys)
      permission: _defaultEmployeeTransferPermissions.contains(permission),
  };
  Timer? _searchDebounce;
  XFile? _identityImage;
  EmployeeRecord? _editing;
  int? _branchIdFilter;
  int? _branchId;
  String _role = 'employee';
  bool _active = true;
  bool _showPassword = false;
  bool _loading = true;
  bool _saving = false;
  final Set<int> _updatingStatuses = {};
  String? _error;
  String? _branchError;

  bool get _canManageUsers => FinExSession.hasPermission('manage_users');
  bool get _canEditHourlyWage =>
      FinExSession.isManager && _editing?.username != FinExSession.username;

  @override
  void initState() {
    super.initState();
    _search.addListener(_scheduleSearch);
    _load();
  }

  @override
  void dispose() {
    _searchDebounce?.cancel();
    _search.dispose();
    _arabic.dispose();
    _english.dispose();
    _identity.dispose();
    _phone.dispose();
    _address.dispose();
    _username.dispose();
    _password.dispose();
    _hourlyWage.dispose();
    super.dispose();
  }

  void _scheduleSearch() {
    _searchDebounce?.cancel();
    _searchDebounce = Timer(
      const Duration(milliseconds: 350),
      () => unawaited(_loadUsers()),
    );
  }

  Future<void> _load() async {
    await _loadBranches();
    await _loadUsers();
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(
        force: true,
        includeInactive: FinExSession.isManager,
      );
    } catch (error) {
      if (mounted) setState(() => _branchError = _errorMessage(error));
    }
  }

  Future<void> _loadUsers() async {
    if (mounted) setState(() => _loading = true);
    try {
      await UserDirectory.refresh(
        branchId: _branchIdFilter,
        search: _search.text,
        service: _userService,
      );
      if (mounted) setState(() => _error = null);
    } catch (error) {
      if (mounted) setState(() => _error = _errorMessage(error));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String? _required(String? value, {required int maxLength}) {
    final trimmed = value?.trim() ?? '';
    if (trimmed.isEmpty) return 'هذا الحقل مطلوب';
    if (trimmed.length > maxLength) {
      return 'الحد الأقصى $maxLength حرفاً';
    }
    return null;
  }

  String? _validateField(TextEditingController controller, String? raw) {
    final value = raw?.trim() ?? '';
    if (controller == _arabic) {
      final requiredError = _required(value, maxLength: 150);
      if (requiredError != null) return requiredError;
      return RegExp(r'[\u0600-\u06ff]').hasMatch(value)
          ? null
          : 'أدخل الاسم باللغة العربية';
    }
    if (controller == _english) {
      return value.length > 150 ? 'الحد الأقصى 150 حرفاً' : null;
    }
    if (controller == _identity) {
      return RegExp(r'^[0-9]{9}$').hasMatch(value)
          ? null
          : 'رقم الهوية يجب أن يتكون من 9 أرقام إنجليزية';
    }
    if (controller == _phone) {
      return _required(value, maxLength: 20);
    }
    if (controller == _address) return _required(value, maxLength: 1000);
    if (controller == _username) {
      if (value.isEmpty) return 'هذا الحقل مطلوب';
      return RegExp(r'^[A-Za-z0-9._-]{3,100}$').hasMatch(value)
          ? null
          : 'اسم المستخدم: 3-100 أحرف إنجليزية أو أرقام أو . _ -';
    }
    if (controller == _password && _editing == null) {
      return value.length >= 12 ? null : 'كلمة المرور 12 خانة على الأقل';
    }
    if (controller == _hourlyWage) {
      if (!RegExp(r'^\d{1,10}(\.\d{1,2})?$').hasMatch(value)) {
        return 'أدخل أجراً صحيحاً حتى منزلتين عشريتين';
      }
      return double.parse(value) >= 0 ? null : 'الأجر لا يمكن أن يكون سالباً';
    }
    return null;
  }

  Widget _field(
    String label,
    TextEditingController controller, {
    int? maxLength,
    TextInputType? keyboardType,
    List<TextInputFormatter>? formatters,
    bool obscure = false,
    bool enabled = true,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextFormField(
        controller: controller,
        textAlign: TextAlign.right,
        keyboardType: keyboardType,
        inputFormatters: formatters,
        obscureText: obscure,
        enabled: enabled,
        maxLength: maxLength,
        validator: (value) => _validateField(controller, value),
        decoration: InputDecoration(
          labelText: label,
          filled: true,
          fillColor: Colors.white,
          border: const OutlineInputBorder(),
          suffixIcon: controller == _password
              ? IconButton(
                  icon: Icon(
                    _showPassword ? Icons.visibility_off : Icons.visibility,
                  ),
                  onPressed: () =>
                      setState(() => _showPassword = !_showPassword),
                )
              : null,
        ),
      ),
    );
  }

  Future<void> _pickIdentityImage(ImageSource source) async {
    try {
      final image = await ImagePicker().pickImage(
        source: source,
        imageQuality: 80,
        maxWidth: 1800,
      );
      if (image != null && mounted) setState(() => _identityImage = image);
    } on PlatformException {
      if (mounted) _showError('تعذر فتح الكاميرا أو الصور. تحقق من الأذونات.');
    } on MissingPluginException {
      if (mounted) _showError('خدمة الصور غير متاحة في هذا الإصدار.');
    }
  }

  Future<void> _selectIdentityImage() async {
    await showModalBottomSheet<void>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('تصوير الهوية'),
              onTap: () {
                Navigator.pop(context);
                _pickIdentityImage(ImageSource.camera);
              },
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('اختيار من المعرض'),
              onTap: () {
                Navigator.pop(context);
                _pickIdentityImage(ImageSource.gallery);
              },
            ),
          ],
        ),
      ),
    );
  }

  void _startEdit(EmployeeRecord employee) {
    setState(() {
      _editing = employee;
      _arabic.text = employee.fullNameArabic;
      _english.text = employee.fullNameEnglish ?? '';
      _identity.text = employee.identityNumber ?? '';
      _phone.text = employee.phone ?? '';
      _address.text = employee.address ?? '';
      _username.text = employee.username;
      _password.clear();
      _hourlyWage.text = employee.hourlyWageIls ?? '0.00';
      _branchId = employee.branchId;
      _role = employee.role;
      _active = employee.active;
      _identityImage = null;
      for (final key in _permissions.keys) {
        _permissions[key] = employee.permissions[key] ?? false;
      }
    });
  }

  void _clearForm() {
    _form.currentState?.reset();
    for (final controller in [
      _arabic,
      _english,
      _identity,
      _phone,
      _address,
      _username,
      _password,
      _hourlyWage,
    ]) {
      controller.clear();
    }
    setState(() {
      _editing = null;
      _identityImage = null;
      _branchId = null;
      _role = 'employee';
      _active = true;
      _showPassword = false;
      _setPermissionsForRole(_role);
    });
  }

  void _setRole(String? value) {
    if (value == null) return;
    setState(() {
      _role = value;
      _setPermissionsForRole(value);
    });
  }

  void _setPermissionsForRole(String role) {
    for (final key in _permissions.keys) {
      _permissions[key] =
          role == 'manager' ||
          (role == 'employee' &&
              _defaultEmployeeTransferPermissions.contains(key));
    }
  }

  Future<void> _save() async {
    if (_saving || !(_form.currentState?.validate() ?? false)) return;
    if (_branchId == null) {
      _showError('اختر فرعاً فعالاً للموظف.');
      return;
    }
    if (_editing == null && _identityImage == null) {
      _showError('إرفاق صورة الهوية إلزامي لإنشاء الموظف.');
      return;
    }

    final wasEditing = _editing != null;
    final previousRecord = _editing;
    setState(() => _saving = true);
    try {
      final imageBytes = _identityImage == null
          ? null
          : await _identityImage!.readAsBytes();
      final draft = EmployeeDraft(
        fullNameArabic: _arabic.text.trim(),
        fullNameEnglish: _english.text.trim().isEmpty
            ? null
            : _english.text.trim(),
        identityNumber: _identity.text.trim(),
        phone: _phone.text.trim(),
        address: _address.text.trim(),
        branchId: _branchId!,
        role: _role,
        active: _active,
        username: _username.text.trim(),
        initialPassword: _editing == null ? _password.text : null,
        hourlyWageIls: _hourlyWage.text.trim(),
        idImage: imageBytes,
        permissions: Map<String, bool>.from(_permissions),
      );

      if (_editing == null) {
        await _userService.createUser(draft);
      } else {
        final updated = await _userService.updateUser(_editing!.id, draft);
        if (previousRecord!.active != _active) {
          await _userService.setUserActive(updated.id, _active);
        }
        if (updated.role == 'employee' && FinExSession.isManager) {
          await _userService.updatePermissions(
            updated.id,
            Map<String, bool>.from(_permissions),
          );
        }
        if (_canEditHourlyWage) {
          await _userService.updateHourlyWage(
            updated.id,
            _hourlyWage.text.trim(),
          );
        }
      }
      if (!mounted) return;
      _clearForm();
      await _loadUsers();
      if (mounted) {
        _showSuccess(
          wasEditing
              ? 'تم تحديث بيانات الموظف.'
              : 'تم إنشاء الحساب وحفظ بيانات الموظف.',
        );
      }
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _setActive(EmployeeRecord employee, bool active) async {
    if (employee.username == FinExSession.username && !active) {
      _showError('لا يمكن تعطيل الحساب المستخدم حالياً.');
      return;
    }
    setState(() => _updatingStatuses.add(employee.id));
    try {
      await _userService.setUserActive(employee.id, active);
      await _loadUsers();
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    } finally {
      if (mounted) {
        setState(() => _updatingStatuses.remove(employee.id));
      }
    }
  }

  Future<void> _resetPassword(EmployeeRecord employee) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('إعادة تعيين كلمة المرور'),
        content: Text('سيتم إنهاء جلسات ${employee.fullNameArabic}. متابعة؟'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('إلغاء'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('إعادة التعيين'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      final temporaryPassword = await _userService.resetPassword(employee.id);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('كلمة المرور المؤقتة'),
          content: SelectableText(
            '$temporaryPassword\n\nسيُطلب من الموظف تغييرها عند تسجيل الدخول.',
            textDirection: TextDirection.ltr,
          ),
          actions: [
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: temporaryPassword));
                if (context.mounted) Navigator.pop(context);
              },
              child: const Text('نسخ وإغلاق'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('إغلاق'),
            ),
          ],
        ),
      );
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    }
  }

  Future<void> _showDetails(EmployeeRecord employee) async {
    await showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(employee.fullNameArabic),
        content: SizedBox(
          width: 420,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _detail('رقم الموظف', '${employee.employeeNumber}'),
                _detail('اسم المستخدم', employee.username),
                _detail('رقم الهوية', employee.identityNumber ?? 'غير مسجل'),
                _detail('الهاتف', employee.phone ?? 'غير مسجل'),
                _detail('العنوان', employee.address ?? 'غير مسجل'),
                _detail('الفرع', '${employee.branchId}'),
                _detail('الدور', employee.role == 'manager' ? 'مدير' : 'موظف'),
                _detail(
                  'أجر الساعة',
                  '${employee.hourlyWageIls ?? '0.00'} ILS',
                ),
                _detail(
                  'تاريخ الإنشاء',
                  employee.createdAt?.toLocal().toString() ?? 'غير متاح',
                ),
                const SizedBox(height: 8),
                if (employee.hasIdImage && FinExSession.isManager)
                  OutlinedButton.icon(
                    onPressed: () => _viewIdentityImage(employee),
                    icon: const Icon(Icons.badge_outlined),
                    label: const Text('عرض صورة الهوية'),
                  ),
                TextButton.icon(
                  onPressed: () => _viewHistory(employee),
                  icon: const Icon(Icons.history),
                  label: const Text('سجل الفرع والأجور'),
                ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('إغلاق'),
          ),
        ],
      ),
    );
  }

  Widget _detail(String label, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Text('$label: $value', textDirection: TextDirection.rtl),
  );

  Future<void> _viewIdentityImage(EmployeeRecord employee) async {
    try {
      final bytes = await _userService.getIdentityImage(employee.id);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => Dialog(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Image.memory(bytes, fit: BoxFit.contain),
          ),
        ),
      );
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    }
  }

  Future<void> _viewHistory(EmployeeRecord employee) async {
    try {
      final branches = await _userService.getBranchHistory(employee.id);
      final wages = await _userService.getWageHistory(employee.id);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('سجل الفرع والأجور'),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text(
                    'تغييرات الفرع',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                  for (final item in branches)
                    Text(
                      '${item['old_branch_id'] ?? '—'} ← ${item['new_branch_id']}'
                      ' | ${item['effective_at']}',
                      textDirection: TextDirection.rtl,
                    ),
                  const SizedBox(height: 12),
                  const Text(
                    'تغييرات الأجر (ILS)',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                  for (final item in wages)
                    Text(
                      '${item['old_wage_ils'] ?? '—'} ← ${item['new_wage_ils']}'
                      ' | ${item['effective_at']}',
                      textDirection: TextDirection.rtl,
                    ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('إغلاق'),
            ),
          ],
        ),
      );
    } catch (error) {
      if (mounted) _showError(_errorMessage(error));
    }
  }

  String _errorMessage(Object error) =>
      error.toString().replaceFirst('Exception: ', '').trim();

  void _showError(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(message, textDirection: TextDirection.rtl),
          backgroundColor: Colors.redAccent,
        ),
      );
  }

  void _showSuccess(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message, textDirection: TextDirection.rtl)),
    );
  }

  Widget _branchDropdown(List<BranchRecord> branches) {
    final active = branches.where((branch) => branch.active).toList();
    final editingBranchIsInactive =
        _editing != null &&
        !active.any((branch) => branch.id == _editing!.branchId);
    final choices = [
      ...active,
      if (editingBranchIsInactive)
        ...branches.where((branch) => branch.id == _editing!.branchId),
    ];
    return DropdownButtonFormField<int>(
      initialValue: choices.any((branch) => branch.id == _branchId)
          ? _branchId
          : null,
      decoration: const InputDecoration(
        labelText: 'الفرع *',
        border: OutlineInputBorder(),
      ),
      items: choices
          .map(
            (branch) => DropdownMenuItem<int>(
              value: branch.id,
              enabled: branch.active,
              child: Text(
                '${branch.id} — ${branch.name}${branch.active ? '' : ' (غير نشط)'}',
              ),
            ),
          )
          .toList(),
      onChanged: _saving ? null : (value) => setState(() => _branchId = value),
      validator: (value) =>
          value == null ? 'اختر فرعاً فعالاً من الخادم' : null,
    );
  }

  Widget _permissionList() {
    final canEdit = FinExSession.isManager && _role == 'employee';
    return ExpansionTile(
      title: const Text('الصلاحيات الإضافية'),
      subtitle: Text(
        _role == 'manager'
            ? 'المدير يملك جميع الصلاحيات'
            : 'تُمنح الصلاحيات للموظف حسب التفويض',
        textDirection: TextDirection.rtl,
      ),
      children: [
        for (final entry in userPermissionLabels.entries)
          CheckboxListTile(
            title: Text(entry.value, textAlign: TextAlign.right),
            value: _role == 'manager' || (_permissions[entry.key] ?? false),
            onChanged: canEdit
                ? (value) =>
                      setState(() => _permissions[entry.key] = value ?? false)
                : null,
            controlAffinity: ListTileControlAffinity.leading,
          ),
      ],
    );
  }

  Widget _employeeForm(List<BranchRecord> branches) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                _editing == null ? 'إضافة موظف جديد' : 'تعديل بيانات الموظف',
                textAlign: TextAlign.right,
                style: const TextStyle(
                  fontSize: 19,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 12),
              _field('الاسم الكامل بالعربي *', _arabic, maxLength: 150),
              _field(
                'الاسم الكامل بالإنجليزي (اختياري)',
                _english,
                maxLength: 150,
              ),
              _field(
                'رقم الهوية الفلسطينية (9 أرقام إنجليزية) *',
                _identity,
                keyboardType: TextInputType.number,
                formatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[0-9]')),
                  LengthLimitingTextInputFormatter(9),
                ],
              ),
              OutlinedButton.icon(
                onPressed: _saving ? null : _selectIdentityImage,
                icon: const Icon(Icons.add_a_photo_outlined),
                label: Text(
                  _identityImage != null
                      ? 'الصورة المختارة: ${_identityImage!.name}'
                      : _editing?.hasIdImage == true
                      ? 'تغيير صورة الهوية (اختياري)'
                      : 'إرفاق صورة الهوية *',
                ),
              ),
              const SizedBox(height: 12),
              _field(
                'رقم الجوال *',
                _phone,
                maxLength: 20,
                keyboardType: TextInputType.phone,
              ),
              _field('مكان السكن والعنوان *', _address, maxLength: 1000),
              _branchDropdown(branches),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: _role,
                decoration: const InputDecoration(
                  labelText: 'الدور الوظيفي',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(value: 'employee', child: Text('موظف')),
                  DropdownMenuItem(value: 'manager', child: Text('مدير')),
                ],
                onChanged: _saving || !FinExSession.isManager ? null : _setRole,
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('الحساب نشط'),
                value: _active,
                onChanged: _saving
                    ? null
                    : (value) => setState(() => _active = value),
              ),
              _field(
                'اسم المستخدم (إنجليزي) *',
                _username,
                maxLength: 100,
                formatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9._-]')),
                ],
              ),
              if (_editing == null)
                _field(
                  'كلمة المرور الأولية (12 خانة على الأقل) *',
                  _password,
                  maxLength: 128,
                  obscure: !_showPassword,
                )
              else if (FinExSession.isManager)
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton.icon(
                    onPressed: () => _resetPassword(_editing!),
                    icon: const Icon(Icons.password),
                    label: const Text('إعادة تعيين كلمة المرور'),
                  ),
                ),
              _field(
                'أجر الساعة بالشيكل (ILS) *',
                _hourlyWage,
                enabled: _editing == null || _canEditHourlyWage,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                formatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
                ],
              ),
              _permissionList(),
              const SizedBox(height: 12),
              ElevatedButton.icon(
                onPressed: _saving ? null : _save,
                icon: _saving
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Icon(
                        _editing == null ? Icons.person_add_alt_1 : Icons.save,
                      ),
                label: Text(
                  _editing == null ? 'إنشاء حساب الموظف' : 'حفظ التعديلات',
                ),
                style: ElevatedButton.styleFrom(
                  backgroundColor: _gold,
                  foregroundColor: _navy,
                  minimumSize: const Size.fromHeight(50),
                ),
              ),
              if (_editing != null)
                TextButton(
                  onPressed: _saving ? null : _clearForm,
                  child: const Text('إلغاء التعديل'),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _employeeCard(EmployeeRecord employee) {
    final updating = _updatingStatuses.contains(employee.id);
    final branch = BranchDirectory.records.value
        .where((item) => item.id == employee.branchId)
        .toList();
    final branchName = branch.isEmpty
        ? 'الفرع ${employee.branchId}'
        : branch.first.name;
    return Card(
      child: ListTile(
        title: Text(
          '${employee.employeeNumber} — ${employee.fullNameArabic}',
          textAlign: TextAlign.right,
        ),
        subtitle: Text(
          [
            employee.username,
            '$branchName'
                ' | ${employee.role == 'manager' ? 'مدير' : 'موظف'}',
            'أجر الساعة: ${employee.hourlyWageIls ?? '—'} ILS',
            'الحالة: ${employee.active ? 'نشط' : 'غير نشط'}',
          ].join('\n'),
          textAlign: TextAlign.right,
        ),
        isThreeLine: true,
        leading: updating
            ? const SizedBox(
                width: 24,
                height: 24,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : Switch(
                value: employee.active,
                onChanged: employee.username == FinExSession.username
                    ? null
                    : (value) => _setActive(employee, value),
              ),
        trailing: PopupMenuButton<String>(
          onSelected: (action) {
            if (action == 'details') _showDetails(employee);
            if (action == 'edit') _startEdit(employee);
            if (action == 'reset') _resetPassword(employee);
          },
          itemBuilder: (context) => [
            const PopupMenuItem(value: 'details', child: Text('التفاصيل')),
            const PopupMenuItem(value: 'edit', child: Text('تعديل')),
            if (FinExSession.isManager && employee.role != 'manager')
              const PopupMenuItem(
                value: 'reset',
                child: Text('إعادة تعيين كلمة المرور'),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!_canManageUsers) {
      return const Scaffold(
        body: Center(child: Text('ليست لديك صلاحية إدارة المستخدمين')),
      );
    }

    final branches = BranchDirectory.records.value;
    final users = UserDirectory.records.value;
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('المستخدمون والموظفون'),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            color: const Color(0xFFEAF2FF),
            child: const Padding(
              padding: EdgeInsets.all(12),
              child: Text(
                'رقم الموظف ينشئه الخادم، وكلمات المرور تحفظ مجزأة. '
                'صور الهويات محفوظة في تخزين خاص ولا تُعرض إلا للمدير أو صاحبها.',
                textAlign: TextAlign.right,
              ),
            ),
          ),
          const SizedBox(height: 12),
          _employeeForm(branches),
          const SizedBox(height: 18),
          TextField(
            controller: _search,
            textAlign: TextAlign.right,
            decoration: InputDecoration(
              labelText: 'بحث بالاسم أو الرقم أو Username أو الفرع',
              prefixIcon: const Icon(Icons.search),
              suffixIcon: IconButton(
                onPressed: () => _search.clear(),
                icon: const Icon(Icons.clear),
              ),
              border: const OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 10),
          DropdownButtonFormField<int?>(
            initialValue: _branchIdFilter,
            decoration: const InputDecoration(
              labelText: 'تصفية حسب الفرع',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<int?>(
                value: null,
                child: Text('كل الفروع'),
              ),
              ...branches.map(
                (branch) => DropdownMenuItem<int?>(
                  value: branch.id,
                  child: Text('${branch.id} — ${branch.name}'),
                ),
              ),
            ],
            onChanged: (value) {
              setState(() => _branchIdFilter = value);
              _loadUsers();
            },
          ),
          const SizedBox(height: 14),
          if (_error != null)
            Card(
              child: ListTile(
                title: Text(_error!, textDirection: TextDirection.rtl),
                trailing: IconButton(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            ),
          if (_branchError != null)
            Card(
              child: ListTile(
                title: Text(_branchError!, textDirection: TextDirection.rtl),
                trailing: IconButton(
                  onPressed: _loadBranches,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            ),
          if (_loading) const LinearProgressIndicator(),
          if (!_loading && users.isEmpty)
            const Padding(
              padding: EdgeInsets.all(16),
              child: Text(
                'لا يوجد مستخدمون مطابقون.',
                textAlign: TextAlign.center,
              ),
            ),
          ...users.map(_employeeCard),
        ],
      ),
    );
  }
}
