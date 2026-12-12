import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

const customerNavy = Color(0xFF001329);
const customerGold = Color(0xFFFFB900);
const customerBg = Color(0xFFF8F9FB);

// Temporary frontend-only store. Replace with backend API later.
class CustomerRecord {
  CustomerRecord({required this.customerNumber, required this.arabicName, required this.englishName,
    required this.idType, required this.idNumber, required this.phone,
    required this.street, required this.city, required this.country,
    required this.sector, required this.profession, required this.status,
    required this.idImageName, required this.notes});
  final int customerNumber;
  String arabicName, englishName, idType, idNumber, phone;
  String street, city, country, sector, profession, status;
  String idImageName, notes;
}

class CustomerDraftStore {
  static final List<CustomerRecord> customers = [];
  static int _nextCustomerNumber = 1;
  static int allocateCustomerNumber() => _nextCustomerNumber++;
}

class CustomersMenuScreen extends StatelessWidget {
  const CustomersMenuScreen({super.key});
  @override
  Widget build(BuildContext context) => _customerScaffold(
    title: 'الزبائن',
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SizedBox(height: 18),
      const Icon(Icons.people_alt_outlined, size: 68, color: customerGold),
      const SizedBox(height: 12),
      const Text('إدارة الزبائن', textAlign: TextAlign.center,
        style: TextStyle(fontSize: 23, fontWeight: FontWeight.bold, color: customerNavy)),
      const SizedBox(height: 12),
      const Text('اختر الخدمة المطلوبة', textAlign: TextAlign.center),
      const SizedBox(height: 28),
      _menuCard(context, 'قائمة الزبائن', 'البحث وعرض معلومات الزبائن',
        Icons.people_outline, const CustomersListScreen()),
      _menuCard(context, 'إضافة زبون جديد', 'تسجيل بيانات الزبون وصورة الهوية',
        Icons.person_add_alt_1_outlined, const AddCustomerScreen()),
      _menuCard(context, 'كشف تعاملات الزبون', 'عرض سجل عمليات زبون محدد',
        Icons.receipt_long_outlined, const CustomerStatementScreen()),
      const SizedBox(height: 18),
      const Text('البيانات المُضافة حالياً مؤقتة على الواجهة، ولا تُحفظ في قاعدة البيانات.',
        textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: Colors.grey)),
    ]),
  );
}

Widget _menuCard(BuildContext context, String title, String subtitle,
    IconData icon, Widget screen) => Card(
  color: Colors.white, margin: const EdgeInsets.only(bottom: 14),
  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
  child: ListTile(contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
    leading: CircleAvatar(backgroundColor: customerNavy, child: Icon(icon, color: customerGold)),
    title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold, color: customerNavy)),
    subtitle: Text(subtitle), trailing: const Icon(Icons.chevron_left),
    onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => screen)),
  ),
);

Widget _customerScaffold({required String title, required Widget child}) => Directionality(
  textDirection: TextDirection.rtl,
  child: Scaffold(backgroundColor: customerBg,
    appBar: AppBar(backgroundColor: customerNavy, foregroundColor: Colors.white,
      centerTitle: true, title: Text(title)),
    body: SafeArea(child: SingleChildScrollView(
      padding: const EdgeInsets.all(18), child: child)),
  ),
);

class CustomersListScreen extends StatefulWidget {
  const CustomersListScreen({super.key});
  @override
  State<CustomersListScreen> createState() => _CustomersListScreenState();
}
class _CustomersListScreenState extends State<CustomersListScreen> {
  final search = TextEditingController();
  String query = '';
  @override
  void dispose() { search.dispose(); super.dispose(); }
  @override
  Widget build(BuildContext context) {
    final matches = CustomerDraftStore.customers.where((c) =>
      c.arabicName.contains(query) || c.englishName.toLowerCase().contains(query.toLowerCase()) ||
      c.idNumber.contains(query) || c.customerNumber.toString().contains(query)).toList();
    return _customerScaffold(title: 'قائمة الزبائن', child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        TextField(controller: search, textInputAction: TextInputAction.search,
          onSubmitted: (_) => setState(() => query = search.text.trim()),
          decoration: _decoration('اسم الزبون أو رقم الهوية أو رقم الزبون', Icons.search)),
        const SizedBox(height: 12),
        ElevatedButton.icon(onPressed: () => setState(() => query = search.text.trim()),
          icon: const Icon(Icons.search), label: const Text('عرض الزبائن'), style: _buttonStyle()),
        const SizedBox(height: 20),
        if (matches.isEmpty)
          const Padding(padding: EdgeInsets.all(24), child: Text(
            'لا يوجد زبائن لعرضهم حالياً. عند ربط الباك إند ستظهر بيانات الزبائن المسجلة.',
            textAlign: TextAlign.center))
        else
          ...matches.map((c) => Card(child: ListTile(
            leading: const Icon(Icons.person_outline, color: customerNavy),
            title: Text(c.arabicName), subtitle: Text('رقم الزبون: ${c.customerNumber}  |  رقم الهوية: ${c.idNumber}'),
            trailing: const Icon(Icons.chevron_left),
            onTap: () => Navigator.push(context, MaterialPageRoute(
              builder: (_) => AddCustomerScreen(customer: c))).then((_) => setState(() {})),
          ))),
      ]));
  }
}

