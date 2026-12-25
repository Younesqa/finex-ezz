import 'dart:async';

import 'package:flutter/material.dart';

import 'services/customer_service.dart';

/// Finds an active customer of the own branch; pops the chosen one.
class CustomerPicker extends StatefulWidget {
  const CustomerPicker({super.key, required this.service});

  final CustomerService service;

  @override
  State<CustomerPicker> createState() => _CustomerPickerState();
}

class _CustomerPickerState extends State<CustomerPicker> {
  List<CustomerModel>? _customers;
  String? _error;
  Timer? _typing;
  int _latest = 0;

  @override
  void initState() {
    super.initState();
    _search('');
  }

  @override
  void dispose() {
    _typing?.cancel();
    super.dispose();
  }

  Future<void> _search(String text) async {
    final request = ++_latest;
    List<CustomerModel>? found;
    String? error;
    try {
      found = await widget.service.getCustomers(
        search: text.trim(),
        isActive: true,
      );
    } catch (_) {
      error = 'تعذر تحميل الزبائن.';
    }
    if (!mounted || request != _latest) return;
    setState(() {
      _customers = found;
      _error = error;
    });
  }

  @override
  Widget build(BuildContext context) {
    final customers = _customers;
    return AlertDialog(
      title: const Text('اختيار الزبون'),
      content: SizedBox(
        width: 420,
        height: 420,
        child: Column(
          children: [
            TextField(
              decoration: const InputDecoration(
                labelText: 'بحث',
                prefixIcon: Icon(Icons.search),
              ),
              onChanged: (text) {
                _typing?.cancel();
                _typing = Timer(
                  const Duration(milliseconds: 350),
                  () => _search(text),
                );
              },
            ),
            const SizedBox(height: 8),
            Expanded(
              child: _error != null
                  ? Center(child: Text(_error!))
                  : customers == null
                  ? const Center(child: CircularProgressIndicator())
                  : customers.isEmpty
                  ? const Center(child: Text('لا يوجد زبون مطابق'))
                  : ListView(
                      children: [
                        for (final item in customers)
                          ListTile(
                            title: Text(
                              item.fullNameAr ??
                                  item.fullNameEn ??
                                  '#${item.customerId}',
                            ),
                            subtitle: Text(item.phone ?? ''),
                            onTap: () => Navigator.pop(context, item),
                          ),
                      ],
                    ),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('إلغاء'),
        ),
      ],
    );
  }
}
