import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'session_context.dart';
import 'services/branch_service.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class FinanceScreen extends StatelessWidget {
  const FinanceScreen({super.key});
  static const actions = <(String, IconData, String)>[
    ('قائمة السندات', Icons.receipt_long_outlined, 'list'),
    ('إضافة سند قيد', Icons.account_tree_outlined, 'journal'),
    ('إضافة سند قبض', Icons.call_received, 'receipt'),
    ('إضافة سند صرف', Icons.call_made, 'payment'),
    ('دفع مصاريف من الصندوق', Icons.payments_outlined, 'expense'),
    ('دفع الضرائب من الصندوق', Icons.account_balance_outlined, 'tax'),
    ('كشف حساب', Icons.manage_search, 'statement'),
    ('الأرباح والخسائر اليومية', Icons.bar_chart, 'profit'),
    ('الأرصدة الافتتاحية', Icons.lock_outline, 'opening'),
  ];
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('المالية'),
      centerTitle: true,
      backgroundColor: _navy,
      foregroundColor: Colors.white,
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const _Notice(
          'النماذج للمعاينة والفحص فقط. لا يتم حفظ أو ترحيل حركات مالية دون Backend وصلاحيات معتمدة.',
        ),
        for (final a in actions)
          Card(
            child: ListTile(
              leading: Icon(a.$2, color: _navy),
              title: Text(a.$1, textAlign: TextAlign.right),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => FinanceDetailScreen(title: a.$1, kind: a.$3),
                ),
              ),
            ),
          ),
      ],
    ),
  );
}

class _Notice extends StatelessWidget {
  final String message;
  const _Notice(this.message);
  @override
  Widget build(BuildContext context) => Card(
    color: const Color(0xFFFFF5D7),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Text(message, textAlign: TextAlign.right),
    ),
  );
}

class FinanceDetailScreen extends StatefulWidget {
  final String title, kind;
  const FinanceDetailScreen({
    super.key,
    required this.title,
    required this.kind,
  });
  @override
  State<FinanceDetailScreen> createState() => _FinanceDetailScreenState();
}

class _JournalLine {
  String side = 'مدين';
  String currency = 'ILS';
  final account = TextEditingController();
  final amount = TextEditingController();
  void dispose() {
    account.dispose();
    amount.dispose();
  }
}

