part of 'customers_screen.dart';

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
