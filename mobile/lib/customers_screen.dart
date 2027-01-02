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

// One file for each of the other customer screens. They share the helpers below.
part 'customer_form_screen.dart';
part 'customer_detail_screen.dart';
part 'customer_statement_screen.dart';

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
    decoration: _decoration(
      context,
      label,
      Icons.arrow_drop_down_circle_outlined,
    ),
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
          Icon(
            Icons.people_alt_outlined,
            size: 68,
            color: context.colors.goldInk,
          ),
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
                      decoration: _decoration(
                        context,
                        'حالة الحساب',
                        Icons.filter_alt,
                      ),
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