class AddCustomerScreen extends StatefulWidget {
  const AddCustomerScreen({super.key, this.customer});
  final CustomerRecord? customer;
  @override
  State<AddCustomerScreen> createState() => _AddCustomerScreenState();
}
class _AddCustomerScreenState extends State<AddCustomerScreen> {
  final formKey = GlobalKey<FormState>();
  final arabicName = TextEditingController(), englishName = TextEditingController();
  final idNumber = TextEditingController(), phone = TextEditingController();
  final street = TextEditingController(), city = TextEditingController();
  final country = TextEditingController(text: 'فلسطين');
  final profession = TextEditingController(), notes = TextEditingController();
  String idType = 'هوية فلسطينية', sector = 'أخرى', status = 'دائم';
  String imageName = '';
  final picker = ImagePicker();
  bool get isEditing => widget.customer != null;
  @override
  void initState() {
    super.initState();
    final c = widget.customer;
    if (c == null) return;
    arabicName.text = c.arabicName;
    englishName.text = c.englishName;
    idNumber.text = c.idNumber;
    phone.text = c.phone;
    street.text = c.street;
    city.text = c.city;
    country.text = c.country;
    profession.text = c.profession;
    notes.text = c.notes;
    idType = c.idType;
    sector = c.sector;
    status = c.status;
    imageName = c.idImageName;
  }
  @override
  void dispose() {
    for (final c in [arabicName, englishName, idNumber, phone, street, city,
      country, profession, notes]) { c.dispose(); }
    super.dispose();
  }
  Future<void> pickImage() async {
    try {
      final image = await picker.pickImage(source: ImageSource.gallery);
      if (image != null && mounted) {
        setState(() => imageName = image.name);
      }
    } catch (_) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('تعذر اختيار الصورة. تأكد من إعداد image_picker.')));
    }
  }
  String? validateArabicName(String? value) {
    final name = (value ?? '').trim();
    if (name.isEmpty) return 'اسم الزبون بالعربي مطلوب';
    if (!RegExp(r'^[\u0621-\u063A\u0641-\u064A\u064B-\u065F\u0671-\u06D3 ]+$').hasMatch(name)) {
      return 'اسم الزبون بالعربي يقبل الحروف العربية فقط';
    }
    return null;
  }
  String? validateEnglishName(String? value) {
    final name = (value ?? '').trim();
    if (name.isEmpty) return null;
    if (!RegExp(r"^[A-Za-z]+(?: [A-Za-z]+)*$").hasMatch(name)) {
      return 'الاسم الإنجليزي يقبل حروفاً إنجليزية فقط';
    }
    return null;
  }
  String? validateId(String? value) {
    final v = (value ?? '').trim();
    if (v.isEmpty) return 'رقم الوثيقة مطلوب';
    if (idType == 'هوية فلسطينية') {
      if (!RegExp(r'^[0-9]+$').hasMatch(v)) {
        return 'الهوية الفلسطينية تقبل الأرقام الإنجليزية فقط';
      }
      if (v.length != 9) return 'رقم الهوية الفلسطينية يجب أن يتكون من 9 أرقام بالضبط';
    }
    if (idType == 'جواز سفر' && !RegExp(r'^[A-Za-z0-9]+$').hasMatch(v)) {
      return 'جواز السفر: حروف وأرقام إنجليزية فقط';
    }
    return null;
  }
  String? validatePhone(String? value) {
    final v = (value ?? '').trim();
    if (!RegExp(r'^05[0-9]{8}$').hasMatch(v)) {
      return 'رقم الجوال يجب أن يبدأ بـ 05 ويتكون من 10 أرقام';
    }
    return null;
  }
  void save() {
    if (!formKey.currentState!.validate()) return;
    if (isEditing) {
      final c = widget.customer!;
      c.arabicName = arabicName.text.trim();
      c.englishName = englishName.text.trim();
      c.idType = idType;
      c.idNumber = idNumber.text.trim();
      c.phone = phone.text.trim();
      c.street = street.text.trim();
      c.city = city.text.trim();
      c.country = country.text.trim();
      c.sector = sector;
      c.profession = profession.text.trim();
      c.status = status;
      c.idImageName = imageName;
      c.notes = notes.text.trim();
    } else {
      CustomerDraftStore.customers.add(CustomerRecord(
      customerNumber: CustomerDraftStore.allocateCustomerNumber(),
      arabicName: arabicName.text.trim(), englishName: englishName.text.trim(),
      idType: idType, idNumber: idNumber.text.trim(), phone: phone.text.trim(),
      street: street.text.trim(), city: city.text.trim(), country: country.text.trim(),
      sector: sector, profession: profession.text.trim(), status: status,
      idImageName: imageName, notes: notes.text.trim(),
    ));
    }
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
      isEditing ? 'تم حفظ التعديلات مؤقتاً داخل التطبيق فقط' : 'تمت الإضافة مؤقتاً داخل التطبيق فقط؛ لم تُحفظ في قاعدة البيانات.')));
    Navigator.pop(context);
  }
  @override
  Widget build(BuildContext context) => _customerScaffold(title: isEditing ? 'تعديل معلومات الزبون' : 'إضافة زبون جديد',
    child: Form(key: formKey, child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (isEditing) ...[
        Text('رقم الزبون: ${widget.customer!.customerNumber}',
          style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: customerNavy)),
        const SizedBox(height: 12),
      ],
      const Text('معلومات الزبون', style: TextStyle(fontSize: 20,
        fontWeight: FontWeight.bold, color: customerNavy)),
      const SizedBox(height: 18),
      _field(arabicName, 'اسم الزبون بالعربي *',
        validator: validateArabicName,
        inputFormatters: [FilteringTextInputFormatter.allow(
          RegExp(r'[\u0621-\u063A\u0641-\u064A\u064B-\u065F\u0671-\u06D3 ]'))]),
      _field(englishName, 'اسم الزبون بالإنجليزي (اختياري)',
        validator: validateEnglishName,
        keyboardType: TextInputType.text,
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r"[A-Za-z ]"))]),
      _dropdown('نوع الوثيقة *', idType, ['هوية فلسطينية', 'جواز سفر', 'وثيقة أخرى'],
        (v) => setState(() { idType = v!; idNumber.clear(); })),
      _field(idNumber, idType == 'هوية فلسطينية' ? 'رقم الهوية الفلسطينية *' : 'رقم جواز السفر / الوثيقة *',
        validator: validateId,
        keyboardType: idType == 'هوية فلسطينية' ? TextInputType.number : TextInputType.text,
        inputFormatters: idType == 'هوية فلسطينية'
          ? [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(9)]
          : idType == 'جواز سفر'
            ? [FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9]'))]
            : null),
      OutlinedButton.icon(onPressed: pickImage,
        icon: const Icon(Icons.add_photo_alternate_outlined),
        label: Text(imageName.isEmpty ? 'إرفاق صورة الهوية / الوثيقة' : imageName)),
      const SizedBox(height: 18),
      const Text('العنوان وبيانات الاتصال', style: TextStyle(fontSize: 18,
        fontWeight: FontWeight.bold, color: customerNavy)),
      const SizedBox(height: 12),
      _field(country, 'الدولة'),
      _field(city, 'المدينة'),
      _field(street, 'الشارع'),
      _field(phone, 'رقم الجوال *', keyboardType: TextInputType.phone,
        validator: validatePhone,
        inputFormatters: [FilteringTextInputFormatter.digitsOnly,
          LengthLimitingTextInputFormatter(10)]),
      const SizedBox(height: 8),
      const Text('معلومات العمل', style: TextStyle(fontSize: 18,
        fontWeight: FontWeight.bold, color: customerNavy)),
      const SizedBox(height: 12),
      _dropdown('القطاع / طبيعة العمل', sector,
        ['تجارة', 'صناعة', 'خدمات', 'زراعة', 'تعليم', 'صحة', 'موظف', 'أخرى'],
        (v) => setState(() => sector = v!)),
      _field(profession, 'العمل / المهنة (تفاصيل)'),
      _dropdown('تصنيف الزبون', status, ['دائم', 'جزئي', 'عابر', 'سابق'],
        (v) => setState(() => status = v!)),
      _field(notes, 'ملاحظات إضافية', maxLines: 3),
      const SizedBox(height: 18),
      ElevatedButton.icon(onPressed: save, icon: const Icon(Icons.person_add),
        label: Text(isEditing ? 'حفظ التعديلات' : 'إضافة الزبون (مؤقتاً)'), style: _buttonStyle()),
      const SizedBox(height: 12),
      const Text('تنبيه: هذا النموذج تجريبي للواجهة؛ الصورة والبيانات لا تُرفع إلى الخادم بعد.',
        style: TextStyle(color: Colors.grey, fontSize: 12), textAlign: TextAlign.center),
    ])),
  );
}

