import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

import 'app_theme.dart';
import 'document_extraction.dart';
import 'phone_number_field.dart';
import 'services/customer_service.dart';
import 'session_context.dart';
import 'services/api_errors.dart';
import 'work_sectors.dart';

Widget _customerPage(
  BuildContext context, {
  required String title,
  required Widget body,
}) => Directionality(
    textDirection: TextDirection.rtl,
    child: Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        centerTitle: true,
        title: Text(title),
      ),
      body: SafeArea(child: body),
    ),
  );

InputDecoration _decoration(
  BuildContext context,
  String label,
  IconData icon,
) => InputDecoration(
  labelText: label,
  prefixIcon: Icon(icon, color: context.colors.ink),
  filled: true,
  fillColor: context.colors.field,
  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
  focusedBorder: OutlineInputBorder(
    borderRadius: BorderRadius.circular(12),
    borderSide: const BorderSide(color: AppColors.gold, width: 2),
  ),
);

ButtonStyle _buttonStyle(BuildContext context) => ElevatedButton.styleFrom(
  backgroundColor: context.colors.bar,
  foregroundColor: AppColors.gold,
  padding: const EdgeInsets.symmetric(vertical: 15),
  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
);

Widget _customerField(
  BuildContext context,
  TextEditingController controller,
  String label, {
  String? Function(String?)? validator,
  TextInputType? keyboardType,
  int maxLines = 1,
  bool enabled = true,
  List<TextInputFormatter>? inputFormatters,
}) => Padding(
  padding: const EdgeInsets.only(bottom: 14),
  child: TextFormField(
    controller: controller,
    enabled: enabled,
    maxLines: maxLines,
    keyboardType: keyboardType,
    inputFormatters: inputFormatters,
    decoration: _decoration(context, label, Icons.edit_outlined),
    validator: validator,
  ),
);

Widget _customerDropdown(
  BuildContext context,
  String label,
  String value,
  List<DropdownMenuItem<String>> items,
  ValueChanged<String?> onChanged, {
  bool enabled = true,
}) => Padding(
  padding: const EdgeInsets.only(bottom: 14),
  child: DropdownButtonFormField<String>(
    initialValue: value,
    isExpanded: true,
    decoration: _decoration(context, label, Icons.arrow_drop_down_circle_outlined),
    items: items,
    onChanged: enabled ? onChanged : null,
  ),
);

class CustomersMenuScreen extends StatelessWidget {
  const CustomersMenuScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final canView = FinExSession.hasPermission('view_customers');
    return _customerPage(
      context,
      title: 'الزبائن',
      body: ListView(
        padding: const EdgeInsets.all(18),
        children: [
          const SizedBox(height: 12),
          Icon(Icons.people_alt_outlined, size: 68, color: context.colors.goldInk),
          const SizedBox(height: 12),
          Text(
            'إدارة الزبائن',
            textAlign: TextAlign.center,
            style: TextStyle(
              fontSize: 23,
              fontWeight: FontWeight.bold,
              color: context.colors.ink,
            ),
          ),
          const SizedBox(height: 24),
          if (canView)
            _menuCard(
              context,
              'قائمة الزبائن',
              'البحث وعرض بيانات الزبائن',
              Icons.people_outline,
              const CustomersListScreen(),
            ),
          _menuCard(
            context,
            'إضافة زبون جديد',
            'تسجيل البيانات وصورة الوثيقة',
            Icons.person_add_alt_1_outlined,
            const AddCustomerScreen(),
          ),
          if (canView)
            _menuCard(
              context,
              'كشف تعاملات الزبون',
              'عرض وتصدير العمليات المرتبطة بالزبون',
              Icons.receipt_long_outlined,
              const CustomerStatementScreen(),
            ),
        ],
      ),
    );
  }
}

Widget _menuCard(
  BuildContext context,
  String title,
  String subtitle,
  IconData icon,
  Widget screen,
) => Card(
  color: context.colors.surface,
  margin: const EdgeInsets.only(bottom: 14),
  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
  child: ListTile(
    contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
    leading: CircleAvatar(
      backgroundColor: context.colors.bar,
      child: Icon(icon, color: AppColors.gold),
    ),
    title: Text(
      title,
      style: TextStyle(fontWeight: FontWeight.bold, color: context.colors.ink),
    ),
    subtitle: Text(subtitle),
    trailing: const Icon(Icons.chevron_left),
    onTap: () =>
        Navigator.push(context, MaterialPageRoute(builder: (_) => screen)),
  ),
);

class CustomersListScreen extends StatefulWidget {
  const CustomersListScreen({super.key, this.service});

  final CustomerService? service;

  @override
  State<CustomersListScreen> createState() => _CustomersListScreenState();
}

class _CustomersListScreenState extends State<CustomersListScreen> {
  late final CustomerService _service = widget.service ?? CustomerService();
  final _search = TextEditingController();
  final _debounce = ValueNotifier<Timer?>(null);
  List<CustomerModel> _customers = [];
  bool _loading = true;
  bool _loadingMore = false;
  bool _hasMore = false;
  String? _error;

  /// All at first, so that a disabled customer stays in sight.
  bool? _activeFilter;

  /// Customers whose state is being changed.
  final _changing = <int>{};

