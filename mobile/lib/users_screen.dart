import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import 'app_theme.dart';
import 'document_extraction.dart';
import 'employee_transfers_screen.dart';
import 'phone_number_field.dart';
import 'services/branch_service.dart';
import 'services/employee_transfer_service.dart';
import 'services/user_service.dart';
import 'session_context.dart';
import 'services/api_errors.dart';

const _defaultEmployeeTransferPermissions = {
  'can_issue_transfers',
  'can_payout_transfers',
};

class UsersScreen extends StatefulWidget {
  const UsersScreen({super.key, this.userService, this.transferService});

  final UserService? userService;
  final EmployeeTransferService? transferService;

  @override
  State<UsersScreen> createState() => _UsersScreenState();
}

class _UsersScreenState extends State<UsersScreen> {
  var _form = GlobalKey<FormState>();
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

  /// What the chosen role has without the user's own ticks. Only differences
  /// from it are sent, so ticks of another role can never be.
  late Map<String, bool> _basePermissions = Map.of(_permissions);
  Timer? _searchDebounce;
  XFile? _identityImage;
  EmployeeRecord? _editing;

  /// The form takes the place of the list while an employee is added or edited.
  bool _formOpen = false;
  int? _branchIdFilter;
  int? _branchId;
  String _role = 'employee';
  bool _active = true;
  bool _showPassword = false;
  bool _loading = true;
  bool _saving = false;
  bool _extracting = false;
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
      if (mounted) setState(() => _branchError = errorMessage(error));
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
      if (mounted) setState(() => _error = errorMessage(error));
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
          fillColor: context.colors.field,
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

  /// Fills the form for review only; the record is saved by [_save] alone.
  Future<void> _extractDocument() async {
    final image = _identityImage;
    if (image == null) {
      _showError('أرفق صورة الهوية أولاً.');
      return;
    }
    if (!await confirmDocumentExtraction(context) || !mounted) return;
    setState(() => _extracting = true);
    try {
      final extracted = await _userService.extractDocument(
        await image.readAsBytes(),
      );
      // The form was cleared or moved to another employee meanwhile.
      if (!mounted || !identical(image, _identityImage)) return;
      final fields = {
        _arabic: extracted.fullNameArabic,
        _english: extracted.fullNameEnglish,
        _identity: extracted.documentNumber,
        // The document has the city only, so a typed address is kept.
        if (_address.text.trim().isEmpty) _address: extracted.city,
      };
      if (fields.values.every((value) => value == null)) {
        _showError(
          'لم تُقرأ بيانات واضحة من الوثيقة. أعد التصوير أو أدخل البيانات يدوياً.',
        );
        return;
      }
      setState(() {
        for (final MapEntry(key: controller, :value) in fields.entries) {
          if (value != null) controller.text = value;
        }
      });
      _showSuccess(
        'تم ملء الحقول المتاحة؛ راجع الاسم ورقم الهوية والعنوان قبل الحفظ.',
      );
    } catch (error) {
      if (mounted) {
        _showError(
          '${errorMessage(error)}\nيمكنك إدخال البيانات يدوياً ومتابعة الإنشاء.',
        );
      }
    } finally {
      if (mounted) setState(() => _extracting = false);
    }
  }

  void _startEdit(EmployeeRecord employee) {
    // A running save still reads the form.
    if (_saving) return;
    setState(() {
      _formOpen = true;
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
      _setPermissionsForRole(_role);
    });
  }

  void _openNewForm() {
    _clearForm();
    setState(() => _formOpen = true);
  }

  /// Empties the form and goes back to the list.
  void _clearForm() {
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
    // New fields instead of Form.reset(), which would leave each field holding
    // the text it was last built with and validating that instead of ''.
    setState(() {
      _form = GlobalKey<FormState>();
      _formOpen = false;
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
    final editing = _editing;
    _basePermissions = {
      for (final key in _permissions.keys)
        key: editing != null && editing.role == role
            ? editing.permissions[key] ?? false
            : role == 'manager' ||
                  _defaultEmployeeTransferPermissions.contains(key),
    };
    _permissions.addAll(_basePermissions);
  }

  Map<String, bool> get _changedPermissions => {
    for (final MapEntry(:key, :value) in _permissions.entries)
      if (value != _basePermissions[key]) key: value,
  };

  /// Makes the server's answer the state that is edited from here on. Choices
  /// not saved yet stay in the form, so that saving again sends only them.
  void _acceptSaved(EmployeeRecord saved) {
    UserDirectory.replace(saved);
    if (!mounted) return;
    setState(() {
      final unsaved = _changedPermissions;
      _editing = saved;
      _role = saved.role;
      _setPermissionsForRole(_role);
      _permissions.addAll(unsaved);
    });
  }

  /// Every step that succeeds is accepted at once; the first failure stops.
  Future<void> _saveChanges(EmployeeDraft draft) async {
    final id = _editing!.id;
    final statusChanged = _editing!.active != draft.active;
    final permissions = draft.permissions;
    final wage = _canEditHourlyWage ? draft.hourlyWageIls : null;
    _acceptSaved(await _userService.updateUser(id, draft));
    var step = '';
    try {
      if (statusChanged) {
        step = 'حالة الحساب';
        _acceptSaved(await _userService.setUserActive(id, draft.active));
      }
      if (permissions.isNotEmpty) {
        step = 'الصلاحيات';
        _acceptSaved(await _userService.updatePermissions(id, permissions));
      }
      if (wage != null) {
        step = 'أجر الساعة';
        _acceptSaved(await _userService.updateHourlyWage(id, wage));
      }
    } catch (error) {
      throw Exception(
        'حُفظ جزء من التعديلات فقط، وتعذر حفظ $step: ${errorMessage(error)}',
      );
    }
  }

  Future<void> _save() async {
    if (_saving || _extracting) return;
    if (!(_form.currentState?.validate() ?? false)) return;
    if (_branchId == null) {
      _showError('اختر فرعاً فعالاً للموظف.');
      return;
    }
    if (_editing == null && _identityImage == null) {
      _showError('إرفاق صورة الهوية إلزامي لإنشاء الموظف.');
      return;
    }

    final wasEditing = _editing != null;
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
        role: _role == _editing?.role ? null : _role,
        active: _active,
        username: _username.text.trim(),
        initialPassword: _editing == null ? _password.text : null,
        hourlyWageIls: _hourlyWage.text.trim(),
        idImage: imageBytes,
        permissions: wasEditing ? _changedPermissions : Map.of(_permissions),
      );

      if (wasEditing) {
        await _saveChanges(draft);
      } else {
        await _userService.createUser(draft);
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
      if (mounted) _showError(errorMessage(error));
      // The server may have done more than its answer says.
      if (wasEditing && mounted) await _loadUsers();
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
      if (mounted) _showError(errorMessage(error));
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
      if (mounted) _showError(errorMessage(error));
    }
  }

  Future<void> _requestTransfer(EmployeeRecord employee) async {
    final sent = await requestEmployeeTransfer(
      context,
      employee: employee,
      service: widget.transferService ?? EmployeeTransferService(),
    );
    if (sent == null || !mounted) return;
    showTransferSent(context, sent);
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
      if (mounted) _showError(errorMessage(error));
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
      if (mounted) _showError(errorMessage(error));
    }
  }

