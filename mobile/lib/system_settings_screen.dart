import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'phone_number_field.dart';
import 'services/exchange_service.dart' show parseDecimal;
import 'services/system_settings_service.dart';
import 'session_context.dart';
import 'transfer_fees_screen.dart';

/// The settings of the company. They apply to all branches; the fee of the
/// transfers is set for each branch on its own screen.
class SystemSettingsScreen extends StatefulWidget {
  const SystemSettingsScreen({super.key, this.service});

  final SystemSettingsService? service;

  @override
  State<SystemSettingsScreen> createState() => _SystemSettingsScreenState();
}

class _SystemSettingsScreenState extends State<SystemSettingsScreen> {
  static const _maxLogoBytes = 300 * 1024;

  late final SystemSettingsService _service =
      widget.service ?? SystemSettingsService();
  final _form = GlobalKey<FormState>();

  /// By the name of the setting on the server.
  final _texts = {
    for (final key in const [
      'company_name_ar',
      'company_name_en',
      'company_phone',
      'company_address',
      'company_email',
      'receipt_footer',
      'transfer_max_usd',
      'transfer_approval_threshold_usd',
      'exchange_approval_threshold_usd',
      'customer_identification_threshold_usd',
    ])
      key: TextEditingController(),
  };

  SystemSettings? _saved;
  String? _error;
  bool _busy = false;
  Uint8List? _logo;
  bool _showLogo = true;
  bool _showAddress = true;
  String _paper = 'A4';

  bool get _allowed => FinExSession.hasPermission('manage_system_settings');

  @override
  void initState() {
    super.initState();
    if (_allowed) _load();
  }

  @override
  void dispose() {
    for (final controller in _texts.values) {
      controller.dispose();
    }
    super.dispose();
  }

  Map<String, String?> _savedTexts(SystemSettings settings) => {
    'company_name_ar': settings.receipt.nameAr,
    'company_name_en': settings.receipt.nameEn,
    'company_phone': settings.receipt.phone,
    'company_address': settings.receipt.address,
    'company_email': settings.receipt.email,
    'receipt_footer': settings.receipt.footer,
    'transfer_max_usd': settings.transferMax,
    'transfer_approval_threshold_usd': settings.transferApproval,
    'exchange_approval_threshold_usd': settings.exchangeApproval,
    'customer_identification_threshold_usd': settings.customerIdentification,
  };

  void _show(SystemSettings settings) {
    _saved = settings;
    for (final entry in _savedTexts(settings).entries) {
      _texts[entry.key]!.text = entry.value ?? '';
    }
    _logo = settings.receipt.logo;
    _showLogo = settings.receipt.showLogo;
    _showAddress = settings.receipt.showAddress;
    _paper = settings.receipt.paper;
  }

  Map<String, Object?> _changes(SystemSettings saved) {
    final texts = _savedTexts(saved);
    return {
      for (final MapEntry(:key, value: controller) in _texts.entries)
        if (controller.text.trim() != (texts[key] ?? ''))
          key: controller.text.trim().isEmpty ? null : controller.text.trim(),
      if (!identical(_logo, saved.receipt.logo))
        'company_logo': _logo == null ? null : base64Encode(_logo!),
      if (_showLogo != saved.receipt.showLogo) 'receipt_show_logo': _showLogo,
      if (_showAddress != saved.receipt.showAddress)
        'receipt_show_address': _showAddress,
      if (_paper != saved.receipt.paper) 'receipt_paper': _paper,
    };
  }