class CustomerStatementScreen extends StatefulWidget {
  const CustomerStatementScreen({super.key});
  @override
  State<CustomerStatementScreen> createState() => _CustomerStatementScreenState();
}
class _CustomerStatementScreenState extends State<CustomerStatementScreen> {
  CustomerRecord? selected;
  @override
  Widget build(BuildContext context) => _customerScaffold(title: 'كشف تعاملات الزبون',
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const Text('اختر الزبون', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
      const SizedBox(height: 14),
      DropdownButtonFormField<CustomerRecord>(
        initialValue: selected,
        isExpanded: true,
        decoration: _decoration('الزبون', Icons.person_search_outlined),
        items: CustomerDraftStore.customers.map((c) => DropdownMenuItem(
          value: c, child: Text(c.arabicName))).toList(),
        onChanged: (c) => setState(() => selected = c),
      ),
      const SizedBox(height: 22),
      Card(child: Padding(padding: const EdgeInsets.all(24), child: Column(children: [
        const Icon(Icons.receipt_long, size: 50, color: customerGold),
        const SizedBox(height: 12),
        Text(selected == null ? 'اختر زبوناً لعرض كشف تعاملاته' :
          'كشف تعاملات ${selected!.arabicName}', textAlign: TextAlign.center,
          style: const TextStyle(fontWeight: FontWeight.bold)),
        const SizedBox(height: 12),
        const Text('لا توجد حركات محمّلة. سيظهر سجل التعاملات الحقيقي بعد ربط واجهة التطبيق بالباك إند.',
          textAlign: TextAlign.center),
      ]))),
    ]),
  );
}

