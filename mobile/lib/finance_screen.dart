import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'session_context.dart';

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
    ('الرصيد الافتتاحي لبداية السنة', Icons.lock_outline, 'opening'),
  ];
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('المالية'), centerTitle: true, backgroundColor: _navy, foregroundColor: Colors.white),
    body: ListView(padding: const EdgeInsets.all(16), children: [
      const _Notice('النماذج للمعاينة والفحص فقط. لا يتم حفظ أو ترحيل حركات مالية دون Backend وصلاحيات معتمدة.'),
      for (final a in actions) Card(child: ListTile(
        leading: Icon(a.$2, color: _navy), title: Text(a.$1, textAlign: TextAlign.right),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => FinanceDetailScreen(title: a.$1, kind: a.$3))),
      )),
    ]),
  );
}

class _Notice extends StatelessWidget {
  final String message;
  const _Notice(this.message);
  @override
  Widget build(BuildContext context) => Card(color: const Color(0xFFFFF5D7), child: Padding(
    padding: const EdgeInsets.all(14), child: Text(message, textAlign: TextAlign.right)));
}

class FinanceDetailScreen extends StatefulWidget {
  final String title, kind;
  const FinanceDetailScreen({super.key, required this.title, required this.kind});
  @override
  State<FinanceDetailScreen> createState() => _FinanceDetailScreenState();
}

class _JournalLine {
  String side = 'مدين';
  String currency = 'ILS';
  final account = TextEditingController();
  final amount = TextEditingController();
  void dispose() { account.dispose(); amount.dispose(); }
}

