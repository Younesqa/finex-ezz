import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app_theme.dart';
import 'pending_transfers_card.dart';
import 'phone_number_field.dart';
import 'services/api_client.dart';
import 'services/branch_service.dart';
import 'services/customer_service.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';
import 'transfer_details_screen.dart';
import 'services/api_errors.dart';

class OutgoingTransferScreen extends StatefulWidget {
  const OutgoingTransferScreen({
    super.key,
    this.transferService,
    this.customerService,
    this.branchService,
  });

  final TransferService? transferService;
  final CustomerService? customerService;
  final BranchService? branchService;

  @override
  State<OutgoingTransferScreen> createState() => _OutgoingTransferScreenState();
}

class _OutgoingTransferScreenState extends State<OutgoingTransferScreen> {
  final formKey = GlobalKey<FormState>();

  final sender = TextEditingController();
  final recipient = TextEditingController();
  final senderCity = TextEditingController();
  final recipientCity = TextEditingController();
  final recipientPhone = TextEditingController();
  final amount = TextEditingController();
  final fee = TextEditingController();

  CustomerModel? _sender;
  BeneficiaryModel? _beneficiary;
  List<TransferCurrency> _currencies = [];
  int? _currencyId;
  int? receivingBranchId;
  late final CustomerService _customerService =
      widget.customerService ?? CustomerService();
  late final TransferService _transferService =
      widget.transferService ?? TransferService();
  bool _submitting = false;

  /// True until the stored operations are read and none is unresolved.
  bool _blocked = true;
  bool _branchesLoading = true;
  String? _branchLoadError;
  String? _currencyLoadError;

  int get _amountCents => parseCents(amount.text) ?? 0;
  TransferCurrency? get _currency =>
      _currencies.where((currency) => currency.id == _currencyId).firstOrNull;

  /// What the manager of the branch set, otherwise what the employee entered.
  int get _feeCents =>
      _currency?.feeFor(_amountCents) ?? parseCents(fee.text) ?? 0;
  String get _currencyCode => _currency?.code ?? '';

  @override
  void initState() {
    super.initState();
    _loadBranches();
    _loadCurrencies();
  }

