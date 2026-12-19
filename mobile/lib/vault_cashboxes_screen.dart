import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'session_context.dart';
import 'services/branch_service.dart';
import 'services/user_service.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class VaultCashboxesScreen extends StatelessWidget {
  const VaultCashboxesScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('الخزنة والصناديق'),
      backgroundColor: _navy,
      foregroundColor: Colors.white,
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const _SessionCard(),
        const SizedBox(height: 12),
        const _Notice(
          'هذه الواجهات جاهزة للتجربة. لا توجد أرصدة أو حركات حقيقية حتى ربط Backend. لا يمكن تنفيذ حركة مالية فعلية من هذه الشاشة.',
        ),
        const SizedBox(height: 12),
        _item(
          context,
          'إضافة مبالغ من الخزنة',
          Icons.add_circle_outline,
          const _VaultMovementScreen(fromVault: true),
        ),
        _item(
          context,
          'إعادة مبالغ إلى الخزنة',
          Icons.keyboard_return,
          const _VaultMovementScreen(fromVault: false),
        ),
        _item(
          context,
          'أرصدة الخزنة والصناديق',
          Icons.account_balance_wallet_outlined,
          const _BalancesScreen(),
        ),
        _item(
          context,
          'كشف حساب الصندوق حسب العملة',
          Icons.receipt_long_outlined,
          const _StatementScreen(kind: 'cashbox'),
        ),
        _item(
          context,
          'كشف حساب الخزنة الداخلية',
          Icons.account_balance_outlined,
          const _StatementScreen(kind: 'vault'),
        ),
      ],
    ),
  );

  Widget _item(
    BuildContext context,
    String label,
    IconData icon,
    Widget screen,
  ) => Card(
    child: ListTile(
      leading: Icon(icon, color: _navy),
      title: Text(label, textDirection: TextDirection.rtl),
      trailing: const Icon(Icons.chevron_right),
      onTap: () =>
          Navigator.push(context, MaterialPageRoute(builder: (_) => screen)),
    ),
  );
}

class _Notice extends StatelessWidget {
  final String message;
  const _Notice(this.message);
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(13),
    decoration: BoxDecoration(
      color: const Color(0xFFFFF3D8),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Text(
      message,
      textDirection: TextDirection.rtl,
      style: const TextStyle(color: Color(0xFF785000)),
    ),
  );
}

class _SessionCard extends StatelessWidget {
  const _SessionCard();
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'بيانات الجلسة',
            textDirection: TextDirection.rtl,
            style: TextStyle(fontWeight: FontWeight.bold, color: _navy),
          ),
          const SizedBox(height: 8),
          Text(
            'الموظف: ${FinExSession.username ?? 'غير موثّق'}',
            textDirection: TextDirection.rtl,
          ),
          Text(
            'الفرع: ${FinExSession.hasVerifiedBranch ? (FinExSession.branchName ?? FinExSession.branchId!) : 'لم يُحدد من الخادم'}',
            textDirection: TextDirection.rtl,
          ),
          Text(
            'الصندوق: ${FinExSession.hasActiveCashbox ? (FinExSession.cashboxName ?? FinExSession.cashboxId!) : 'لا يوجد صندوق موثّق نشط'}',
            textDirection: TextDirection.rtl,
          ),
        ],
      ),
    ),
  );
}

class _VaultMovementScreen extends StatefulWidget {
  final bool fromVault;
  const _VaultMovementScreen({required this.fromVault});
  @override
  State<_VaultMovementScreen> createState() => _VaultMovementScreenState();
}