class _FinanceDetailScreenState extends State<FinanceDetailScreen> {
  final _form = GlobalKey<FormState>();
  final Map<String, TextEditingController> _fields = {};
  final List<_JournalLine> _lines = [_JournalLine(), _JournalLine()..side = 'دائن'];
  DateTime? from, to;
  String type = 'الكل', currency = 'ILS', purpose = 'إيداع زبون', expense = 'كهرباء', paymentMethod = 'نقداً';
  static const types = ['الكل','شراء عملات','بيع عملات','تعاملات سريعة','تعاملات نقدية','سند قبض','سند صرف','سند قيد','دفع مصاريف','دفع ضرائب','تحويل بين الحسابات','حوالات مالية'];
  static const expenses = ['كهرباء','مياه','إنترنت واتصالات','إيجار المكتب','رواتب الموظفين','مكافآت وحوافز','قرطاسية وأدوات مكتبية','مواد تنظيف','صيانة أجهزة الكمبيوتر','صيانة الطابعات','صيانة المكتب','شراء أجهزة ومعدات','أثاث وتجهيزات','نقل ومواصلات','وقود ومحروقات','ضيافة ومشروبات','رسوم بنكية','رسوم حكومية وتراخيص','تسويق وإعلانات','اشتراكات البرامج','أمن وحراسة','مصاريف متنوعة'];
  TextEditingController ctrl(String key) => _fields.putIfAbsent(key, TextEditingController.new);
  static final numberFormat = <TextInputFormatter>[
    FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
    TextInputFormatter.withFunction((oldV, newV) => RegExp(r'^\d*(\.\d{0,2})?$').hasMatch(newV.text) ? newV : oldV),
  ];
  @override
  void dispose() { for (final c in _fields.values) { c.dispose(); } for (final l in _lines) { l.dispose(); } super.dispose(); }
  Widget field(String label, String key, {bool required = true, bool numeric = false}) => Padding(
    padding: const EdgeInsets.only(bottom: 12), child: TextFormField(
      controller: ctrl(key), textAlign: TextAlign.right,
      keyboardType: numeric ? const TextInputType.numberWithOptions(decimal: true) : TextInputType.text,
      inputFormatters: numeric ? numberFormat : null,
      decoration: InputDecoration(labelText: label, border: const OutlineInputBorder(), filled: true, fillColor: Colors.white),
      validator: (v) {
        if (required && (v == null || v.trim().isEmpty)) return 'هذا الحقل مطلوب';
        if (numeric && v != null && v.isNotEmpty && ((double.tryParse(v) ?? 0) <= 0)) return 'أدخل مبلغاً أكبر من صفر';
        return null;
      },
    ));
  Widget readonly(String label, String value) => Padding(padding: const EdgeInsets.only(bottom: 12),
    child: InputDecorator(decoration: InputDecoration(labelText: label, border: const OutlineInputBorder(),
      filled: true, fillColor: const Color(0xFFEAEFF5), suffixIcon: const Icon(Icons.lock_outline, size: 18)),
      child: Text(value, textAlign: TextAlign.right)));
  Widget contextFields({bool cashbox = true}) => Column(children: [
    readonly('الفرع (تلقائي من الجلسة)', FinExSession.hasVerifiedBranch ? '${FinExSession.branchName} (${FinExSession.branchId})' : 'غير محدد — يتطلب تسجيل دخول مرتبطاً بالخادم'),
    if (cashbox) readonly('الصندوق النشط (تلقائي)', FinExSession.hasActiveCashbox ? '${FinExSession.cashboxName ?? 'صندوق'} (${FinExSession.cashboxId})' : 'غير محدد — يتطلب صندوقاً نشطاً من الخادم'),
  ]);
  Widget dropdown(String label, String value, List<String> choices, ValueChanged<String> onChange) => Padding(
    padding: const EdgeInsets.only(bottom: 12), child: DropdownButtonFormField<String>(
      initialValue: value, isExpanded: true,
      decoration: InputDecoration(labelText: label, border: const OutlineInputBorder(), filled: true, fillColor: Colors.white),
      items: choices.map((s) => DropdownMenuItem(value: s, child: Text(s))).toList(),
      onChanged: (v) { if (v != null) setState(() => onChange(v)); },
    ));
  Widget currencyPicker() => dropdown('العملة', currency, const ['ILS','USD','JOD','EUR'], (v) => currency = v);
  String fmt(DateTime? d) => d == null ? 'اختر التاريخ' : '${d.year}-${d.month.toString().padLeft(2,'0')}-${d.day.toString().padLeft(2,'0')}';
  Future<void> pickDate(bool start) async {
    final chosen = await showDatePicker(context: context, initialDate: (start ? from : to) ?? DateTime.now(), firstDate: DateTime(2020), lastDate: DateTime(2100));
    if (chosen != null && mounted) setState(() { if (start) { from = chosen; } else { to = chosen; } });
  }
  Widget dateFilters() => Padding(padding: const EdgeInsets.only(bottom: 12), child: Row(children: [
    Expanded(child: OutlinedButton(onPressed: () => pickDate(true), child: Text('من: ${fmt(from)}'))),
    const SizedBox(width: 8), Expanded(child: OutlinedButton(onPressed: () => pickDate(false), child: Text('إلى: ${fmt(to)}'))),
  ]));
  Widget archive() => Column(children: [
    const _Notice('الأرشيف الموحد يشمل الشراء والبيع والسريع والنقدي والقبض والصرف والقيد والمصاريف والحوالات. تظهر النتائج الحقيقية بعد ربط API.'),
    dropdown('نوع الحركة', type, types, (v) => type = v), dateFilters(),
    field('رقم السند أو العملية (اختياري)', 'reference', required: false),
    SizedBox(width: double.infinity, child: ElevatedButton.icon(onPressed: () {
      if (from != null && to != null && from!.isAfter(to!)) { message('تاريخ البداية يجب أن يسبق تاريخ النهاية'); return; }
      message('الفلاتر جاهزة، لكن الأرشيف الحقيقي غير متصل بقاعدة البيانات بعد.');
    }, icon: const Icon(Icons.search), label: const Text('عرض الحركات'),
      style: ElevatedButton.styleFrom(backgroundColor: _gold, foregroundColor: _navy))),
    const SizedBox(height: 22), const Center(child: Text('لا توجد بيانات محمّلة من الخادم حالياً')),
  ]);
  Widget voucher(bool receipt) => Column(children: [
    const _Notice('يتم إنشاء رقم السند وتسجيل حركة الصندوق والقيد ومنع التكرار من الخادم عند الترحيل فقط.'),
    contextFields(), field('الزبون المسجل (اختيار من API لاحقاً)', 'customer'), currencyPicker(),
    field('المبلغ', 'amount', numeric: true),
    dropdown('غرض السند', purpose, receipt ? const ['إيداع زبون','تسوية ذمة مدينة'] : const ['سحب زبون','سلفة دائنة'], (v) => purpose = v),
    field('البيان / الملاحظات (اختياري)', 'description', required: false),
  ]);
  Widget expenseForm(bool tax) => Column(children: [
    const _Notice('الحسابات المحاسبية تُربط من Backend؛ شراء أصل ثابت يجب أن يُسجل في حساب الأصول المناسب وليس مصروفاً عادياً.'),
    contextFields(cashbox: paymentMethod == 'نقداً'),
    if (!tax) dropdown('نوع المصروف', expense, expenses, (v) => expense = v),
    if (tax) field('نوع الضريبة / الحساب', 'tax_account'),
    currencyPicker(), field('المبلغ', 'amount', numeric: true),
    dropdown('طريقة الدفع', paymentMethod, const ['نقداً','بنك','أخرى'], (v) => paymentMethod = v),
    field('البيان / الملاحظات (اختياري)', 'description', required: false),
  ]);
  Widget journal() => Column(children: [
    const _Notice('سند القيد يدعم عدة أسطر مدينة ودائنة. التوازن يُفحص مبدئياً هنا، والتحقق والترحيل النهائيان من Backend.'),
    contextFields(cashbox: false), field('البيان', 'description'),
    for (var i = 0; i < _lines.length; i++) Card(key: ObjectKey(_lines[i]), child: Padding(padding: const EdgeInsets.all(12), child: Column(children: [
      Row(children: [Text('السطر ${i+1}', style: const TextStyle(fontWeight: FontWeight.bold)), const Spacer(),
        if (_lines.length > 2) IconButton(onPressed: () => setState(() => _lines.removeAt(i).dispose()), icon: const Icon(Icons.delete_outline))]),
      dropdown('الطرف', _lines[i].side, const ['مدين','دائن'], (v) => _lines[i].side = v),
      TextFormField(controller: _lines[i].account, decoration: const InputDecoration(labelText: 'الحساب المحاسبي (account_id)', border: OutlineInputBorder()),
        validator: (v) => v == null || v.trim().isEmpty ? 'اختر الحساب' : null),
      const SizedBox(height: 10),
      dropdown('عملة السطر', _lines[i].currency, const ['ILS','USD','JOD','EUR'], (v) => _lines[i].currency = v),
      TextFormField(controller: _lines[i].amount, keyboardType: const TextInputType.numberWithOptions(decimal: true), inputFormatters: numberFormat,
        decoration: const InputDecoration(labelText: 'المبلغ', border: OutlineInputBorder()),
        validator: (v) => (double.tryParse(v ?? '') ?? 0) <= 0 ? 'أدخل مبلغاً صحيحاً' : null),
    ]))),
    OutlinedButton.icon(onPressed: () => setState(() => _lines.add(_JournalLine())), icon: const Icon(Icons.add), label: const Text('إضافة سطر قيد')),
  ]);
  bool balanced() {
    final totals = <String, List<int>>{};
    for (final l in _lines) {
      final cents = ((double.tryParse(l.amount.text) ?? 0) * 100).round();
      final t = totals.putIfAbsent(l.currency, () => [0,0]);
      t[l.side == 'مدين' ? 0 : 1] += cents;
    }
    return totals.isNotEmpty && totals.values.every((v) => v[0] == v[1] && v[0] > 0);
  }
  void message(String s) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(s)));
  @override
  Widget build(BuildContext context) {
    final kind = widget.kind;
    final report = ['list','statement','profit'].contains(kind);
    return Scaffold(backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(title: Text(widget.title), centerTitle: true, backgroundColor: _navy, foregroundColor: Colors.white),
      body: Form(key: _form, child: ListView(padding: const EdgeInsets.all(16), children: [
        if (kind == 'list') archive(),
        if (kind == 'receipt' || kind == 'payment') voucher(kind == 'receipt'),
        if (kind == 'expense' || kind == 'tax') expenseForm(kind == 'tax'),
        if (kind == 'journal') journal(),
        if (kind == 'statement') ...[const _Notice('كشف الحساب يحتاج بيانات فعلية من الخادم.'), field('الزبون أو الحساب', 'account'), dateFilters()],
        if (kind == 'profit') ...[const _Notice('الأرباح والخسائر تحسب من القيود المرحلة في قاعدة البيانات.'), dateFilters()],
        if (kind == 'opening') const _Notice('الأرصدة الافتتاحية للمدير المخوّل فقط، ولا يمكن تسجيلها دون التحقق من الصلاحيات عبر Backend.'),
        if (!report && kind != 'opening') ...[
          const SizedBox(height: 12), SizedBox(width: double.infinity, child: ElevatedButton.icon(
            style: ElevatedButton.styleFrom(backgroundColor: _gold, foregroundColor: _navy, minimumSize: const Size.fromHeight(50)),
            onPressed: () {
              if (!_form.currentState!.validate()) return;
              if (kind == 'journal' && !balanced()) { message('القيد غير متوازن: يجب تساوي المدين والدائن لكل عملة'); return; }
              if (!FinExSession.hasVerifiedBranch) { message('البيانات صحيحة مبدئياً، لكن الفرع غير موثّق من Backend. لا يمكن الحفظ.'); return; }
              if (['receipt','payment','expense','tax'].contains(kind) && paymentMethod == 'نقداً' && !FinExSession.hasActiveCashbox) {
                message('لا يوجد صندوق نشط موثّق لهذه الجلسة. لا يمكن الحفظ.'); return;
              }
              message('اجتاز النموذج الفحص الأولي. الحفظ والترحيل غير مفعّلين قبل ربط Backend.');
            }, icon: const Icon(Icons.fact_check_outlined), label: const Text('فحص البيانات (بدون حفظ)'),
          )),
        ],
        if (report && kind != 'list') ...[const SizedBox(height: 18), const Center(child: Text('لا توجد بيانات محمّلة من الخادم حالياً'))],
      ])),
    );
  }
}