  @override
  void initState() {
    super.initState();
    _loadCustomers();
  }

  @override
  void dispose() {
    _debounce.value?.cancel();
    _debounce.dispose();
    _search.dispose();
    super.dispose();
  }

  Future<void> _loadCustomers({bool append = false}) async {
    if (append) {
      if (_loadingMore || !_hasMore) return;
      setState(() => _loadingMore = true);
    } else {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final page = await _service.getCustomers(
        search: _search.text,
        isActive: _activeFilter,
        skip: append ? _customers.length : 0,
        limit: 30,
      );
      if (!mounted) return;
      setState(() {
        _customers = append ? [..._customers, ...page] : page;
        _hasMore = page.length == 30;
        _error = null;
      });
    } catch (error) {
      if (mounted) setState(() => _error = errorMessage(error));
    } finally {
      if (mounted) {
        setState(() {
          _loading = false;
          _loadingMore = false;
        });
      }
    }
  }

  void _searchChanged(String _) {
    _debounce.value?.cancel();
    _debounce.value = Timer(
      const Duration(milliseconds: 350),
      () => _loadCustomers(),
    );
  }

  Future<void> _openForm([CustomerModel? customer]) async {
    if (customer != null && !FinExSession.hasPermission('manage_customers')) {
      return;
    }
    await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) =>
            AddCustomerScreen(customer: customer, service: _service),
      ),
    );
    if (mounted) _loadCustomers();
  }

  Future<void> _toggleActive(CustomerModel customer, bool isActive) async {
    final id = customer.customerId, name = customer.fullNameAr ?? '#$id';
    if (!isActive) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('تعطيل الزبون'),
          content: Text(
            'لن يمكن تنفيذ عمليات جديدة للزبون $name. تبقى بياناته وحساباته '
            'محفوظة، ويمكن إعادة تنشيطه في أي وقت.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('رجوع'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('تعطيل'),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
    }
    setState(() => _changing.add(id));
    try {
      final updated = await _service.updateCustomerStatus(id, isActive);
      if (!mounted) return;
      // It stays where it is, whatever the filter, to be changed back.
      setState(
        () => _customers = [
          for (final item in _customers) item.customerId == id ? updated : item,
        ],
      );
      _showMessage(isActive ? 'أُعيد تنشيط $name.' : 'عُطّل $name ولم يُحذف.');
    } catch (error) {
      if (mounted) _showMessage(errorMessage(error));
    } finally {
      if (mounted) setState(() => _changing.remove(id));
    }
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) => _customerPage(
    context,
    title: 'قائمة الزبائن',
    body: Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 10),
          child: Column(
            children: [
              TextField(
                controller: _search,
                textInputAction: TextInputAction.search,
                onChanged: _searchChanged,
                onSubmitted: (_) => _loadCustomers(),
                decoration: _decoration(
                  context,
                  'الاسم أو رقم الهوية أو الجوال أو رقم الزبون',
                  Icons.search,
                ),
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: DropdownButtonFormField<bool?>(
                      initialValue: _activeFilter,
                      decoration: _decoration(context, 'حالة الحساب', Icons.filter_alt),
                      items: const [
                        DropdownMenuItem(value: true, child: Text('نشط')),
                        DropdownMenuItem(value: false, child: Text('معطل')),
                        DropdownMenuItem(value: null, child: Text('الكل')),
                      ],
                      onChanged: (value) {
                        setState(() => _activeFilter = value);
                        _loadCustomers();
                      },
                    ),
                  ),
                  const SizedBox(width: 10),
                  IconButton.filled(
                    tooltip: 'إضافة زبون',
                    onPressed: () => _openForm(),
                    style: IconButton.styleFrom(
                      backgroundColor: context.colors.bar,
                      foregroundColor: AppColors.gold,
                    ),
                    icon: const Icon(Icons.person_add_alt_1),
                  ),
                ],
              ),
            ],
          ),
        ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(
              _error!,
              style: TextStyle(color: context.colors.danger),
              textAlign: TextAlign.center,
            ),
          ),
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator())
              : RefreshIndicator(
                  onRefresh: _loadCustomers,
                  child: ListView.builder(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.fromLTRB(12, 4, 12, 16),
                    itemCount:
                        _customers.length +
                        (_customers.isEmpty ? 1 : (_hasMore ? 1 : 0)),
                    itemBuilder: (context, index) {
                      if (_customers.isEmpty) {
                        return const Padding(
                          padding: EdgeInsets.all(28),
                          child: Text(
                            'لا توجد نتائج مطابقة.',
                            textAlign: TextAlign.center,
                          ),
                        );
                      }
                      if (index == _customers.length) {
                        return Center(
                          child: _loadingMore
                              ? const CircularProgressIndicator()
                              : TextButton(
                                  onPressed: () => _loadCustomers(append: true),
                                  child: const Text('تحميل المزيد'),
                                ),
                        );
                      }
                      final customer = _customers[index];
                      return Card(
                        child: ListTile(
                          leading: Icon(
                            Icons.person_outline,
                            color: context.colors.ink,
                          ),
                          title: Text(
                            '${customer.fullNameAr ?? 'بلا اسم'}'
                            '${customer.isActive ? '' : ' (معطّل)'}',
                            style: customer.isActive
                                ? null
                                : TextStyle(color: context.colors.muted),
                          ),
                          subtitle: Text(
                            'رقم الزبون: ${customer.customerId}  |  '
                            '${customer.documentType == 'passport' ? 'جواز' : 'هوية'}: '
                            '${customer.documentNumber ?? 'غير متاح'}'
                            '${customer.city == null ? '' : '  |  ${customer.city}'}',
                          ),
                          trailing:
                              FinExSession.hasPermission('manage_customers')
                              ? Switch(
                                  value: customer.isActive,
                                  onChanged:
                                      _changing.contains(customer.customerId)
                                      ? null
                                      : (value) =>
                                            _toggleActive(customer, value),
                                )
                              : const Icon(Icons.chevron_left),
                          onTap: () async {
                            await Navigator.push(
                              context,
                              MaterialPageRoute(
                                builder: (_) => CustomerDetailScreen(
                                  customer: customer,
                                  service: _service,
                                ),
                              ),
                            );
                            if (mounted) _loadCustomers();
                          },
                        ),
                      );
                    },
                  ),
                ),
        ),
      ],
    ),
  );
}

