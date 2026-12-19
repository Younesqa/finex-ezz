import 'package:flutter/material.dart';

import 'session_context.dart';
import 'services/branch_service.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class _Cashbox {
  final int demoId, branchId;
  final String branchName, currency, label;
  bool active;
  _Cashbox(
    this.demoId,
    this.branchId,
    this.branchName,
    this.currency,
    this.label, {
    this.active = true,
  });
}

class CashboxesScreen extends StatefulWidget {
  const CashboxesScreen({super.key});
  @override
  State<CashboxesScreen> createState() => _CashboxesScreenState();
}

class _CashboxesScreenState extends State<CashboxesScreen> {
  static final List<_Cashbox> _demo = [];
  static int _nextDemoId = 1;
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  int? _branchId;
  String _currency = 'ILS';
  static const _currencies = ['ILS', 'USD', 'JOD', 'EUR'];
  bool _branchesLoading = true;
  String? _branchLoadError;

  @override
  void initState() {
    super.initState();
    _loadBranches();
  }

  Future<void> _loadBranches() async {
    setState(() {
      _branchesLoading = true;
      _branchLoadError = null;
    });
    try {
      await BranchDirectory.refresh(force: true);
    } catch (error) {
      if (mounted) setState(() => _branchLoadError = error.toString());
    } finally {
      if (mounted) setState(() => _branchesLoading = false);
    }
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  void _add(List<BranchRecord> branches) {
    if (!_form.currentState!.validate() || _branchId == null) return;
    final branch = branches.where((b) => b.id == _branchId).first;
    final exists = _demo.any(
      (c) =>
          c.branchId == _branchId &&
          c.currency == _currency &&
          c.label.trim().toLowerCase() == _name.text.trim().toLowerCase(),
    );
    if (exists) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('يوجد صندوق تجريبي بنفس الاسم والعملة في هذا الفرع'),
        ),
      );
      return;
    }
    setState(() {
      _demo.add(
        _Cashbox(
          _nextDemoId++,
          branch.id,
          branch.name,
          _currency,
          _name.text.trim(),
        ),
      );
      _name.clear();
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('تمت إضافة الصندوق للمعاينة فقط، دون حفظ في PostgreSQL'),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.hasPermission('manage_cashboxes')) {
      return const Scaffold(
        body: Center(child: Text('إدارة الصناديق للمدير فقط')),
      );
    }
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('إدارة الصناديق'),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ValueListenableBuilder<List<BranchRecord>>(
        valueListenable: BranchDirectory.records,
        builder: (context, branches, _) {
          final activeBranches = branches.where((b) => b.active).toList();
          final chosenBranch = activeBranches.any((b) => b.id == _branchId)
              ? _branchId
              : null;
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              const Card(
                color: Color(0xFFFFF5D7),
                child: Padding(
                  padding: EdgeInsets.all(14),
                  child: Text(
                    'قائمة الفروع النشطة محمّلة من PostgreSQL. إدارة الصناديق في هذه الشاشة ما زالت للمعاينة فقط؛ لا تُنشأ صناديق أو أرصدة حقيقية منها.',
                    textAlign: TextAlign.right,
                  ),
                ),
              ),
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
              const SizedBox(height: 12),
              const Text(
                'إضافة صندوق',
                textAlign: TextAlign.right,
                style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 12),
              Form(
                key: _form,
                child: Column(
                  children: [
                    DropdownButtonFormField<int>(
                      value: chosenBranch,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'الفرع *',
                        border: OutlineInputBorder(),
                      ),
                      items: activeBranches
                          .map(
                            (b) => DropdownMenuItem(
                              value: b.id,
                              child: Text('${b.id} — ${b.name}'),
                            ),
                          )
                          .toList(),
                      onChanged: (value) => setState(() => _branchId = value),
                      validator: (value) =>
                          value == null ? 'اختر فرعاً فعالاً' : null,
                    ),
                    const SizedBox(height: 12),
                    DropdownButtonFormField<String>(
                      value: _currency,
                      decoration: const InputDecoration(
                        labelText: 'عملة الصندوق *',
                        border: OutlineInputBorder(),
                      ),
                      items: _currencies
                          .map(
                            (c) => DropdownMenuItem(value: c, child: Text(c)),
                          )
                          .toList(),
                      onChanged: (value) =>
                          setState(() => _currency = value ?? 'ILS'),
                    ),
                    const SizedBox(height: 12),
                    TextFormField(
                      controller: _name,
                      textAlign: TextAlign.right,
                      decoration: const InputDecoration(
                        labelText: 'اسم الصندوق *',
                        hintText: 'مثلاً: الصندوق الرئيسي',
                        border: OutlineInputBorder(),
                      ),
                      validator: (v) => v == null || v.trim().isEmpty
                          ? 'أدخل اسم الصندوق'
                          : null,
                    ),
                    const SizedBox(height: 12),
                    ElevatedButton.icon(
                      onPressed: activeBranches.isEmpty
                          ? null
                          : () => _add(activeBranches),
                      icon: const Icon(Icons.add),
                      label: const Text('إضافة صندوق — تجريبي'),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: _gold,
                        foregroundColor: _navy,
                        minimumSize: const Size.fromHeight(50),
                      ),
                    ),
                  ],
                ),
              ),
              if (activeBranches.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(12),
                  child: Text(
                    'أضف فرعاً فعالاً من إدارة الفروع أولاً.',
                    textAlign: TextAlign.center,
                  ),
                ),
              const SizedBox(height: 20),
              const Text(
                'الصناديق التجريبية',
                textAlign: TextAlign.right,
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
              ),
              if (_demo.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(14),
                  child: Text(
                    'لا توجد صناديق مضافة بعد.',
                    textAlign: TextAlign.center,
                  ),
                ),
              ..._demo.map(
                (c) => Card(
                  child: ListTile(
                    title: Text(
                      '${c.label} — ${c.currency}',
                      textAlign: TextAlign.right,
                    ),
                    subtitle: Text(
                      'رقم تجريبي: ${c.demoId}  |  الفرع: ${c.branchName}',
                      textAlign: TextAlign.right,
                    ),
                    leading: Switch(
                      value: c.active,
                      onChanged: (v) => setState(() => c.active = v),
                    ),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}