class _VaultMovementScreenState extends State<_VaultMovementScreen> {
  String currency = 'USD';
  final amount = TextEditingController();
  final notes = TextEditingController();
  @override
  void dispose() {
    amount.dispose();
    notes.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      backgroundColor: _navy,
      foregroundColor: Colors.white,
      title: Text(
        widget.fromVault ? 'إضافة مبالغ من الخزنة' : 'إعادة مبالغ إلى الخزنة',
      ),
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const _Notice(
          'حركة داخل الفرع نفسه فقط. يلزم صندوق نشط وصلاحية وخزنة مرتبطة بالفرع ورصيد كافٍ، مع تسجيل الطرفين محاسبياً في عملية واحدة عبر الخادم.',
        ),
        const SizedBox(height: 12),
        const _SessionCard(),
        const SizedBox(height: 12),
        Text(
          widget.fromVault
              ? 'من: خزنة الفرع ← إلى: صندوق الموظف'
              : 'من: صندوق الموظف ← إلى: خزنة الفرع',
          textDirection: TextDirection.rtl,
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 14),
        DropdownButtonFormField<String>(
          initialValue: currency,
          decoration: const InputDecoration(
            labelText: 'العملة',
            border: OutlineInputBorder(),
          ),
          items: [
            'USD',
            'ILS',
            'JOD',
            'EUR',
          ].map((c) => DropdownMenuItem(value: c, child: Text(c))).toList(),
          onChanged: (v) => setState(() => currency = v!),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: amount,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          inputFormatters: [
            FilteringTextInputFormatter.allow(RegExp(r'^\d*(?:\.\d{0,2})?$')),
          ],
          decoration: const InputDecoration(
            labelText: 'المبلغ',
            border: OutlineInputBorder(),
          ),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: notes,
          maxLines: 2,
          decoration: const InputDecoration(
            labelText: 'البيان / ملاحظات',
            border: OutlineInputBorder(),
          ),
        ),
        const SizedBox(height: 16),
        FilledButton(
          onPressed: null,
          child: Text(
            widget.fromVault
                ? 'إرسال طلب التغذية — بانتظار ربط الخادم'
                : 'إرسال طلب الإعادة — بانتظار ربط الخادم',
          ),
        ),
      ],
    ),
  );
}

class _BalancesScreen extends StatelessWidget {
  const _BalancesScreen();
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('أرصدة الخزنة والصناديق'),
      backgroundColor: _navy,
      foregroundColor: Colors.white,
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        _SessionCard(),
        SizedBox(height: 12),
        _Notice(
          'الأرصدة الحقيقية لكل عملة يجب أن تأتي من PostgreSQL عبر Backend مع تطبيق صلاحيات الاطلاع على الخزنة. لا يتم عرض أرقام افتراضية.',
        ),
        SizedBox(height: 24),
        Center(child: Text('لا توجد أرصدة محمّلة من الخادم')),
      ],
    ),
  );
}

class _StatementScreen extends StatefulWidget {
  final String kind;
  const _StatementScreen({required this.kind});
  @override
  State<_StatementScreen> createState() => _StatementScreenState();
}

class _StatementScreenState extends State<_StatementScreen> {
  String currency = 'ALL';
  int? branchId, employeeId;
  DateTime from = DateTime(DateTime.now().year, DateTime.now().month, 1);
  DateTime to = DateTime.now();
  bool searched = false;
  String? _branchLoadError;
  String? _employeeLoadError;
  String get title =>
      widget.kind == 'vault' ? 'كشف حساب الخزنة الداخلية' : 'كشف حساب الصندوق';
  String dateText(DateTime d) =>
      '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
  @override
  void initState() {
    super.initState();
    _loadBranches();
    _loadEmployees();
  }