class _FinanceDetailScreenState extends State<FinanceDetailScreen> {
  final _form = GlobalKey<FormState>();
  final Map<String, TextEditingController> _fields = {};
  final List<_JournalLine> _lines = [
    _JournalLine(),
    _JournalLine()..side = 'دائن',
  ];
  DateTime? from, to;
  DateTime openingDate = DateTime.now();
  int? openingBranch, profitBranch;
  String? _branchLoadError;
  String openingTarget = 'الخزنة الداخلية';
  final List<String> openingCurrencies = ['ILS', 'USD', 'JOD'];
  static const supportedCurrencies = ['ILS', 'USD', 'JOD', 'EUR'];
  String type = 'الكل',
      currency = 'ILS',
      purpose = 'إيداع زبون',
      expense = 'كهرباء',
      paymentMethod = 'نقداً';
  @override
  void initState() {
    super.initState();
    _loadBranches();
    if (widget.kind == 'payment') purpose = 'سحب زبون';
    if (widget.kind == 'profit') {
      from = DateTime.now();
      to = from;
    }
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(force: true);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = error.toString());
    }
  }

  static const types = [
    'الكل',
    'شراء عملات',
    'بيع عملات',
    'تعاملات سريعة',
    'تعاملات نقدية',
    'سند قبض',
    'سند صرف',
    'سند قيد',
    'دفع مصاريف',
    'دفع ضرائب',
    'تحويل بين الحسابات',
    'حوالات مالية',
  ];
  static const expenses = [
    'كهرباء',
    'مياه',
    'إنترنت واتصالات',
    'إيجار المكتب',
    'رواتب الموظفين',
    'مكافآت وحوافز',
    'قرطاسية وأدوات مكتبية',
    'مواد تنظيف',
    'صيانة أجهزة الكمبيوتر',
    'صيانة الطابعات',
    'صيانة المكتب',
    'شراء أجهزة ومعدات',
    'أثاث وتجهيزات',
    'نقل ومواصلات',
    'وقود ومحروقات',
    'ضيافة ومشروبات',
    'رسوم بنكية',
    'رسوم حكومية وتراخيص',
    'تسويق وإعلانات',
    'اشتراكات البرامج',
    'أمن وحراسة',
    'مصاريف متنوعة',
  ];
  TextEditingController ctrl(String key) =>
      _fields.putIfAbsent(key, TextEditingController.new);
  static final numberFormat = <TextInputFormatter>[
    FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
    TextInputFormatter.withFunction(
      (oldV, newV) =>
          RegExp(r'^\d*(\.\d{0,2})?$').hasMatch(newV.text) ? newV : oldV,
    ),
  ];
  @override
  void dispose() {
    for (final c in _fields.values) {
      c.dispose();
    }
    for (final l in _lines) {
      l.dispose();
    }
    super.dispose();
  }

  Widget field(
    String label,
    String key, {
    bool required = true,
    bool numeric = false,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: TextFormField(
      controller: ctrl(key),
      textAlign: TextAlign.right,
      keyboardType: numeric
          ? const TextInputType.numberWithOptions(decimal: true)
          : TextInputType.text,
      inputFormatters: numeric ? numberFormat : null,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: Colors.white,
      ),
      validator: (v) {
        if (required && (v == null || v.trim().isEmpty))
          return 'هذا الحقل مطلوب';
        if (numeric &&
            v != null &&
            v.isNotEmpty &&
            ((double.tryParse(v) ?? 0) <= 0))
          return 'أدخل مبلغاً أكبر من صفر';
        return null;
      },
    ),
  );
  Widget readonly(String label, String value) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: InputDecorator(
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: const Color(0xFFEAEFF5),
        suffixIcon: const Icon(Icons.lock_outline, size: 18),
      ),
      child: Text(value, textAlign: TextAlign.right),
    ),
  );
  Widget contextFields({bool cashbox = true}) => Column(
    children: [
      readonly(
        'الفرع (تلقائي من الجلسة)',
        FinExSession.hasVerifiedBranch
            ? '${FinExSession.branchName} (${FinExSession.branchId})'
            : 'غير محدد — يتطلب تسجيل دخول مرتبطاً بالخادم',
      ),
      if (cashbox)
        readonly(
          'الصندوق النشط (تلقائي)',
          FinExSession.hasActiveCashbox
              ? '${FinExSession.cashboxName ?? 'صندوق'} (${FinExSession.cashboxId})'
              : 'غير محدد — يتطلب صندوقاً نشطاً من الخادم',
        ),
    ],
  );
  Widget dropdown(
    String label,
    String value,
    List<String> choices,
    ValueChanged<String> onChange,
  ) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: DropdownButtonFormField<String>(
      initialValue: choices.contains(value) ? value : null,
      isExpanded: true,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
        filled: true,
        fillColor: Colors.white,
      ),
      items: choices
          .toSet()
          .map((s) => DropdownMenuItem(value: s, child: Text(s)))
          .toList(),
      onChanged: (v) {
        if (v != null) setState(() => onChange(v));
      },
    ),
  );
  Widget currencyPicker() => dropdown('العملة', currency, const [
    'ILS',
    'USD',
    'JOD',
    'EUR',
  ], (v) => currency = v);
  String fmt(DateTime? d) => d == null
      ? 'اختر التاريخ'
      : '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
  Future<void> pickDate(bool start) async {
    final chosen = await showDatePicker(
      context: context,
      initialDate: (start ? from : to) ?? DateTime.now(),
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (chosen != null && mounted)
      setState(() {
        if (start) {
          from = chosen;
        } else {
          to = chosen;
        }
      });
  }

  Widget dateFilters() => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Row(
      children: [
        Expanded(
          child: OutlinedButton(
            onPressed: () => pickDate(true),
            child: Text('من: ${fmt(from)}'),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: OutlinedButton(
            onPressed: () => pickDate(false),
            child: Text('إلى: ${fmt(to)}'),
          ),
        ),
      ],
    ),
  );
  Widget archive() => Column(
    children: [
      const _Notice(
        'الأرشيف الموحد يشمل الشراء والبيع والسريع والنقدي والقبض والصرف والقيد والمصاريف والحوالات. تظهر النتائج الحقيقية بعد ربط API.',
      ),
      dropdown('نوع الحركة', type, types, (v) => type = v),
      dateFilters(),
      field('رقم السند أو العملية (اختياري)', 'reference', required: false),
      SizedBox(
        width: double.infinity,
        child: ElevatedButton.icon(
          onPressed: () {
            if (from != null && to != null && from!.isAfter(to!)) {
              message('تاريخ البداية يجب أن يسبق تاريخ النهاية');
              return;
            }
            message(
              'الفلاتر جاهزة، لكن الأرشيف الحقيقي غير متصل بقاعدة البيانات بعد.',
            );
          },
          icon: const Icon(Icons.search),
          label: const Text('عرض الحركات'),
          style: ElevatedButton.styleFrom(
            backgroundColor: _gold,
            foregroundColor: _navy,
          ),
        ),
      ),
      const SizedBox(height: 22),
      const Center(child: Text('لا توجد بيانات محمّلة من الخادم حالياً')),
    ],
  );
  Widget voucher(bool receipt) => Column(
    children: [
      const _Notice(
        'يتم إنشاء رقم السند وتسجيل حركة الصندوق والقيد ومنع التكرار من الخادم عند الترحيل فقط.',
      ),
      if (!receipt)
        const _Notice(
          'يُتحقق من رصيد الزبون والصندوق من الخادم. إذا تجاوز مبلغ السحب رصيد الزبون، يلزم طلب موافقة المدير قبل الصرف.',
        ),
      contextFields(),
      field('الزبون المسجل (اختيار من API لاحقاً)', 'customer'),
      currencyPicker(),
      field('المبلغ', 'amount', numeric: true),
      dropdown(
        'غرض السند',
        purpose,
        receipt
            ? const ['إيداع زبون', 'تسوية ذمة مدينة']
            : const ['سحب زبون', 'سلفة دائنة'],
        (v) => purpose = v,
      ),
      field('البيان / الملاحظات (اختياري)', 'description', required: false),
    ],
  );
  Widget expenseForm(bool tax) => Column(
    children: [
      const _Notice(
        'الحسابات المحاسبية تُربط من Backend؛ شراء أصل ثابت يجب أن يُسجل في حساب الأصول المناسب وليس مصروفاً عادياً.',
      ),
      contextFields(cashbox: paymentMethod == 'نقداً'),
      if (!tax) dropdown('نوع المصروف', expense, expenses, (v) => expense = v),
      if (tax) field('نوع الضريبة / الحساب', 'tax_account'),
      currencyPicker(),
      field('المبلغ', 'amount', numeric: true),
      dropdown('طريقة الدفع', paymentMethod, const [
        'نقداً',
        'بنك',
        'أخرى',
      ], (v) => paymentMethod = v),
      field('البيان / الملاحظات (اختياري)', 'description', required: false),
    ],
  );
  Widget journal() => Column(
    children: [
      const _Notice(
        'سند القيد يدعم عدة أسطر مدينة ودائنة. التوازن يُفحص مبدئياً هنا، والتحقق والترحيل النهائيان من Backend.',
      ),
      contextFields(cashbox: false),
      field('البيان', 'description'),
      for (var i = 0; i < _lines.length; i++)
        Card(
          key: ObjectKey(_lines[i]),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              children: [
                Row(
                  children: [
                    Text(
                      'السطر ${i + 1}',
                      style: const TextStyle(fontWeight: FontWeight.bold),
                    ),
                    const Spacer(),
                    if (_lines.length > 2)
                      IconButton(
                        onPressed: () =>
                            setState(() => _lines.removeAt(i).dispose()),
                        icon: const Icon(Icons.delete_outline),
                      ),
                  ],
                ),
                dropdown('الطرف', _lines[i].side, const [
                  'مدين',
                  'دائن',
                ], (v) => _lines[i].side = v),
                TextFormField(
                  controller: _lines[i].account,
                  decoration: const InputDecoration(
                    labelText: 'الحساب المحاسبي (account_id)',
                    border: OutlineInputBorder(),
                  ),
                  validator: (v) =>
                      v == null || v.trim().isEmpty ? 'اختر الحساب' : null,
                ),
                const SizedBox(height: 10),
                dropdown('عملة السطر', _lines[i].currency, const [
                  'ILS',
                  'USD',
                  'JOD',
                  'EUR',
                ], (v) => _lines[i].currency = v),
                TextFormField(
                  controller: _lines[i].amount,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                  inputFormatters: numberFormat,
                  decoration: const InputDecoration(
                    labelText: 'المبلغ',
                    border: OutlineInputBorder(),
                  ),
                  validator: (v) => (double.tryParse(v ?? '') ?? 0) <= 0
                      ? 'أدخل مبلغاً صحيحاً'
                      : null,
                ),
              ],
            ),
          ),
        ),
      OutlinedButton.icon(
        onPressed: () => setState(() => _lines.add(_JournalLine())),
        icon: const Icon(Icons.add),
        label: const Text('إضافة سطر قيد'),
      ),
    ],
  );
  Widget branchPicker({
    required bool opening,
  }) => ValueListenableBuilder<List<BranchRecord>>(
    valueListenable: BranchDirectory.records,
    builder: (context, branches, _) {
      final active = branches.where((b) => b.active).toList();
      final selected = opening ? openingBranch : profitBranch;
      return Column(
        children: [
          if (_branchLoadError != null)
            ListTile(
              title: Text(_branchLoadError!, textDirection: TextDirection.rtl),
              trailing: IconButton(
                onPressed: _loadBranches,
                icon: const Icon(Icons.refresh),
              ),
            ),
          DropdownButtonFormField<int>(
            key: ValueKey('branch-$opening-$selected'),
            initialValue: active.any((b) => b.id == selected)
                ? selected
                : (opening ? null : -1),
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'الفرع',
              border: OutlineInputBorder(),
            ),
            items: [
              if (!opening)
                const DropdownMenuItem(value: -1, child: Text('جميع الفروع')),
              ...active.map(
                (b) => DropdownMenuItem(value: b.id, child: Text(b.name)),
              ),
            ],
            onChanged: (v) => setState(() {
              if (opening) {
                openingBranch = v;
              } else {
                profitBranch = v;
              }
            }),
            validator: opening ? (v) => v == null ? 'اختر الفرع' : null : null,
          ),
          if (active.isEmpty) const Text('لا توجد فروع نشطة متاحة.'),
          const SizedBox(height: 12),
        ],
      );
    },
  );
  Widget openingForm() {
    if (!FinExSession.hasPermission('manage_cashboxes'))
      return const _Notice('الأرصدة الافتتاحية للمدير المخوّل فقط.');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const _Notice(
          'معاينة فقط. الأرصدة الافتتاحية لا تُعد إيراداً. الأموال المنقولة من خزنة قائمة تُسجل كتحويل داخلي ولا تُضاف مرة أخرى.',
        ),
        branchPicker(opening: true),
        dropdown('نوع الحساب', openingTarget, const [
          'الخزنة الداخلية',
          'صندوق الموظف',
        ], (v) => openingTarget = v),
        if (openingTarget == 'صندوق الموظف')
          field('اسم الصندوق (اختيار من الخادم لاحقاً)', 'opening_box'),
        OutlinedButton.icon(
          onPressed: () async {
            final d = await showDatePicker(
              context: context,
              initialDate: openingDate,
              firstDate: DateTime(2020),
              lastDate: DateTime(2100),
            );
            if (d != null && mounted) setState(() => openingDate = d);
          },
          icon: const Icon(Icons.calendar_today),
          label: Text('تاريخ الرصيد: ${fmt(openingDate)}'),
        ),
        const SizedBox(height: 12),
        for (final c in openingCurrencies)
          Row(
            key: ValueKey(c),
            children: [
              SizedBox(width: 48, child: Text(c)),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: TextFormField(
                    controller: ctrl('opening_$c'),
                    keyboardType: const TextInputType.numberWithOptions(
                      decimal: true,
                    ),
                    inputFormatters: numberFormat,
                    decoration: const InputDecoration(
                      labelText: 'الرصيد الافتتاحي',
                      border: OutlineInputBorder(),
                    ),
                    validator: (v) {
                      final n = double.tryParse(v ?? '');
                      return n == null || !n.isFinite || n < 0
                          ? 'أدخل رصيداً غير سالب'
                          : null;
                    },
                  ),
                ),
              ),
              IconButton(
                onPressed: openingCurrencies.length == 1
                    ? null
                    : () => setState(() {
                        openingCurrencies.remove(c);
                        ctrl('opening_$c').clear();
                      }),
                icon: const Icon(Icons.delete_outline),
              ),
            ],
          ),
        OutlinedButton.icon(
          onPressed: openingCurrencies.length == supportedCurrencies.length
              ? null
              : () => setState(
                  () => openingCurrencies.add(
                    supportedCurrencies.firstWhere(
                      (c) => !openingCurrencies.contains(c),
                    ),
                  ),
                ),
          icon: const Icon(Icons.add),
          label: const Text('إضافة عملة'),
        ),
        field('البيان / الملاحظات', 'opening_note', required: false),
        ElevatedButton.icon(
          onPressed: () {
            if (!_form.currentState!.validate()) return;
            message(
              'تم فحص البيانات فقط. الاعتماد والترحيل يتطلبان Backend وصلاحيات موثقة.',
            );
          },
          icon: const Icon(Icons.fact_check_outlined),
          label: const Text('فحص الأرصدة (بدون حفظ)'),
          style: ElevatedButton.styleFrom(
            backgroundColor: _gold,
            foregroundColor: _navy,
          ),
        ),
      ],
    );
  }

  Widget profitForm() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      const _Notice(
        'الأرباح والخسائر تُحسب من القيود المحاسبية المرحّلة بالدولار الأمريكي USD. لا تُعد التحويلات الداخلية أو أرصدة الزبائن أرباحاً.',
      ),
      if (FinExSession.isManager)
        branchPicker(opening: false)
      else
        contextFields(cashbox: false),
      dateFilters(),
      ElevatedButton.icon(
        onPressed: () {
          if (from == null || to == null || from!.isAfter(to!)) {
            message('اختر فترة زمنية صحيحة');
            return;
          }
          message(
            'التقرير جاهز للربط. لا توجد نتائج محاسبية من الخادم حالياً.',
          );
        },
        icon: const Icon(Icons.search),
        label: const Text('عرض التقرير'),
        style: ElevatedButton.styleFrom(
          backgroundColor: _gold,
          foregroundColor: _navy,
        ),
      ),
      const SizedBox(height: 12),
      for (final label in [
        'إجمالي الإيرادات',
        'إجمالي المصاريف والخسائر',
        'صافي الربح أو الخسارة',
      ])
        Card(
          child: ListTile(
            title: Text(label, textAlign: TextAlign.right),
            subtitle: const Text('USD — غير متاح', textAlign: TextAlign.right),
          ),
        ),
      const SizedBox(height: 12),
      const Text(
        'تفاصيل الأرباح والخسائر',
        style: TextStyle(fontWeight: FontWeight.bold),
        textAlign: TextAlign.right,
      ),
      for (final label in [
        'أرباح الصرافة',
        'عمولات الحوالات',
        'خسائر الصرافة',
        'المصاريف التشغيلية',
        'مصروف الضرائب المعترف به',
      ])
        ListTile(
          title: Text(label, textAlign: TextAlign.right),
          leading: const Text('—'),
        ),
    ],
  );
  bool balanced() {
    final totals = <String, List<int>>{};
    for (final l in _lines) {
      final cents = ((double.tryParse(l.amount.text) ?? 0) * 100).round();
      final t = totals.putIfAbsent(l.currency, () => [0, 0]);
      t[l.side == 'مدين' ? 0 : 1] += cents;
    }
    return totals.isNotEmpty &&
        totals.values.every((v) => v[0] == v[1] && v[0] > 0);
  }

  void message(String s) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(s)));
  @override
  Widget build(BuildContext context) {
    final kind = widget.kind;
    final report = ['list', 'statement', 'profit'].contains(kind);
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: Text(widget.title),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (kind == 'list') archive(),
            if (kind == 'receipt' || kind == 'payment')
              voucher(kind == 'receipt'),
            if (kind == 'expense' || kind == 'tax') expenseForm(kind == 'tax'),
            if (kind == 'journal') journal(),
            if (kind == 'statement') ...[
              const _Notice(
                'كشف حساب الزبون يشمل القبض والصرف والحوالات والصرافة المرتبطة به. النتائج والأرصدة من الخادم.',
              ),
              field('الزبون المسجل (اختيار من API لاحقاً)', 'account'),
              dropdown('العملة', type == 'الكل' ? 'جميع العملات' : type, const [
                'جميع العملات',
                'ILS',
                'USD',
                'JOD',
                'EUR',
              ], (v) => type = v),
              dateFilters(),
              ElevatedButton.icon(
                onPressed: () {
                  if (!_form.currentState!.validate()) return;
                  if (from != null && to != null && from!.isAfter(to!)) {
                    message('تاريخ البداية يجب أن يسبق تاريخ النهاية');
                    return;
                  }
                  message('البحث جاهز للربط مع Backend.');
                },
                icon: const Icon(Icons.search),
                label: const Text('عرض كشف الحساب'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: _gold,
                  foregroundColor: _navy,
                ),
              ),
            ],
            if (kind == 'profit') profitForm(),
            if (kind == 'opening') openingForm(),
            if (!report && kind != 'opening') ...[
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: _gold,
                    foregroundColor: _navy,
                    minimumSize: const Size.fromHeight(50),
                  ),
                  onPressed: () {
                    if (!_form.currentState!.validate()) return;
                    if (kind == 'journal' && !balanced()) {
                      message(
                        'القيد غير متوازن: يجب تساوي المدين والدائن لكل عملة',
                      );
                      return;
                    }
                    if (!FinExSession.hasVerifiedBranch) {
                      message(
                        'البيانات صحيحة مبدئياً، لكن الفرع غير موثّق من Backend. لا يمكن الحفظ.',
                      );
                      return;
                    }
                    if ([
                          'receipt',
                          'payment',
                          'expense',
                          'tax',
                        ].contains(kind) &&
                        paymentMethod == 'نقداً' &&
                        !FinExSession.hasActiveCashbox) {
                      message(
                        'لا يوجد صندوق نشط موثّق لهذه الجلسة. لا يمكن الحفظ.',
                      );
                      return;
                    }
                    message(
                      'اجتاز النموذج الفحص الأولي. الحفظ والترحيل غير مفعّلين قبل ربط Backend.',
                    );
                  },
                  icon: const Icon(Icons.fact_check_outlined),
                  label: const Text('فحص البيانات (بدون حفظ)'),
                ),
              ),
            ],
            if (report && kind != 'list') ...[
              const SizedBox(height: 18),
              const Center(
                child: Text('لا توجد بيانات محمّلة من الخادم حالياً'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