class AddCustomerScreen extends StatefulWidget {
  const AddCustomerScreen({super.key, this.customer, this.service});

  final CustomerModel? customer;
  final CustomerService? service;

  @override
  State<AddCustomerScreen> createState() => _AddCustomerScreenState();
}

class _AddCustomerScreenState extends State<AddCustomerScreen> {
  final _formKey = GlobalKey<FormState>();
  final _arabicName = TextEditingController();
  final _englishName = TextEditingController();
  final _documentNumber = TextEditingController();
  final _phone = TextEditingController();
  final _street = TextEditingController();
  final _city = TextEditingController();
  final _country = TextEditingController(text: 'فلسطين');
  String _workSector = ''; // empty: not chosen
  final _profession = TextEditingController();
  final _notes = TextEditingController();
  final _picker = ImagePicker();
  late final CustomerService _service = widget.service ?? CustomerService();
  XFile? _documentImage;
  String _documentType = 'palestinian_id';
  String _customerStatus = 'regular';
  bool _isActive = true;
  bool _saving = false;
  bool _extracting = false;

  bool get _isEditing => widget.customer != null;
  bool get _canViewDocuments =>
      FinExSession.hasPermission('view_customer_documents');

  @override
  void initState() {
    super.initState();
    final customer = widget.customer;
    if (customer == null) return;
    _arabicName.text = customer.fullNameAr ?? '';
    _englishName.text = customer.fullNameEn ?? '';
    _documentNumber.text = customer.documentNumber ?? '';
    _phone.text = customer.phone ?? '';
    _street.text = customer.street ?? '';
    _city.text = customer.city ?? '';
    _country.text = customer.country ?? 'فلسطين';
    _workSector = customer.workSector?.trim() ?? '';
    _profession.text = customer.profession ?? '';
    _notes.text = customer.notes ?? '';
    _documentType = customer.documentType == 'passport'
        ? 'passport'
        : 'palestinian_id';
    _customerStatus = customer.customerStatus ?? 'regular';
    _isActive = customer.isActive;
  }

