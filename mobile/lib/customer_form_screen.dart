part of 'customers_screen.dart';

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
        imageQuality: 75, // قلل الجودة لتقليل الحجم
        maxWidth: 1600, // قلل العرض الأقصى (كان 2600)
      );
      if (file == null) return;
      final bytes = await file.readAsBytes();
      if (bytes.length > 3 * 1024 * 1024) {
        // قلل الحد إلى 3 ميجابايت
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

  Widget _formTitle(String text) => Text(
    text,
    style: TextStyle(
      fontSize: 19,
      fontWeight: FontWeight.bold,
      color: context.colors.ink,
    ),
  );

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
                ..._documentSection(),
                const SizedBox(height: 20),
                ..._customerSection(),
                const SizedBox(height: 8),
                _saveButton(),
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

  /// The number can be edited only by those who may see documents.
  List<Widget> _documentNumberField() => [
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
            : [FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9]'))],
      )
    else
      Padding(
        padding: const EdgeInsets.only(bottom: 14),
        child: Text('الوثيقة: ${widget.customer!.documentNumber ?? 'محجوبة'}'),
      ),
  ];

  /// A list for the chosen sector. Any other text is accepted, too.
  Widget _professionField() => Padding(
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
  );

  /// The kind of document, its picture and reading the data from it.
  List<Widget> _documentSection() => [
    _formTitle('معلومات الوثيقة'),
    const SizedBox(height: 12),
    _customerDropdown(
      context,
      'نوع الوثيقة',
      _documentType,
      const [
        DropdownMenuItem(value: 'palestinian_id', child: Text('هوية فلسطينية')),
        DropdownMenuItem(value: 'passport', child: Text('جواز سفر')),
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
      onPressed: !_isEditing || _canViewDocuments ? _extractDocument : null,
    ),
  ];

  /// The data of the customer.
  List<Widget> _customerSection() => [
    _formTitle('معلومات الزبون'),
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
    ..._documentNumberField(),
    Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: PhoneNumberField(
        controller: _phone,
        decoration: _decoration(context, 'رقم الجوال *', Icons.edit_outlined),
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
    _professionField(),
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
  ];

  /// Shows a circle while the customer is being saved.
  Widget _saveButton() => ElevatedButton.icon(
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
  );
}