InputDecoration _decoration(String label, IconData icon) => InputDecoration(
  labelText: label, prefixIcon: Icon(icon, color: customerNavy),
  filled: true, fillColor: Colors.white,
  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
  focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12),
    borderSide: const BorderSide(color: customerGold, width: 2)),
);
Widget _field(TextEditingController controller, String label,
    {bool isRequired = false, String? Function(String?)? validator,
    TextInputType? keyboardType, int maxLines = 1,
    List<TextInputFormatter>? inputFormatters}) => Padding(
  padding: const EdgeInsets.only(bottom: 14),
  child: TextFormField(controller: controller, maxLines: maxLines,
    keyboardType: keyboardType, inputFormatters: inputFormatters,
    decoration: _decoration(label, Icons.edit_outlined),
    validator: validator ?? (isRequired ? (v) => (v ?? '').trim().isEmpty ? 'هذا الحقل مطلوب' : null : null)),
);
Widget _dropdown(String label, String value, List<String> values,
    ValueChanged<String?> onChanged) => Padding(
  padding: const EdgeInsets.only(bottom: 14),
  child: DropdownButtonFormField<String>(initialValue: value, isExpanded: true,
    decoration: _decoration(label, Icons.arrow_drop_down_circle_outlined),
    items: values.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(),
    onChanged: onChanged),
);
ButtonStyle _buttonStyle() => ElevatedButton.styleFrom(
  backgroundColor: customerNavy, foregroundColor: customerGold,
  padding: const EdgeInsets.symmetric(vertical: 16),
  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
);