  @override
  void dispose() {
    for (final controller in [
      _arabicName,
      _englishName,
      _documentNumber,
      _phone,
      _street,
      _city,
      _country,
      _profession,
      _notes,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  void _chooseSector(String? sector) {
    if (sector == null) return;
    setState(() {
      // A profession that was typed stays; one of another sector does not.
      final profession = _profession.text.trim();
      if (workSectors.containsKey(sector) &&
          !professionsOf(sector).contains(profession) &&
          professionsOf(null).contains(profession)) {
        _profession.clear();
      }
      _workSector = sector;
    });
  }

  String? _validateArabicName(String? value) {
    final name = (value ?? '').trim();
    if (name.isEmpty) return 'اسم الزبون بالعربي مطلوب';
    return RegExp(r'[\u0600-\u06ff]').hasMatch(name)
        ? null
        : 'أدخل الاسم باللغة العربية';
  }

  String? _validateEnglishName(String? value) {
    final name = (value ?? '').trim();
    if (name.isEmpty) return null;
    return RegExp(r"^[A-Za-z]+(?: [A-Za-z]+)*$").hasMatch(name)
        ? null
        : 'الاسم الإنجليزي يقبل الحروف الإنجليزية فقط';
  }

  String? _validateDocumentNumber(String? value) {
    if (_isEditing && !_canViewDocuments) return null;
    final number = (value ?? '').trim();
    if (number.isEmpty) return 'رقم الوثيقة مطلوب';
    final valid = _documentType == 'palestinian_id'
        ? RegExp(r'^[0-9]{9}$').hasMatch(number)
        : RegExp(r'^[A-Za-z0-9]+$').hasMatch(number);
    if (!valid) {
      return _documentType == 'palestinian_id'
          ? 'رقم الهوية يجب أن يتكون من 9 أرقام إنجليزية'
          : 'رقم الجواز يقبل الأحرف الإنجليزية والأرقام فقط';
    }
    return null;
  }

  Future<void> _chooseImage() async {
    final source = await showModalBottomSheet<ImageSource>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('تصوير الوثيقة'),
              onTap: () => Navigator.pop(context, ImageSource.camera),
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('اختيار من المعرض'),
              onTap: () => Navigator.pop(context, ImageSource.gallery),
            ),
          ],
        ),
      ),
    );
    if (source == null) return;
    try {
      final file = await _picker.pickImage(
        source: source,
        imageQuality: 75,     // قلل الجودة لتقليل الحجم
        maxWidth: 1600,       // قلل العرض الأقصى (كان 2600)
      );
      if (file == null) return;
      final bytes = await file.readAsBytes();
      if (bytes.length > 3 * 1024 * 1024) {  // قلل الحد إلى 3 ميجابايت
        _showMessage('حجم الصورة يجب ألا يتجاوز 3 ميجابايت.');
        return;
      }
      if (!mounted) return;
      setState(() => _documentImage = file);
    } on Exception catch (error) {
      if (mounted) _showMessage('تعذر اختيار الصورة: ${errorMessage(error)}');
    }
  }

  Future<void> _extractDocument() async {
    final image = _documentImage;
    if (image == null) {
      _showMessage('أرفق صورة الوثيقة أولاً.');
      return;
    }
    if (!await confirmDocumentExtraction(context) || !mounted) return;
    setState(() => _extracting = true);
    try {
      final extracted = await _service.extractDocument(
        documentType: _documentType,
        imageBase64: base64Encode(await image.readAsBytes()),
      );
      if (!mounted) return;
      setState(() {
        if (extracted.fullNameArabic != null) {
          _arabicName.text = extracted.fullNameArabic!;
        }
        if (extracted.fullNameEnglish != null) {
          _englishName.text = extracted.fullNameEnglish!;
        }
        if (extracted.documentNumber != null) {
          _documentNumber.text = extracted.documentNumber!;
        }
        if (extracted.country != null) {
          _country.text = extracted.country!;
        }
        if (extracted.city != null) {
          _city.text = extracted.city!;
        }
      });
      _showMessage(
        'تم ملء الحقول المتاحة؛ راجع الاسم ورقم الهوية والدولة ومدينة السكن قبل الحفظ.',
      );
    } on Exception catch (error) {
      if (mounted) _showMessage(errorMessage(error));
    } finally {
      if (mounted) setState(() => _extracting = false);
    }
  }

  Future<void> _save() async {
    if (_saving || !_formKey.currentState!.validate()) return;
    if (!_isEditing && _documentImage == null) {
      _showMessage('يجب إرفاق صورة الهوية أو جواز السفر.');
      return;
    }

    final numberChanged =
        !_isEditing ||
        (_canViewDocuments &&
            _documentNumber.text.trim().toUpperCase() !=
                widget.customer!.documentNumber?.toUpperCase());
    setState(() => _saving = true);
    try {
      if (numberChanged &&
          await _service.checkDocument(
            _documentType,
            _documentNumber.text.trim(),
          )) {
        _showMessage('رقم الوثيقة مسجل مسبقاً لزبون آخر.');
        return;
      }

      final payload = <String, dynamic>{
        'full_name_ar': _arabicName.text.trim(),
        'full_name_en': _englishName.text.trim().isEmpty
            ? null
            : _englishName.text.trim(),
        'phone': _phone.text.trim(),
        'street': _street.text.trim().isEmpty ? null : _street.text.trim(),
        'city': _city.text.trim().isEmpty ? null : _city.text.trim(),
        'country': _country.text.trim(),
        'work_sector': _workSector.isEmpty ? null : _workSector,
        'profession': _profession.text.trim().isEmpty
            ? null
            : _profession.text.trim(),
        'notes': _notes.text.trim().isEmpty ? null : _notes.text.trim(),
        'customer_status': _customerStatus,
      };
      if (!_isEditing || _canViewDocuments) {
        payload['document_type'] = _documentType;
        payload['document_number'] = _documentNumber.text.trim();
      }
      if (_documentImage != null) {
        payload['document_image_base64'] = base64Encode(
          await _documentImage!.readAsBytes(),
        );
      }

      CustomerModel saved;
      if (_isEditing) {
        saved = await _service.updateCustomer(
          widget.customer!.customerId,
          payload,
        );
        if (saved.isActive != _isActive) {
          saved = await _service.updateCustomerStatus(
            saved.customerId,
            _isActive,
          );
        }
      } else {
        saved = await _service.createCustomer(payload);
      }
      if (!mounted) return;
      _showMessage(
        _isEditing ? 'تم حفظ تعديلات الزبون.' : 'تمت إضافة الزبون بنجاح.',
      );
      Navigator.pop(context, saved);
    } on Exception catch (error) {
      if (mounted) _showMessage(errorMessage(error));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) => _customerPage(
    context,
    title: _isEditing ? 'تعديل معلومات الزبون' : 'إضافة زبون جديد',
    body: _saving && _isEditing
        ? const Center(child: CircularProgressIndicator())
        : Form(
            key: _formKey,
            child: ListView(
              padding: const EdgeInsets.all(18),
              children: [
                if (_isEditing)
                  Text(
                    'رقم الزبون: ${widget.customer!.customerId}',
                    style: TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.bold,
                      color: context.colors.ink,
                    ),
                  ),
                Text(
                  'معلومات الوثيقة',
                  style: TextStyle(
                    fontSize: 19,
                    fontWeight: FontWeight.bold,
                    color: context.colors.ink,
                  ),
                ),
                const SizedBox(height: 12),
                _customerDropdown(
                  context,
                  'نوع الوثيقة',
                  _documentType,
                  const [
                    DropdownMenuItem(
                      value: 'palestinian_id',
                      child: Text('هوية فلسطينية'),
                    ),
                    DropdownMenuItem(
                      value: 'passport',
                      child: Text('جواز سفر'),
                    ),
                  ],
                  (value) {
                    if (value == null) return;
                    setState(() {
                      _documentType = value;
                      if (_documentType != widget.customer?.documentType) {
                        _documentNumber.clear();
                      }
                      _documentImage = null;
                    });
                  },
                  enabled: !_isEditing || _canViewDocuments,
                ),
                OutlinedButton.icon(
                  onPressed: _chooseImage,
                  icon: const Icon(Icons.camera_alt_outlined),
                  label: Text(
                    _documentImage?.name ??
                        (widget.customer?.hasDocumentImage == true
                            ? 'الوثيقة محفوظة؛ اختر صورة لاستبدالها'
                            : 'تصوير / إرفاق صورة الوثيقة *'),
                  ),
                ),
                if (_documentImage != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    child: Image.file(
                      File(_documentImage!.path),
                      height: 190,
                      fit: BoxFit.contain,
                    ),
                  ),
                DocumentExtractionButton(
                  extracting: _extracting,
                  onPressed: !_isEditing || _canViewDocuments
                      ? _extractDocument
                      : null,
                ),
                const SizedBox(height: 20),
                Text(
                  'معلومات الزبون',
                  style: TextStyle(
                    fontSize: 19,
                    fontWeight: FontWeight.bold,
                    color: context.colors.ink,
                  ),
                ),
                const SizedBox(height: 12),
                _customerField(
                  context,
                  _arabicName,
                  'الاسم الرباعي بالعربي *',
                  validator: _validateArabicName,
                ),
                _customerField(
                  context,
                  _englishName,
                  'الاسم بالإنجليزي (اختياري)',
                  validator: _validateEnglishName,
                ),
                if (!_isEditing || _canViewDocuments)
                  _customerField(
                    context,
                    _documentNumber,
                    _documentType == 'palestinian_id'
                        ? 'رقم الهوية الفلسطينية *'
                        : 'رقم جواز السفر *',
                    validator: _validateDocumentNumber,
                    keyboardType: _documentType == 'palestinian_id'
                        ? TextInputType.number
                        : TextInputType.text,
                    inputFormatters: _documentType == 'palestinian_id'
                        ? [
                            FilteringTextInputFormatter.digitsOnly,
                            LengthLimitingTextInputFormatter(9),
                          ]
                        : [
                            FilteringTextInputFormatter.allow(
                              RegExp(r'[A-Za-z0-9]'),
                            ),
                          ],
                  )
                else
                  Padding(
                    padding: const EdgeInsets.only(bottom: 14),
                    child: Text(
                      'الوثيقة: ${widget.customer!.documentNumber ?? 'محجوبة'}',
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.only(bottom: 14),
                  child: PhoneNumberField(
                    controller: _phone,
                    decoration: _decoration(
                      context,
                      'رقم الجوال *',
                      Icons.edit_outlined,
                    ),
                  ),
                ),
                _customerField(context, _country, 'الدولة'),
                _customerField(context, _city, 'مدينة السكن الحالية'),
                _customerField(context, _street, 'الشارع'),
                KeyedSubtree(
                  key: const ValueKey('customer-work-sector'),
                  child: _customerDropdown(context, 'قطاع العمل', _workSector, [
                    for (final sector in {
                      '',
                      ...workSectors.keys,
                      // Typed before there was a list.
                      _workSector,
                    })
                      DropdownMenuItem(
                        value: sector,
                        child: Text(sector.isEmpty ? 'غير محدد' : sector),
                      ),
                  ], _chooseSector),
                ),
                Padding(
                  padding: const EdgeInsets.only(bottom: 14),
                  child: DropdownMenu<String>(
                    key: const ValueKey('customer-profession'),
                    controller: _profession,
                    // The keyboard opens on phones too: any text is accepted.
                    requestFocusOnTap: true,
                    enableFilter: true,
                    // Otherwise "done" replaces the text by the entry found.
                    enableSearch: false,
                    expandedInsets: EdgeInsets.zero,
                    menuHeight: 300,
                    decorationBuilder: (context, _) => _decoration(
                      context,
                      'المهنة / العمل',
                      Icons.edit_outlined,
                    ).copyWith(helperText: 'اختر من القائمة أو اكتب المهنة'),
                    dropdownMenuEntries: [
                      for (final name in professionsOf(_workSector))
                        DropdownMenuEntry(value: name, label: name),
                    ],
                  ),
                ),
                _customerDropdown(
                  context,
                  'تصنيف الزبون',
                  _customerStatus,
                  const [
                    DropdownMenuItem(value: 'regular', child: Text('دائم')),
                    DropdownMenuItem(value: 'occasional', child: Text('جزئي')),
                    DropdownMenuItem(value: 'walk_in', child: Text('عابر')),
                    DropdownMenuItem(value: 'former', child: Text('سابق')),
                  ],
                  (value) {
                    if (value != null) setState(() => _customerStatus = value);
                  },
                ),
                if (_isEditing)
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('الحساب نشط'),
                    value: _isActive,
                    onChanged: (value) => setState(() => _isActive = value),
                  ),
                _customerField(context, _notes, 'ملاحظات', maxLines: 3),
                const SizedBox(height: 8),
                ElevatedButton.icon(
                  onPressed: _saving ? null : _save,
                  style: _buttonStyle(context),
                  icon: _saving
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.save_outlined),
                  label: Text(_isEditing ? 'حفظ التعديلات' : 'حفظ الزبون'),
                ),
                Padding(
                  padding: EdgeInsets.only(top: 12),
                  child: Text(
                    'راجع البيانات المستخرجة يدوياً. صور الوثائق محفوظة في الخادم ولا تُعرض للعامة.',
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 12, color: context.colors.muted),
                  ),
                ),
              ],
            ),
          ),
  );
}