  Future<void> _load() async {
    setState(() => _busy = true);
    SystemSettings? settings;
    String? failure;
    try {
      settings = await _service.read();
    } on TransferException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = failure;
      if (settings != null) _show(settings);
    });
  }

  void _say(String message) =>
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));

  Future<void> _save() async {
    if (!_form.currentState!.validate()) {
      _say('راجع الحقول المشار إليها داخل الأقسام.');
      return;
    }
    final changes = _changes(_saved!);
    if (changes.isEmpty) {
      _say('لا توجد تغييرات للحفظ.');
      return;
    }
    if (changes.keys.any((key) => key.endsWith('_usd'))) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => Directionality(
          textDirection: TextDirection.rtl,
          child: AlertDialog(
            title: const Text('تغيير الحدود المالية'),
            content: const Text(
              'تسري الحدود الجديدة فوراً على العمليات القادمة في جميع الفروع.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext, false),
                child: const Text('رجوع'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(dialogContext, true),
                child: const Text('تأكيد'),
              ),
            ],
          ),
        ),
      );
      if (confirmed != true || !mounted) return;
    }
    setState(() => _busy = true);
    SystemSettings? settings;
    var message = 'حُفظت الإعدادات';
    try {
      settings = await _service.update(changes);
    } on TransferException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (settings != null) _show(settings);
    });
    _say(message);
  }

  Future<void> _pickLogo() async {
    try {
      final picked = await ImagePicker().pickImage(
        source: ImageSource.gallery,
        imageQuality: 85,
        maxWidth: 500,
        maxHeight: 500,
      );
      final bytes = await picked?.readAsBytes();
      if (bytes == null || !mounted) return;
      if (bytes.length > _maxLogoBytes) {
        _say('حجم الشعار يجب ألا يتجاوز 300 كيلوبايت.');
        return;
      }
      setState(() => _logo = bytes);
    } catch (_) {
      if (mounted) _say('تعذر اختيار الشعار. تحقق من صلاحية الوصول للصور.');
    }
  }

  InputDecoration _decoration(String label, {String? helper}) =>
      InputDecoration(
        labelText: label,
        helperText: helper,
        helperMaxLines: 3,
        filled: true,
        fillColor: context.colors.field,
        border: const OutlineInputBorder(),
      );

  Widget _text(
    String key,
    String label, {
    int maxLength = 300,
    TextInputType? type,
    String? Function(String value)? check,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextFormField(
      key: ValueKey(key),
      controller: _texts[key],
      enabled: !_busy,
      keyboardType: type,
      inputFormatters: [LengthLimitingTextInputFormatter(maxLength)],
      decoration: _decoration(label),
      validator: (value) => check?.call((value ?? '').trim()),
    ),
  );

  Widget _amount(
    String key,
    String label,
    String helper, {
    bool optional = false,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextFormField(
      key: ValueKey(key),
      controller: _texts[key],
      enabled: !_busy,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      inputFormatters: [
        FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
        LengthLimitingTextInputFormatter(15),
      ],
      decoration: _decoration(label, helper: helper),
      validator: (value) {
        final text = (value ?? '').trim();
        if (optional && text.isEmpty) return null;
        return parseDecimal(text, 2) == null
            ? 'أدخل مبلغاً أكبر من صفر، بمنزلتين عشريتين'
            : null;
      },
    ),
  );

  Widget _section(
    IconData icon,
    String title,
    String subtitle,
    List<Widget> children,
  ) => Card(
    margin: const EdgeInsets.only(bottom: 12),
    clipBehavior: Clip.antiAlias,
    child: ExpansionTile(
      // A closed section is checked when saving, too.
      maintainState: true,
      leading: Icon(icon, color: context.colors.ink),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
      subtitle: Text(subtitle),
      childrenPadding: const EdgeInsets.fromLTRB(14, 8, 14, 16),
      expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
      children: children,
    ),
  );

  List<Widget> _sections(SystemSettings saved) => [
    _companySection(saved),
    _receiptSection(saved),
    _limitsSection(),
    _securitySection(saved),
    if (saved.updatedBy != null && saved.updatedAt != null)
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: Text(
          'آخر تعديل: ${saved.updatedBy} — '
          '${formatHebronDateTime(saved.updatedAt!)}',
          textAlign: TextAlign.center,
          style: TextStyle(color: context.colors.muted),
        ),
      ),
    _saveButton(),
  ];

  /// The name, the logo and how to reach the company.
  Widget _companySection(SystemSettings saved) => _section(
    Icons.business_outlined,
    'معلومات الشركة',
    'الاسم والشعار والعنوان ووسائل الاتصال',
    [
      _text(
        'company_name_ar',
        'اسم الشركة بالعربي *',
        maxLength: 150,
        // Nobody has to enter it in order to change something else.
        check: (value) => value.isEmpty && saved.receipt.nameAr != null
            ? 'اسم الشركة مطلوب'
            : null,
      ),
      _text('company_name_en', 'اسم الشركة بالإنجليزي', maxLength: 150),
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: PhoneNumberField(
          controller: _texts['company_phone']!,
          required: false,
          allowLandline: true,
          decoration: _decoration('رقم هاتف الشركة (محمول أو أرضي)'),
        ),
      ),
      _text('company_address', 'عنوان الشركة'),
      _text(
        'company_email',
        'البريد الإلكتروني',
        maxLength: 254,
        type: TextInputType.emailAddress,
        check: (value) =>
            value.isEmpty ||
                RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(value)
            ? null
            : 'البريد الإلكتروني غير صالح',
      ),
      if (_logo != null)
        Image.memory(
          _logo!,
          height: 80,
          errorBuilder: (_, _, _) => const Text('تعذر عرض الشعار'),
        ),
      Wrap(
        spacing: 8,
        children: [
          OutlinedButton.icon(
            onPressed: _busy ? null : _pickLogo,
            icon: const Icon(Icons.add_photo_alternate_outlined),
            label: Text(_logo == null ? 'اختيار شعار' : 'تغيير الشعار'),
          ),
          if (_logo != null)
            TextButton(
              onPressed: _busy ? null : () => setState(() => _logo = null),
              child: const Text('إزالة الشعار'),
            ),
        ],
      ),
    ],
  );

  /// What the receipts show, and their paper.
  Widget _receiptSection(SystemSettings saved) => _section(
    Icons.receipt_long_outlined,
    'إعدادات السندات والطباعة',
    'ما يظهر على سندات الصرافة والحوالات',
    [
      SwitchListTile(
        title: const Text('إظهار شعار الشركة على السندات'),
        value: _showLogo,
        onChanged: _busy ? null : (on) => setState(() => _showLogo = on),
      ),
      SwitchListTile(
        title: const Text('إظهار عنوان الشركة'),
        value: _showAddress,
        onChanged: _busy ? null : (on) => setState(() => _showAddress = on),
      ),
      const SizedBox(height: 8),
      _text('receipt_footer', 'نص أسفل السند'),
      DropdownButtonFormField<String>(
        // A new one after loading or saving.
        key: ValueKey(saved),
        initialValue: _paper,
        decoration: _decoration('حجم الورق المقترح عند الطباعة'),
        items: const [
          DropdownMenuItem(value: 'A4', child: Text('A4')),
          DropdownMenuItem(value: '80mm', child: Text('طابعة حرارية 80mm')),
        ],
        onChanged: _busy ? null : (value) => _paper = value!,
      ),
    ],
  );

  /// From which amounts a manager or a registered customer is needed.
  Widget _limitsSection() => _section(
    Icons.swap_horiz_outlined,
    'حدود الحوالات والصرافة',
    'بالدولار أو ما يعادله، لجميع الفروع',
    [
      _amount(
        'transfer_max_usd',
        'الحد الأعلى للحوالة (USD)',
        'تُرفض الحوالة الأعلى منه حتى من المدير. اتركه فارغاً لعدم وضع حد.',
        optional: true,
      ),
      _amount(
        'transfer_approval_threshold_usd',
        'موافقة المدير على الحوالة ابتداءً من (USD)',
        'حوالة الموظف بهذه القيمة أو أكثر تنتظر موافقة مدير الفرع.',
      ),
      _amount(
        'exchange_approval_threshold_usd',
        'موافقة المدير على الصرافة ابتداءً من (USD)',
        'صرافة الموظف بهذه القيمة أو أكثر تنتظر موافقة مدير الفرع.',
      ),
      _amount(
        'customer_identification_threshold_usd',
        'إلزام اختيار زبون مسجل ابتداءً من (USD)',
        'تأكد أن القيمة توافق التعليمات الرسمية للتعرف على الزبائن.',
      ),
      if (FinExSession.isManager)
        ListTile(
          leading: const Icon(Icons.percent),
          title: const Text('عمولة الحوالات'),
          subtitle: const Text('تُحدد لكل فرع في شاشتها'),
          trailing: const Icon(Icons.chevron_left),
          onTap: () => Navigator.push(
            context,
            MaterialPageRoute<void>(builder: (_) => const TransferFeesScreen()),
          ),
        ),
    ],
  );

  /// Only shown: the server decides these.
  Widget _securitySection(SystemSettings saved) => _section(
    Icons.shield_outlined,
    'سياسة الأمان',
    'للعرض فقط: يفرضها الخادم ولا تُخفف من التطبيق',
    [
      ListTile(
        title: const Text('الحد الأدنى لطول كلمة المرور'),
        trailing: Text('${saved.passwordMinLength} حرفاً'),
      ),
      ListTile(
        title: const Text('تجديد رمز الدخول تلقائياً كل'),
        trailing: Text('${saved.accessTokenMinutes} دقيقة'),
      ),
      const ListTile(
        title: Text('تغيير كلمة المرور الأولية'),
        trailing: Text('إلزامي'),
      ),
    ],
  );

  /// Saves all sections together.
  Widget _saveButton() => FilledButton.icon(
    key: const ValueKey('save-settings'),
    onPressed: _busy ? null : _save,
    icon: const Icon(Icons.save_outlined),
    label: const Text('حفظ الإعدادات'),
    style: FilledButton.styleFrom(
      backgroundColor: AppColors.gold,
      foregroundColor: AppColors.onGold,
      minimumSize: const Size.fromHeight(52),
    ),
  );

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: Text(_allowed ? 'إعدادات النظام' : 'غير مصرح'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: !_allowed
          ? const Center(child: Text('لا تملك صلاحية إعدادات النظام.'))
          : Form(
              key: _form,
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (_busy) const LinearProgressIndicator(),
                    if (_error != null)
                      ListTile(
                        title: Text(_error!),
                        trailing: IconButton(
                          tooltip: 'إعادة المحاولة',
                          onPressed: _busy ? null : _load,
                          icon: const Icon(Icons.refresh),
                        ),
                      ),
                    if (_saved case final saved?) ..._sections(saved),
                  ],
                ),
              ),
            ),
    ),
  );
}