  Future<void> _loadCurrencies() async {
    setState(() => _currencyLoadError = null);
    try {
      final currencies = await _transferService.currencies();
      if (!mounted) return;
      setState(() {
        _currencies = currencies;
        _currencyId ??= currencies
            .where((currency) => currency.available)
            .firstOrNull
            ?.id;
      });
    } catch (error) {
      if (mounted) setState(() => _currencyLoadError = errorMessage(error));
    }
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(force: true, service: widget.branchService);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = errorMessage(error));
    } finally {
      if (mounted) setState(() => _branchesLoading = false);
    }
  }

  BranchRecord? get _selectedReceivingBranch {
    for (final branch in BranchDirectory.records.value) {
      if (branch.id == receivingBranchId && branch.active) return branch;
    }
    return null;
  }

  @override
  void dispose() {
    for (final controller in [
      sender,
      recipient,
      senderCity,
      recipientCity,
      recipientPhone,
      amount,
      fee,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  InputDecoration decoration(String hint) {
    return InputDecoration(
      hintText: hint,
      filled: true,
      fillColor: context.colors.field,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 15),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide(color: context.colors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide(color: context.colors.border),
      ),
    );
  }

  Widget field(
    String label,
    TextEditingController controller, {
    String? hint,
    TextInputType? type,
    bool required = true,
    bool readOnly = false,
    VoidCallback? onTap,
    List<TextInputFormatter>? inputFormatters,
    String? Function(String?)? validator,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 17),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            label,
            textAlign: TextAlign.right,
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 7),
          TextFormField(
            controller: controller,
            readOnly: readOnly,
            onTap: onTap,
            keyboardType: type,
            inputFormatters: inputFormatters,
            textDirection: TextDirection.rtl,
            textAlign: TextAlign.right,
            onChanged: (_) => setState(() {}),
            validator:
                validator ??
                (value) {
                  if (required && (value == null || value.trim().isEmpty)) {
                    return 'هذا الحقل مطلوب';
                  }
                  return null;
                },
            decoration: decoration(hint ?? label),
          ),
        ],
      ),
    );
  }

  Widget _moneyField(
    String label,
    TextEditingController controller,
    String? Function(int cents) check,
  ) => field(
    label,
    controller,
    hint: '0.00',
    type: const TextInputType.numberWithOptions(decimal: true),
    inputFormatters: [
      TextInputFormatter.withFunction(
        (oldValue, newValue) =>
            newValue.text.isEmpty || parseCents(newValue.text) != null
            ? newValue
            : oldValue,
      ),
    ],
    validator: (value) {
      final cents = parseCents(value ?? '');
      return cents == null ? 'أدخل $label' : check(cents);
    },
  );

  Future<void> _selectSender() async {
    if (!FinExSession.hasPermission('view_customers')) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('ليس لديك صلاحية عرض الزبائن لاختيار المرسل.'),
        ),
      );
      return;
    }
    late final List<CustomerModel> customers;
    try {
      customers = await _customerService.getCustomers(isActive: true);
    } on Exception catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(errorMessage(error))));
      }
      return;
    }
    if (!mounted) return;
    if (customers.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('لا يوجد زبائن نشطون لاختيارهم.')),
      );
      return;
    }
    final selected = await showDialog<CustomerModel>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار المرسل'),
        content: SizedBox(
          width: double.maxFinite,
          child: ListView.builder(
            shrinkWrap: true,
            itemCount: customers.length,
            itemBuilder: (_, index) => ListTile(
              title: Text(customers[index].fullNameAr ?? 'بلا اسم'),
              subtitle: Text('رقم الزبون: ${customers[index].customerId}'),
              onTap: () => Navigator.pop(dialogContext, customers[index]),
            ),
          ),
        ),
      ),
    );
    if (!mounted || selected == null) return;
    setState(() {
      _sender = selected;
      sender.text = selected.fullNameAr ?? '';
      senderCity.text = selected.city ?? '';
      _setBeneficiary(null);
    });
  }

  void _setBeneficiary(BeneficiaryModel? beneficiary) {
    _beneficiary = beneficiary;
    recipient.text = beneficiary?.fullNameAr ?? '';
    recipientCity.text = beneficiary?.city ?? '';
    recipientPhone.text = beneficiary?.phone ?? '';
  }

  void _message(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _selectBeneficiary() async {
    final customer = _sender;
    if (customer == null) {
      _message('اختر المرسل أولاً.');
      return;
    }
    final List<BeneficiaryModel> beneficiaries;
    try {
      beneficiaries = await _customerService.getBeneficiaries(
        customer.customerId,
      );
    } on ApiClientException catch (error) {
      _message(describeApiError(error));
      return;
    } catch (error) {
      _message(errorMessage(error));
      return;
    }
    if (!mounted) return;
    final canAdd = FinExSession.hasPermission('manage_customers');
    // The dialog returns a beneficiary, or true to add a new one.
    final selected = await showDialog<Object>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار المستفيد'),
        content: SizedBox(
          width: double.maxFinite,
          child: ListView(
            shrinkWrap: true,
            children: [
              if (beneficiaries.isEmpty)
                const Text('لا يوجد مستفيدون مسجلون لهذا الزبون.'),
              for (final item in beneficiaries)
                ListTile(
                  title: Text(item.fullNameAr),
                  subtitle: Text(
                    [item.city, item.phone].whereType<String>().join(' - '),
                  ),
                  onTap: () => Navigator.pop(dialogContext, item),
                ),
              if (canAdd)
                ListTile(
                  leading: const Icon(Icons.person_add_alt),
                  title: const Text('إضافة مستفيد جديد'),
                  onTap: () => Navigator.pop(dialogContext, true),
                ),
            ],
          ),
        ),
      ),
    );
    if (!mounted || selected == null) return;
    if (selected is BeneficiaryModel) {
      setState(() => _setBeneficiary(selected));
      return;
    }
    final created = await showDialog<BeneficiaryModel>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _NewBeneficiaryDialog(
        service: _customerService,
        customerId: customer.customerId,
      ),
    );
    if (mounted && created != null) setState(() => _setBeneficiary(created));
  }

  Future<void> submit() async {
    if (_submitting || _blocked || !formKey.currentState!.validate()) return;
    final selectedBranch = _selectedReceivingBranch;
    if (selectedBranch == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('اختر فرع استلام نشطاً من القائمة')),
      );
      return;
    }
    final customer = _sender;
    final beneficiary = _beneficiary;
    final currencyId = _currencyId;
    if (customer == null || beneficiary == null || currencyId == null) {
      _message('اختر المرسل والمستفيد والعملة أولاً.');
      return;
    }
    // Fixed now, so that what the employee confirms is what is sent.
    final amountText = formatCents(_amountCents);
    final feeText = formatCents(_feeCents);
    final totalText = formatCents(_amountCents + _feeCents);
    final currency = _currencyCode;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('تأكيد إرسال الحوالة', textAlign: TextAlign.right),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _confirmLine('المرسل', sender.text.trim()),
            _confirmLine('المستفيد', recipient.text.trim()),
            _confirmLine('مدينة المستفيد', recipientCity.text.trim()),
            _confirmLine('فرع الاستلام', selectedBranch.name),
            _confirmLine('المبلغ', '$amountText $currency'),
            _confirmLine('العمولة', '$feeText $currency'),
            _confirmLine('الإجمالي', '$totalText $currency'),
            const SizedBox(height: 12),
            const Text('هل تريد تأكيد إصدار هذه الحوالة؟'),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.gold,
              foregroundColor: AppColors.onGold,
            ),
            child: const Text('تأكيد الإصدار'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    setState(() => _submitting = true);
    try {
      final outcome = await _transferService.create(
        CreateTransferRequest(
          customerId: customer.customerId,
          beneficiaryId: beneficiary.beneficiaryId,
          currencyId: currencyId,
          receivingBranchId: selectedBranch.id,
          amount: amountText,
          fee: feeText,
          summary:
              'إصدار $amountText $currency من ${sender.text} إلى ${recipient.text}',
        ),
      );
      _showIssued(outcome);
    } on TransferException catch (error) {
      _message(error.message);
      // The manager may have just changed the fee.
      if (error is TransferRejected) await _loadCurrencies();
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  void _showIssued(TransferOutcome outcome) {
    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute<void>(
        builder: (_) => TransferDetailsScreen.fromOutcome(
          outcome,
          service: _transferService,
        ),
      ),
    );
  }

  Widget _confirmLine(String label, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 5),
    child: Row(
      children: [
        Expanded(child: Text(value, textAlign: TextAlign.left)),
        const SizedBox(width: 12),
        Text(label, style: const TextStyle(fontWeight: FontWeight.bold)),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text(
          'إصدار حوالة',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: Form(
        key: formKey,
        // Not a lazy list: the pending card must stay alive while scrolled away.
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              PendingTransfersCard(
                service: _transferService,
                filter: (operation) =>
                    operation.type == TransferOperationType.create,
                onSettled: _showIssued,
                onChanged: (operations) => setState(
                  () => _blocked = operations == null || operations.isNotEmpty,
                ),
              ),
              Text(
                'بيانات المرسل',
                textAlign: TextAlign.right,
                style: TextStyle(
                  color: context.colors.ink,
                  fontSize: 17,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 12),

              // اختيار المرسل المسجل
              field(
                'اسم المرسل (زبون مسجل)',
                sender,
                hint: 'اختيار زبون من قاعدة البيانات',
                readOnly: true,
                onTap: _selectSender,
              ),

              field(
                'مدينة المرسل',
                senderCity,
                hint: 'تُملأ من بيانات الزبون',
                readOnly: true,
                required: false,
              ),

              Text(
                'بيانات المستفيد',
                textAlign: TextAlign.right,
                style: TextStyle(
                  color: context.colors.ink,
                  fontSize: 17,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 12),

              field(
                'اسم المستفيد',
                recipient,
                hint: 'اختيار مستفيد مسجل لهذا الزبون',
                readOnly: true,
                onTap: _selectBeneficiary,
              ),

              field(
                'مدينة المستفيد',
                recipientCity,
                hint: 'تُملأ من بيانات المستفيد',
                readOnly: true,
                required: false,
              ),

              field(
                'هاتف المستفيد',
                recipientPhone,
                hint: 'يُملأ من بيانات المستفيد',
                readOnly: true,
                required: false,
              ),

              const Text(
                'فرع الاستلام',
                textAlign: TextAlign.right,
                style: TextStyle(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 7),
              if (_branchesLoading) const LinearProgressIndicator(),
              if (_branchLoadError != null)
                ListTile(
                  title: Text(
                    _branchLoadError!,
                    textDirection: TextDirection.rtl,
                  ),
                  trailing: IconButton(
                    onPressed: _loadBranches,
                    icon: const Icon(Icons.refresh),
                  ),
                ),
              ValueListenableBuilder<List<BranchRecord>>(
                valueListenable: BranchDirectory.records,
                builder: (context, branches, _) {
                  final activeBranches = branches
                      .where((branch) => branch.active)
                      .toList();
                  return DropdownButtonFormField<int>(
                    initialValue: receivingBranchId,
                    isExpanded: true,
                    decoration: decoration(
                      'اختر الفرع الذي سيستلم منه المستفيد',
                    ),
                    items: activeBranches
                        .map(
                          (branch) => DropdownMenuItem<int>(
                            value: branch.id,
                            child: Text(
                              branch.name,
                              textAlign: TextAlign.right,
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (value) =>
                        setState(() => receivingBranchId = value),
                    validator: (value) =>
                        value == null ||
                            !activeBranches.any((b) => b.id == value)
                        ? 'يجب تحديد فرع استلام نشط'
                        : null,
                  );
                },
              ),
              const SizedBox(height: 17),
              Text(
                'تُحمّل الفروع النشطة من Backend. اختيار الفرع لا يمنع الصرف من فرع آخر مخوّل.',
                textAlign: TextAlign.right,
                style: TextStyle(fontSize: 11, color: context.colors.muted),
              ),
              const SizedBox(height: 17),

              Text(
                'تفاصيل الحوالة',
                textAlign: TextAlign.right,
                style: TextStyle(
                  color: context.colors.ink,
                  fontSize: 17,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 12),

              if (_currencyLoadError != null)
                ListTile(
                  title: Text(
                    _currencyLoadError!,
                    textDirection: TextDirection.rtl,
                  ),
                  trailing: IconButton(
                    onPressed: _loadCurrencies,
                    icon: const Icon(Icons.refresh),
                  ),
                ),
              DropdownButtonFormField<int>(
                // Rebuilt once the currencies arrive to pick up the default.
                key: ValueKey('currency-${_currencies.length}'),
                initialValue: _currencyId,
                isExpanded: true,
                decoration: decoration('العملة'),
                items: [
                  for (final currency in _currencies)
                    DropdownMenuItem<int>(
                      value: currency.id,
                      enabled: currency.available,
                      child: Text(
                        currency.available
                            ? currency.code
                            : '${currency.code} (غير مفعّلة محاسبياً)',
                        style: currency.available
                            ? null
                            : TextStyle(color: context.colors.muted),
                      ),
                    ),
                ],
                onChanged: (value) => setState(() => _currencyId = value),
                validator: (value) => value == null ? 'اختر العملة' : null,
              ),

              const SizedBox(height: 17),

              _moneyField(
                'المبلغ',
                amount,
                (cents) => cents <= 0 ? 'أدخل مبلغاً صحيحاً أكبر من صفر' : null,
              ),

              if (_currency?.feeType == null)
                _moneyField('العمولة', fee, (_) => null),

              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: context.colors.surface,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  children: [
                    _line('المبلغ', formatCents(_amountCents)),
                    _line('العمولة', formatCents(_feeCents)),
                    const Divider(),
                    _line(
                      'الإجمالي $_currencyCode',
                      formatCents(_amountCents + _feeCents),
                      bold: true,
                    ),
                  ],
                ),
              ),

              const SizedBox(height: 10),

              Text(
                _currency?.feeType == null
                    ? 'لم يحدد مدير الفرع عمولة لهذه العملة، فأدخلها يدوياً.'
                    : 'العمولة كما حددها مدير الفرع — ${_currency!.feeLabel}',
                key: const ValueKey('fee-rule'),
                textAlign: TextAlign.center,
                style: TextStyle(color: context.colors.muted, fontSize: 12),
              ),

              const SizedBox(height: 20),

              SizedBox(
                height: 52,
                child: ElevatedButton(
                  key: const ValueKey('issue-button'),
                  onPressed: _submitting || _blocked ? null : submit,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.gold,
                    foregroundColor: Colors.black,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(10),
                    ),
                  ),
                  child: _submitting
                      ? const SizedBox(
                          width: 22,
                          height: 22,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text(
                          'إصدار الحوالة',
                          style: TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 17,
                          ),
                        ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _line(String label, String value, {bool bold = false}) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(
            value,
            style: TextStyle(
              fontWeight: bold ? FontWeight.bold : FontWeight.normal,
            ),
          ),
          Text(
            label,
            style: TextStyle(
              fontWeight: bold ? FontWeight.bold : FontWeight.normal,
            ),
          ),
        ],
      ),
    );
  }
}

class _NewBeneficiaryDialog extends StatefulWidget {
  const _NewBeneficiaryDialog({
    required this.service,
    required this.customerId,
  });

  final CustomerService service;
  final int customerId;

  @override
  State<_NewBeneficiaryDialog> createState() => _NewBeneficiaryDialogState();
}

class _NewBeneficiaryDialogState extends State<_NewBeneficiaryDialog> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _city = TextEditingController();
  final _phone = TextEditingController();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _city.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_saving) return;
    final values = [_name, _city, _phone].map((c) => c.text.trim()).toList();
    if (values[0].isEmpty || values[1].isEmpty) {
      setState(() => _error = 'اسم المستفيد والمدينة مطلوبان.');
      return;
    }
    if (!_form.currentState!.validate()) {
      setState(() => _error = null);
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final created = await widget.service.createBeneficiary(
        widget.customerId,
        {
          'full_name_ar': values[0],
          'city': values[1],
          'phone': values[2].isEmpty ? null : values[2],
        },
      );
      if (mounted) Navigator.pop(context, created);
    } on ApiClientException catch (error) {
      if (mounted) setState(() => _error = describeApiError(error));
    } catch (error) {
      if (mounted) setState(() => _error = errorMessage(error));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('مستفيد جديد'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _name,
            decoration: const InputDecoration(labelText: 'اسم المستفيد'),
          ),
          TextField(
            controller: _city,
            decoration: const InputDecoration(labelText: 'المدينة'),
          ),
          Form(
            key: _form,
            child: PhoneNumberField(
              controller: _phone,
              required: false,
              decoration: const InputDecoration(
                labelText: 'رقم المحمول (اختياري)',
              ),
            ),
          ),
          if (_error != null)
            Text(_error!, style: TextStyle(color: context.colors.danger)),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: _saving ? null : () => Navigator.pop(context),
        child: const Text('إلغاء'),
      ),
      TextButton(onPressed: _saving ? null : _save, child: const Text('حفظ')),
    ],
  );
}