class CustomerDetailScreen extends StatelessWidget {
  const CustomerDetailScreen({
    super.key,
    required this.customer,
    required this.service,
  });

  final CustomerModel customer;
  final CustomerService service;

  @override
  Widget build(BuildContext context) {
    final canViewDocument = FinExSession.hasPermission(
      'view_customer_documents',
    );
    final canManage = FinExSession.hasPermission('manage_customers');
    final details = <(String, String?)>[
      ('الاسم بالإنجليزي', customer.fullNameEn),
      ('رقم الزبون', '${customer.customerId}'),
      ('رقم الوثيقة', customer.documentNumber),
      ('نوع الوثيقة', customer.documentType),
      ('الجوال', customer.phone),
      ('الدولة', customer.country),
      ('المدينة', customer.city),
      ('الشارع', customer.street),
      ('قطاع العمل', customer.workSector),
      ('المهنة', customer.profession),
      ('التصنيف', customer.customerStatus),
      ('الحساب', customer.isActive ? 'نشط' : 'معطل'),
      ('تاريخ التسجيل', customer.createdAt?.toLocal().toString()),
    ];
    return _customerPage(
      context,
      title: 'تفاصيل الزبون',
      body: ListView(
        padding: const EdgeInsets.all(18),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    customer.fullNameAr ?? 'بلا اسم',
                    style: TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.bold,
                      color: context.colors.ink,
                    ),
                  ),
                  const Divider(height: 24),
                  for (final detail in details)
                    if (detail.$2 != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 9),
                        child: Text('${detail.$1}: ${detail.$2}'),
                      ),
                  if (customer.notes?.isNotEmpty == true)
                    Text('ملاحظات: ${customer.notes}'),
                ],
              ),
            ),
          ),
          if (canViewDocument && customer.hasDocumentImage)
            FutureBuilder<Uint8List>(
              future: service.getDocumentImage(customer.customerId),
              builder: (context, snapshot) {
                if (snapshot.hasError) {
                  return Text(errorMessage(snapshot.error));
                }
                if (!snapshot.hasData) {
                  return const Center(child: CircularProgressIndicator());
                }
                return Card(
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Image.memory(
                      snapshot.data!,
                      height: 250,
                      fit: BoxFit.contain,
                    ),
                  ),
                );
              },
            ),
          if (canManage)
            ElevatedButton.icon(
              onPressed: () async {
                final updated = await Navigator.push<CustomerModel>(
                  context,
                  MaterialPageRoute(
                    builder: (_) =>
                        AddCustomerScreen(customer: customer, service: service),
                  ),
                );
                if (updated != null && context.mounted) {
                  Navigator.pop(context, updated);
                }
              },
              style: _buttonStyle(context),
              icon: const Icon(Icons.edit_outlined),
              label: const Text('تعديل بيانات الزبون'),
            ),
        ],
      ),
    );
  }
}

