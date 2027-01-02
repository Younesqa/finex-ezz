part of 'customers_screen.dart';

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
                    _customerPicker(),
                    const SizedBox(height: 8),
                    _dateFilters(),
                    _typeAndCurrencyFilters(),
                    _exportButtons(),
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
              _operationsList(),
            ],
          ),
  );

  /// A statement is always of one customer.
  Widget _customerPicker() => DropdownButtonFormField<CustomerModel>(
    initialValue: _selectedCustomer,
    isExpanded: true,
    decoration: _decoration(context, 'الزبون', Icons.person_search_outlined),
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
  );

  /// From and to which day.
  Widget _dateFilters() => Row(
    children: [
      Expanded(
        child: OutlinedButton(
          onPressed: () => _pickDate(start: true),
          child: Text(_from == null ? 'من تاريخ' : 'من ${_dateLabel(_from!)}'),
        ),
      ),
      const SizedBox(width: 8),
      Expanded(
        child: OutlinedButton(
          onPressed: () => _pickDate(start: false),
          child: Text(_to == null ? 'إلى تاريخ' : 'إلى ${_dateLabel(_to!)}'),
        ),
      ),
    ],
  );

  /// Only one type of operation, or one currency.
  Widget _typeAndCurrencyFilters() => Row(
    children: [
      Expanded(
        child: DropdownButtonFormField<String?>(
          initialValue: _transactionType,
          decoration: _decoration(context, 'نوع العملية', Icons.tune),
          items: const [
            DropdownMenuItem(value: null, child: Text('كل العمليات')),
            DropdownMenuItem(value: 'buy', child: Text('شراء')),
            DropdownMenuItem(value: 'sell', child: Text('بيع')),
            DropdownMenuItem(value: 'transfer', child: Text('حوالة')),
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
            const DropdownMenuItem(value: null, child: Text('كل العملات')),
            ...(_statement?.currencies ?? const <String>[]).map(
              (code) => DropdownMenuItem(value: code, child: Text(code)),
            ),
          ],
          onChanged: (value) {
            setState(() => _currency = value);
            _loadStatement();
          },
        ),
      ),
    ],
  );

  /// PDF and CSV.
  Widget _exportButtons() => Row(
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
          onPressed: _statement == null ? null : _copyExcelCsv,
          icon: const Icon(Icons.table_view_outlined),
          label: const Text('CSV / Excel'),
        ),
      ),
    ],
  );

  /// The operations, a page at a time.
  Widget _operationsList() => Expanded(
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
                            onPressed: () => _loadStatement(append: true),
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
  );
}

String _dateLabel(DateTime value) =>
    '${value.year.toString().padLeft(4, '0')}-'
    '${value.month.toString().padLeft(2, '0')}-'
    '${value.day.toString().padLeft(2, '0')}';