  Future<void> _loadBranches() async {
    try {
      await BranchDirectory.refresh(force: true);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = error.toString());
    }
  }

  Future<void> _loadEmployees() async {
    try {
      await UserDirectory.refresh();
      if (mounted) setState(() => _employeeLoadError = null);
    } catch (error) {
      if (mounted) setState(() => _employeeLoadError = error.toString());
    }
  }

  Future<void> chooseDate(bool isFrom) async {
    final selected = await showDatePicker(
      context: context,
      initialDate: isFrom ? from : to,
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (selected != null && mounted) {
      setState(() {
        if (isFrom) {
          from = selected;
        } else {
          to = selected;
        }
        searched = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(title),
      backgroundColor: _navy,
      foregroundColor: Colors.white,
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const _SessionCard(),
        const SizedBox(height: 12),
        const _Notice(
          'الكشف يعرض الحركات الحقيقية فقط بعد الربط بالخادم. PDF وExcel غير متاحين قبل تحميل نتائج موثّقة.',
        ),
        const SizedBox(height: 16),
        if (FinExSession.isManager) ...[
          if (_branchLoadError != null)
            _Notice('تعذر تحميل الفروع: $_branchLoadError'),
          if (_employeeLoadError != null)
            _Notice('تعذر تحميل الموظفين: $_employeeLoadError'),
          const SizedBox(height: 12),
          ValueListenableBuilder<List<BranchRecord>>(
            valueListenable: BranchDirectory.records,
            builder: (context, branches, _) => DropdownButtonFormField<int>(
              initialValue:
                  branches.where((b) => b.active).any((b) => b.id == branchId)
                  ? branchId
                  : null,
              isExpanded: true,
              decoration: const InputDecoration(
                labelText: 'الفرع',
                border: OutlineInputBorder(),
              ),
              items: branches
                  .where((b) => b.active)
                  .map(
                    (b) => DropdownMenuItem(value: b.id, child: Text(b.name)),
                  )
                  .toList(),
              onChanged: (v) => setState(() {
                branchId = v;
                employeeId = null;
                searched = false;
              }),
            ),
          ),
          if (widget.kind == 'cashbox') ...[
            const SizedBox(height: 12),
            DropdownButtonFormField<int>(
              key: ValueKey(branchId),
              initialValue: employeeId,
              isExpanded: true,
              decoration: const InputDecoration(
                labelText: 'صندوق الموظف',
                border: OutlineInputBorder(),
              ),
              items: UserDirectory.records.value
                  .where((employee) => employee.branchId == branchId)
                  .map(
                    (employee) => DropdownMenuItem(
                      value: employee.id,
                      child: Text(employee.fullNameArabic),
                    ),
                  )
                  .toList(),
              onChanged: branchId == null
                  ? null
                  : (v) => setState(() {
                      employeeId = v;
                      searched = false;
                    }),
            ),
          ],
          const SizedBox(height: 12),
        ] else ...[
          Text(
            widget.kind == 'cashbox'
                ? 'نطاق الكشف: صندوقي فقط'
                : 'نطاق الكشف: خزنة فرعي فقط',
            textDirection: TextDirection.rtl,
          ),
          const SizedBox(height: 12),
        ],
        DropdownButtonFormField<String>(
          initialValue: currency,
          decoration: const InputDecoration(
            labelText: 'عملة الكشف',
            border: OutlineInputBorder(),
          ),
          items: ['ALL', 'USD', 'ILS', 'JOD', 'EUR']
              .map(
                (c) => DropdownMenuItem(
                  value: c,
                  child: Text(c == 'ALL' ? 'جميع العملات' : c),
                ),
              )
              .toList(),
          onChanged: (v) => setState(() {
            currency = v!;
            searched = false;
          }),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: () => chooseDate(true),
                icon: const Icon(Icons.calendar_month),
                label: Text('من ${dateText(from)}'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: () => chooseDate(false),
                icon: const Icon(Icons.calendar_month),
                label: Text('إلى ${dateText(to)}'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        FilledButton.icon(
          style: FilledButton.styleFrom(
            backgroundColor: _gold,
            foregroundColor: _navy,
          ),
          onPressed:
              from.isAfter(to) ||
                  (FinExSession.isManager &&
                      (branchId == null ||
                          (widget.kind == 'cashbox' && employeeId == null)))
              ? null
              : () => setState(() => searched = true),
          icon: const Icon(Icons.search),
          label: const Text('عرض كشف الحساب'),
        ),
        if (from.isAfter(to))
          const Padding(
            padding: EdgeInsets.all(8),
            child: Text(
              'تاريخ البداية يجب ألا يتجاوز تاريخ النهاية',
              style: TextStyle(color: Colors.red),
            ),
          ),
        const SizedBox(height: 20),
        if (searched) ...[
          const Text(
            'لكل عملة: الرصيد الافتتاحي | الحركات الواردة | الحركات الصادرة | الرصيد الختامي',
            textDirection: TextDirection.rtl,
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 12),
          const Center(child: Text('لا توجد بيانات محمّلة من الخادم')),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: null,
                  icon: Icon(Icons.picture_as_pdf),
                  label: Text('PDF'),
                ),
              ),
              SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: null,
                  icon: Icon(Icons.table_chart),
                  label: Text('Excel'),
                ),
              ),
            ],
          ),
        ],
      ],
    ),
  );
}