class CustomerStatementScreen extends StatefulWidget {
  const CustomerStatementScreen({super.key, this.service});

  final CustomerService? service;

  @override
  State<CustomerStatementScreen> createState() =>
      _CustomerStatementScreenState();
}

class _CustomerStatementScreenState extends State<CustomerStatementScreen> {
  late final CustomerService _service = widget.service ?? CustomerService();
  List<CustomerModel> _customers = [];
  CustomerModel? _selectedCustomer;
  CustomerStatement? _statement;
  DateTime? _from;
  DateTime? _to;
  String? _transactionType;
  String? _currency;
  bool _loadingCustomers = true;
  bool _loadingStatement = false;
  String? _error;
  int _statementRequest = 0;

  @override
  void initState() {
    super.initState();
    _loadCustomers();
  }

  Future<void> _loadCustomers() async {
    try {
      // Also the disabled ones: what they did stays readable.
      final customers = await _service.getCustomers();
      if (!mounted) return;
      setState(() {
        _customers = customers;
        _selectedCustomer = customers.isEmpty ? null : customers.first;
        _loadingCustomers = false;
      });
      if (_selectedCustomer != null) _loadStatement();
    } on Exception catch (error) {
      if (mounted) {
        setState(() {
          _error = errorMessage(error);
          _loadingCustomers = false;
        });
      }
    }
  }

