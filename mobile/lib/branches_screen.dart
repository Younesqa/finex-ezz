import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'phone_number_field.dart';
import 'services/branch_service.dart';
import 'session_context.dart';
import 'services/api_errors.dart';

class BranchesScreen extends StatefulWidget {
  const BranchesScreen({super.key, this.branchService});

  final BranchService? branchService;

  @override
  State<BranchesScreen> createState() => _BranchesScreenState();
}

class _BranchesScreenState extends State<BranchesScreen> {
  var _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _location = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  late final BranchService _branchService =
      widget.branchService ?? BranchService();

  bool _loading = true;
  bool _saving = false;
  bool _newBranchActive = true;
  String? _loadError;
  int? _editingBranchId;
  final Set<int> _updatingStatuses = {};

  @override
  void initState() {
    super.initState();
    _loadBranches();
  }

  @override
  void dispose() {
    _name.dispose();
    _location.dispose();
    _phone.dispose();
    _email.dispose();
    super.dispose();
  }

  Future<void> _loadBranches() async {
    if (mounted) {
      setState(() {
        _loading = true;
        _loadError = null;
      });
    }
    try {
      await BranchDirectory.refresh(
        force: true,
        includeInactive: true,
        service: _branchService,
      );
    } catch (error) {
      if (mounted) setState(() => _loadError = errorMessage(error));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String? _required(String? value) =>
      value == null || value.trim().isEmpty ? 'هذا الحقل مطلوب' : null;

  String? _emailValidator(String? value) {
    if (value == null || value.trim().isEmpty) return null;
    return RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(value.trim())
        ? null
        : 'البريد الإلكتروني غير صحيح';
  }

  void _startEdit(BranchRecord branch) {
    setState(() {
      _editingBranchId = branch.id;
      _name.text = branch.name;
      _location.text = branch.location ?? '';
      _phone.text = branch.phone ?? '';
      _email.text = branch.email ?? '';
      _newBranchActive = branch.active;
    });
  }

  void _clearForm() {
    _name.clear();
    _location.clear();
    _phone.clear();
    _email.clear();
    // New fields instead of Form.reset(), which would leave each field holding
    // the text it was last built with and validating that instead of ''.
    setState(() {
      _form = GlobalKey<FormState>();
      _editingBranchId = null;
      _newBranchActive = true;
    });
  }

  Future<void> _saveBranch() async {
    if (_saving || !(_form.currentState?.validate() ?? false)) return;
    final wasEditing = _editingBranchId != null;
    setState(() => _saving = true);
    try {
      if (_editingBranchId == null) {
        await _branchService.createBranch(
          name: _name.text.trim(),
          location: _location.text.trim(),
          phone: _phone.text.trim(),
          email: _email.text.trim(),
          active: _newBranchActive,
        );
      } else {
        await _branchService.updateBranch(
          _editingBranchId!,
          name: _name.text.trim(),
          location: _location.text.trim(),
          phone: _phone.text.trim(),
          email: _email.text.trim(),
        );
      }
      if (!mounted) return;
      _clearForm();
      await _loadBranches();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            wasEditing
                ? 'تم تحديث بيانات الفرع.'
                : 'تم حفظ الفرع في قاعدة البيانات.',
          ),
        ),
      );
    } catch (error) {
      if (mounted) _showError(error);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _setActive(BranchRecord branch, bool active) async {
    setState(() => _updatingStatuses.add(branch.id));
    try {
      await _branchService.setBranchActive(branch.id, active);
      await _loadBranches();
    } catch (error) {
      if (mounted) _showError(error);
    } finally {
      if (mounted) {
        setState(() => _updatingStatuses.remove(branch.id));
      }
    }
  }

  void _showError(Object error) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(errorMessage(error), textDirection: TextDirection.rtl),
          backgroundColor: context.colors.dangerFill,
        ),
      );
  }

  Widget _textField(
    TextEditingController controller,
    String label, {
    bool required = true,
    TextInputType? keyboardType,
    int? maxLength,
    String? Function(String?)? validator,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextFormField(
        controller: controller,
        textAlign: TextAlign.right,
        keyboardType: keyboardType,
        maxLength: maxLength,
        validator: validator ?? (required ? _required : null),
        decoration: InputDecoration(
          labelText: label,
          filled: true,
          fillColor: context.colors.field,
          border: const OutlineInputBorder(),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.hasPermission('manage_branches')) {
      return const Scaffold(body: Center(child: Text('هذه الشاشة للمدير فقط')));
    }

    final branches = BranchDirectory.records.value;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('إدارة الفروع'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'تحديث الفروع',
            onPressed: _loading ? null : _loadBranches,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const SizedBox(height: 12),
          Text(
            _editingBranchId == null ? 'إضافة فرع جديد' : 'تعديل الفرع',
            textAlign: TextAlign.right,
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 12),
          Form(
            key: _form,
            child: Column(
              children: [
                _textField(_name, 'اسم الفرع *', maxLength: 100),
                _textField(_location, 'الموقع / العنوان *', maxLength: 255),
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: PhoneNumberField(
                    controller: _phone,
                    allowLandline: true,
                    textAlign: TextAlign.right,
                    decoration: InputDecoration(
                      labelText: 'رقم هاتف الفرع (محمول أو أرضي) *',
                      filled: true,
                      fillColor: context.colors.field,
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                _textField(
                  _email,
                  'البريد الإلكتروني',
                  required: false,
                  keyboardType: TextInputType.emailAddress,
                  maxLength: 254,
                  validator: _emailValidator,
                ),
                if (_editingBranchId == null)
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('الفرع نشط'),
                    value: _newBranchActive,
                    onChanged: _saving
                        ? null
                        : (value) => setState(() => _newBranchActive = value),
                  ),
              ],
            ),
          ),
          ElevatedButton.icon(
            onPressed: _saving ? null : _saveBranch,
            icon: _saving
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : Icon(
                    _editingBranchId == null
                        ? Icons.add_business
                        : Icons.save_outlined,
                  ),
            label: Text(
              _editingBranchId == null ? 'إضافة الفرع' : 'حفظ التعديلات',
            ),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.gold,
              foregroundColor: AppColors.onGold,
              minimumSize: const Size.fromHeight(50),
            ),
          ),
          if (_editingBranchId != null)
            TextButton(
              onPressed: _saving ? null : _clearForm,
              child: const Text('إلغاء التعديل'),
            ),
          const SizedBox(height: 20),
          const Text(
            'الفروع',
            textAlign: TextAlign.right,
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
          ),
          if (_loading)
            const Padding(
              padding: EdgeInsets.all(24),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (_loadError != null)
            Card(
              child: ListTile(
                title: Text(_loadError!, textDirection: TextDirection.rtl),
                trailing: IconButton(
                  onPressed: _loadBranches,
                  icon: const Icon(Icons.refresh),
                ),
              ),
            )
          else if (branches.isEmpty)
            const Padding(
              padding: EdgeInsets.all(16),
              child: Text('لا توجد فروع مسجلة.', textAlign: TextAlign.center),
            )
          else
            ...branches.map(_branchCard),
        ],
      ),
    );
  }

  Widget _branchCard(BranchRecord branch) {
    final updating = _updatingStatuses.contains(branch.id);
    final createdAt = branch.createdAt?.toLocal().toString().split('.').first;
    return Card(
      child: ListTile(
        title: Text(
          '${branch.id} — ${branch.name}',
          textAlign: TextAlign.right,
        ),
        subtitle: Text(
          [
            branch.location ?? 'الموقع غير مسجل',
            branch.phone ?? 'الهاتف غير مسجل',
            if (branch.email != null && branch.email!.isNotEmpty) branch.email!,
            'الحالة: ${branch.active ? 'نشط' : 'غير نشط'}',
            if (createdAt != null) 'تاريخ الإنشاء: $createdAt',
            if (branch.createdByName != null)
              'أُنشئ بواسطة: ${branch.createdByName}',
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
                value: branch.active,
                onChanged: (value) => _setActive(branch, value),
              ),
        trailing: IconButton(
          tooltip: 'تعديل',
          onPressed: () => _startEdit(branch),
          icon: const Icon(Icons.edit_outlined),
        ),
      ),
    );
  }
}