  void _showError(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(message, textDirection: TextDirection.rtl),
          backgroundColor: context.colors.dangerFill,
        ),
      );
  }

  void _showSuccess(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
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
    final canEdit = FinExSession.isManager && _role == 'employee' && !_saving;
    final demoting = _editing?.role == 'manager' && _role == 'employee';
    return ExpansionTile(
      title: const Text('الصلاحيات الإضافية'),
      subtitle: Text(
        _role == 'manager'
            ? 'المدير يملك جميع الصلاحيات'
            : demoting
            ? 'تُزال صلاحيات المدير عند الحفظ، وتبقى صلاحيتا الحوالات '
                  'كما هي مسجلة في الخادم'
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
                onPressed: _saving || _extracting ? null : _selectIdentityImage,
                icon: const Icon(Icons.add_a_photo_outlined),
                label: Text(
                  _identityImage != null
                      ? 'الصورة المختارة: ${_identityImage!.name}'
                      : _editing?.hasIdImage == true
                      ? 'تغيير صورة الهوية (اختياري)'
                      : 'تصوير / إرفاق صورة الهوية *',
                ),
              ),
              if (_editing == null) ...[
                if (_identityImage != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    child: Image.file(
                      File(_identityImage!.path),
                      height: 190,
                      fit: BoxFit.contain,
                    ),
                  ),
                DocumentExtractionButton(
                  extracting: _extracting,
                  onPressed: _saving ? null : _extractDocument,
                ),
              ],
              const SizedBox(height: 12),
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: PhoneNumberField(
                  controller: _phone,
                  textAlign: TextAlign.right,
                  decoration: InputDecoration(
                    labelText: 'رقم الجوال *',
                    filled: true,
                    fillColor: context.colors.field,
                    border: OutlineInputBorder(),
                  ),
                ),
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
                onPressed: _saving || _extracting ? null : _save,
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
                  backgroundColor: AppColors.gold,
                  foregroundColor: AppColors.onGold,
                  minimumSize: const Size.fromHeight(50),
                ),
              ),
              TextButton(
                onPressed: _saving ? null : _clearForm,
                child: Text(
                  _editing == null ? 'العودة إلى القائمة' : 'إلغاء التعديل',
                ),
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
            if (action == 'transfer') _requestTransfer(employee);
          },
          itemBuilder: (context) => [
            const PopupMenuItem(value: 'details', child: Text('التفاصيل')),
            const PopupMenuItem(value: 'edit', child: Text('تعديل')),
            if (FinExSession.isManager && employee.role != 'manager')
              const PopupMenuItem(
                value: 'reset',
                child: Text('إعادة تعيين كلمة المرور'),
              ),
            if (FinExSession.isManager &&
                employee.role != 'manager' &&
                employee.active &&
                FinExSession.branchId == '${employee.branchId}')
              const PopupMenuItem(
                value: 'transfer',
                child: Text('طلب نقل إلى فرع آخر'),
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
    return PopScope(
      canPop: !_formOpen,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop && !_saving) _clearForm();
      },
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: const Text('المستخدمون والموظفون'),
          centerTitle: true,
          backgroundColor: context.colors.bar,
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
          // Each starts at its top.
          key: ValueKey(_formOpen),
          padding: const EdgeInsets.all(16),
          children: [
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
            if (_formOpen) ...[
              Card(
                color: context.colors.infoSurface,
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
            ] else ...[
              ElevatedButton.icon(
                onPressed: _openNewForm,
                icon: const Icon(Icons.person_add_alt_1),
                label: const Text('إضافة موظف'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.gold,
                  foregroundColor: AppColors.onGold,
                  minimumSize: const Size.fromHeight(50),
                ),
              ),
              const SizedBox(height: 14),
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
          ],
        ),
      ),
    );
  }
}