  Future<void> _loadStatement({bool append = false}) async {
    final customer = _selectedCustomer;
    if (customer == null || (append && _loadingStatement)) return;
    final requestId = ++_statementRequest;
    setState(() {
      _loadingStatement = true;
      _error = null;
    });
    try {
      final result = await _service.getStatement(
        customerId: customer.customerId,
        from: _from,
        to: _to,
        transactionType: _transactionType,
        currency: _currency,
        skip: append ? (_statement?.items.length ?? 0) : 0,
      );
      if (!mounted || requestId != _statementRequest) return;
      setState(() {
        if (append && _statement != null) {
          _statement = CustomerStatement(
            customerId: result.customerId,
            customerName: result.customerName,
            items: [..._statement!.items, ...result.items],
            hasMore: result.hasMore,
            currencies: result.currencies,
          );
        } else {
          _statement = result;
        }
      });
    } on Exception catch (error) {
      if (mounted && requestId == _statementRequest) {
        setState(() => _error = errorMessage(error));
      }
    } finally {
      if (mounted && requestId == _statementRequest) {
        setState(() => _loadingStatement = false);
      }
    }
  }

  Future<void> _pickDate({required bool start}) async {
    final selected = await showDatePicker(
      context: context,
      initialDate: (start ? _from : _to) ?? DateTime.now(),
      firstDate: DateTime(2000),
      lastDate: DateTime.now().add(const Duration(days: 1)),
    );
    if (selected == null) return;
    setState(() {
      if (start) {
        _from = selected;
      } else {
        _to = selected;
      }
    });
    _loadStatement();
  }

  Future<void> _printPdf() async {
    final selected = _selectedCustomer;
    if (selected == null || _statement == null) return;
    try {
      final allItems = <CustomerTransactionModel>[];
      var skip = 0;
      var hasMore = true;
      while (hasMore) {
        final page = await _service.getStatement(
          customerId: selected.customerId,
          from: _from,
          to: _to,
          transactionType: _transactionType,
          currency: _currency,
          skip: skip,
          limit: 100,
        );
        allItems.addAll(page.items);
        hasMore = page.hasMore;
        skip += page.items.length;
        if (skip >= 10000 && hasMore) {
          _showMessage('ضيّق الفترة لتصدير أكثر من 10,000 عملية.');
          return;
        }
      }

      final arabicFont = await PdfGoogleFonts.notoNaskhArabicRegular();
      final pdf = pw.Document();
      pdf.addPage(
        pw.MultiPage(
          pageFormat: PdfPageFormat.a4,
          build: (context) => [
            pw.Text(
              'كشف تعاملات الزبون - FinEx',
              textDirection: pw.TextDirection.rtl,
              style: pw.TextStyle(
                font: arabicFont,
                fontSize: 20,
                fontWeight: pw.FontWeight.bold,
              ),
            ),
            pw.SizedBox(height: 8),
            pw.Text(
              'الزبون: ${_statement!.customerName}',
              textDirection: pw.TextDirection.rtl,
              style: pw.TextStyle(font: arabicFont),
            ),
            pw.Text(
              'رقم الزبون: ${_statement!.customerId}',
              textDirection: pw.TextDirection.rtl,
              style: pw.TextStyle(font: arabicFont),
            ),
            pw.SizedBox(height: 16),
            pw.TableHelper.fromTextArray(
              headers: const [
                'الرقم',
                'التاريخ',
                'النوع',
                'الحالة',
                'المبلغ',
                'العملة',
                'المحوّل',
                'إلى',
              ],
              headerStyle: pw.TextStyle(
                font: arabicFont,
                fontWeight: pw.FontWeight.bold,
                fontSize: 8,
              ),
              cellStyle: pw.TextStyle(font: arabicFont, fontSize: 8),
              data: allItems
                  .map(
                    (item) => [
                      '${item.transactionId}',
                      item.createdAt?.toLocal().toString() ?? '',
                      item.transactionType,
                      item.transactionStatus,
                      item.amount,
                      item.fromCurrency,
                      item.convertedAmount ?? '',
                      item.toCurrency,
                    ],
                  )
                  .toList(),
            ),
          ],
        ),
      );
      await Printing.layoutPdf(onLayout: (_) async => pdf.save());
    } on Exception catch (error) {
      if (mounted) _showMessage(errorMessage(error));
    }
  }

  Future<void> _copyExcelCsv() async {
    final customer = _selectedCustomer;
    if (customer == null) return;
    try {
      final bytes = await _service.exportStatementCsv(
        customerId: customer.customerId,
        from: _from,
        to: _to,
        transactionType: _transactionType,
        currency: _currency,
      );
      final text = utf8.decode(bytes, allowMalformed: true);
      await Clipboard.setData(ClipboardData(text: text));
      if (mounted) {
        _showMessage('نُسخت بيانات CSV. يمكنك لصقها في Excel.');
      }
    } on Exception catch (error) {
      if (mounted) _showMessage(errorMessage(error));
    }
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) => _customerPage(
    context,
    title: 'كشف تعاملات الزبون',
    body: _loadingCustomers
        ? const Center(child: CircularProgressIndicator())
        : _customers.isEmpty
        ? const Center(child: Text('لا يوجد زبائن لعرض كشوفهم.'))
        : Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 14, 16, 6),
                child: Column(
                  children: [
                    DropdownButtonFormField<CustomerModel>(
                      initialValue: _selectedCustomer,
                      isExpanded: true,
                      decoration: _decoration(
                        context,
                        'الزبون',
                        Icons.person_search_outlined,
                      ),
                      items: _customers
                          .map(
                            (customer) => DropdownMenuItem(
                              value: customer,
                              child: Text(
                                '${customer.fullNameAr ?? 'بلا اسم'} '
                                '(#${customer.customerId})'
                                '${customer.isActive ? '' : ' (معطّل)'}',
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: (customer) {
                        setState(() {
                          _selectedCustomer = customer;
                          _statement = null;
                        });
                        _loadStatement();
                      },
                    ),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () => _pickDate(start: true),
                            child: Text(
                              _from == null
                                  ? 'من تاريخ'
                                  : 'من ${_dateLabel(_from!)}',
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () => _pickDate(start: false),
                            child: Text(
                              _to == null
                                  ? 'إلى تاريخ'
                                  : 'إلى ${_dateLabel(_to!)}',
                            ),
                          ),
                        ),
                      ],
                    ),
                    Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String?>(
                            initialValue: _transactionType,
                            decoration: _decoration(context, 'نوع العملية', Icons.tune),
                            items: const [
                              DropdownMenuItem(
                                value: null,
                                child: Text('كل العمليات'),
                              ),
                              DropdownMenuItem(
                                value: 'buy',
                                child: Text('شراء'),
                              ),
                              DropdownMenuItem(
                                value: 'sell',
                                child: Text('بيع'),
                              ),
                              DropdownMenuItem(
                                value: 'transfer',
                                child: Text('حوالة'),
                              ),
                            ],
                            onChanged: (value) {
                              setState(() => _transactionType = value);
                              _loadStatement();
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: DropdownButtonFormField<String?>(
                            initialValue: _currency,
                            decoration: _decoration(
                              context,
                              'العملة',
                              Icons.monetization_on_outlined,
                            ),
                            items: [
                              const DropdownMenuItem(
                                value: null,
                                child: Text('كل العملات'),
                              ),
                              ...(_statement?.currencies ?? const <String>[])
                                  .map(
                                    (code) => DropdownMenuItem(
                                      value: code,
                                      child: Text(code),
                                    ),
                                  ),
                            ],
                            onChanged: (value) {
                              setState(() => _currency = value);
                              _loadStatement();
                            },
                          ),
                        ),
                      ],
                    ),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: _statement == null ? null : _printPdf,
                            icon: const Icon(Icons.picture_as_pdf_outlined),
                            label: const Text('PDF'),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: _statement == null
                                ? null
                                : _copyExcelCsv,
                            icon: const Icon(Icons.table_view_outlined),
                            label: const Text('CSV / Excel'),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.all(8),
                  child: Text(
                    _error!,
                    style: TextStyle(color: context.colors.danger),
                  ),
                ),
              Expanded(
                child: _loadingStatement && _statement == null
                    ? const Center(child: CircularProgressIndicator())
                    : RefreshIndicator(
                        onRefresh: _loadStatement,
                        child: ListView.builder(
                          physics: const AlwaysScrollableScrollPhysics(),
                          padding: const EdgeInsets.all(12),
                          itemCount:
                              (_statement?.items.length ?? 0) +
                              (_statement?.hasMore == true ? 1 : 0) +
                              ((_statement?.items.isEmpty ?? true) ? 1 : 0),
                          itemBuilder: (context, index) {
                            final items = _statement?.items ?? const [];
                            if (items.isEmpty) {
                              return const Padding(
                                padding: EdgeInsets.all(28),
                                child: Text(
                                  'لا توجد عمليات مرتبطة بهذا الزبون ضمن الفلاتر المحددة.',
                                  textAlign: TextAlign.center,
                                ),
                              );
                            }
                            if (index >= items.length) {
                              return Center(
                                child: _loadingStatement
                                    ? const CircularProgressIndicator()
                                    : TextButton(
                                        onPressed: () =>
                                            _loadStatement(append: true),
                                        child: const Text('تحميل المزيد'),
                                      ),
                              );
                            }
                            final item = items[index];
                            return Card(
                              child: ListTile(
                                title: Text(
                                  '${item.transactionType} · ${item.transactionStatus}',
                                ),
                                subtitle: Text(
                                  '#${item.transactionId} · '
                                  '${item.createdAt?.toLocal() ?? ''}\n'
                                  '${item.amount} ${item.fromCurrency}'
                                  '${item.convertedAmount == null ? '' : ' → ${item.convertedAmount} ${item.toCurrency}'}'
                                  '${item.branchName == null ? '' : '\n${item.branchName}'}',
                                ),
                                isThreeLine: true,
                              ),
                            );
                          },
                        ),
                      ),
              ),
            ],
          ),
  );
}

String _dateLabel(DateTime value) =>
    '${value.year.toString().padLeft(4, '0')}-'
    '${value.month.toString().padLeft(2, '0')}-'
    '${value.day.toString().padLeft(2, '0')}';
