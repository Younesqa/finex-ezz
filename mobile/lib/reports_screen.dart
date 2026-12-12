import 'package:flutter/material.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key});

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  int? expandedGroup;

  static const categories = <_ReportGroup>[
    _ReportGroup('الحوالات', Icons.swap_horiz, [
      'أرشيف الحوالات',
    ]),
    _ReportGroup('حركات الصرافة', Icons.currency_exchange, [
      'سجل البيع والشراء', 'العمليات السريعة', 'العمليات النقدية',
    ]),
    _ReportGroup('التقارير المالية', Icons.account_balance_outlined, [
      'قائمة المركز المالي', 'قائمة الدخل', 'أرصدة الصناديق حسب العملة',
    ]),
    _ReportGroup('الموظفون والفروع', Icons.groups_outlined, [
      'أسماء الموظفين', 'عناوين المراكز والفروع', 'حركات الموظفين',
    ]),
    _ReportGroup('الأرشيف والرقابة', Icons.fact_check_outlined, [
      'أرشيف جميع الحركات المالية', 'سجل التدقيق',
    ]),
  ];

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          title: const Text('التقارير'),
          centerTitle: true,
          backgroundColor: _navy,
          foregroundColor: Colors.white,
        ),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const Card(
              color: Color(0xFFFFF5D9),
              child: Padding(
                padding: EdgeInsets.all(12),
                child: Text('اختر نوع التقرير. البيانات الفعلية والتصدير يحتاجان إلى ربط التطبيق بالخادم وقاعدة البيانات.'),
              ),
            ),
            const SizedBox(height: 10),
            for (var index = 0; index < categories.length; index++)
              Card(
                margin: const EdgeInsets.only(bottom: 10),
                clipBehavior: Clip.antiAlias,
                child: Column(children: [
                  ListTile(
                    leading: Icon(categories[index].icon, color: _navy),
                    title: Text(categories[index].name,
                        style: const TextStyle(fontWeight: FontWeight.bold)),
                    trailing: Icon(expandedGroup == index
                        ? Icons.keyboard_arrow_up : Icons.keyboard_arrow_down),
                    onTap: () => setState(() =>
                        expandedGroup = expandedGroup == index ? null : index),
                  ),
                  if (expandedGroup == index)
                    ...categories[index].reports.map((report) => ListTile(
                          contentPadding: const EdgeInsetsDirectional.only(start: 50, end: 18),
                          title: Text(report),
                          trailing: const Icon(Icons.chevron_left),
                          onTap: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => ReportDetailsScreen(title: report),
                            ),
                          ),
                        )),
                ]),
              ),
          ],
        ),
      );
}

class _ReportGroup {
  final String name;
  final IconData icon;
  final List<String> reports;
  const _ReportGroup(this.name, this.icon, this.reports);
}

class ReportDetailsScreen extends StatefulWidget {
  final String title;
  const ReportDetailsScreen({super.key, required this.title});

  @override
  State<ReportDetailsScreen> createState() => _ReportDetailsScreenState();
}

class _ReportDetailsScreenState extends State<ReportDetailsScreen> {
  DateTime from = DateTime.now();
  DateTime to = DateTime.now();
  bool searched = false;
  String transferFilter = 'all';
  String operation = 'all';
  String classification = 'all';
  String boughtCurrency = 'all';
  String soldCurrency = 'all';

  static const currencies = <String, String>{
    'all': 'جميع العملات',
    'USD': 'USD — دولار أمريكي',
    'ILS': 'ILS — شيكل',
    'JOD': 'JOD — دينار أردني',
    'EUR': 'EUR — يورو',
  };

  bool get isExchangeReport => widget.title == 'سجل البيع والشراء';
  bool get isTransferArchive => widget.title == 'أرشيف الحوالات';

  String _format(DateTime d) =>
      '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  Future<void> _pick(bool start) async {
    final chosen = await showDatePicker(
      context: context,
      initialDate: start ? from : to,
      firstDate: DateTime(2020),
      lastDate: DateTime(2100),
    );
    if (chosen == null) return;
    setState(() {
      if (start) { from = chosen; } else { to = chosen; }
      searched = false;
    });
  }

  Widget _choice(String label, String value, String current, ValueChanged<String> onChanged) {
    return ChoiceChip(
      label: Text(label),
      selected: value == current,
      selectedColor: const Color(0xFFFFE7A0),
      onSelected: (_) => setState(() {
        onChanged(value);
        searched = false;
      }),
    );
  }

  Widget _currencyDropdown(String label, String value, ValueChanged<String> onChanged) {
    return DropdownButtonFormField<String>(
      key: ValueKey('$label-$value'),
      initialValue: value,
      isExpanded: true,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
        contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
      ),
      items: currencies.entries.map((entry) => DropdownMenuItem<String>(
        value: entry.key,
        child: Text(entry.value),
      )).toList(),
      onChanged: (next) {
        if (next == null) return;
        setState(() {
          onChanged(next);
          searched = false;
        });
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (isTransferArchive) ...[
            const Text('أرشيف موحد للحوالات الصادرة والواردة والمعلقة، مع إمكانية عرض الكل أو تحديد نوع الحوالة.',
                style: TextStyle(color: Colors.black54)),
            const SizedBox(height: 16),
          ],
          if (isExchangeReport) ...[
            const Text('سجل موحد لعمليات شراء وبيع العملات، سواء كانت سريعة أو نقدية.',
                style: TextStyle(color: Colors.black54)),
            const SizedBox(height: 16),
          ],
          const Text('الفترة الزمنية',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: OutlinedButton.icon(
              onPressed: () => _pick(true),
              icon: const Icon(Icons.calendar_today_outlined, size: 17),
              label: Text('من: ${_format(from)}', style: const TextStyle(fontSize: 12)),
            )),
            const SizedBox(width: 8),
            Expanded(child: OutlinedButton.icon(
              onPressed: () => _pick(false),
              icon: const Icon(Icons.calendar_today_outlined, size: 17),
              label: Text('إلى: ${_format(to)}', style: const TextStyle(fontSize: 12)),
            )),
          ]),
          if (isTransferArchive) ...[
            const SizedBox(height: 22),
            const Text('نوع الحوالات', style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 5, children: [
              _choice('الكل', 'all', transferFilter, (v) => transferFilter = v),
              _choice('صادرة', 'outgoing', transferFilter, (v) => transferFilter = v),
              _choice('واردة', 'incoming', transferFilter, (v) => transferFilter = v),
              _choice('معلقة', 'pending', transferFilter, (v) => transferFilter = v),
            ]),
          ],
          if (isExchangeReport) ...[
            const SizedBox(height: 22),
            const Text('نوع العملية', style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 5, children: [
              _choice('الكل', 'all', operation, (v) => operation = v),
              _choice('شراء', 'buy', operation, (v) => operation = v),
              _choice('بيع', 'sell', operation, (v) => operation = v),
            ]),
            const SizedBox(height: 18),
            const Text('تصنيف العملية', style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 5, children: [
              _choice('الكل', 'all', classification, (v) => classification = v),
              _choice('سريعة', 'quick', classification, (v) => classification = v),
              _choice('نقدية', 'cash', classification, (v) => classification = v),
            ]),
            const SizedBox(height: 20),
            _currencyDropdown('العملة التي اشترتها الشركة', boughtCurrency,
                (v) => boughtCurrency = v),
            const SizedBox(height: 14),
            _currencyDropdown('العملة التي باعتها الشركة', soldCurrency,
                (v) => soldCurrency = v),
          ],
          const SizedBox(height: 22),
          FilledButton.icon(
            style: FilledButton.styleFrom(
              backgroundColor: _gold,
              foregroundColor: _navy,
              padding: const EdgeInsets.symmetric(vertical: 14),
            ),
            onPressed: () {
              if (from.isAfter(to)) {
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('تاريخ البداية يجب ألا يكون بعد تاريخ النهاية')),
                );
                return;
              }
              if (isExchangeReport && boughtCurrency != 'all' &&
                  boughtCurrency == soldCurrency) {
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('العملة المشتراة والمباعة لا يمكن أن تكونا نفس العملة')),
                );
                return;
              }
              setState(() => searched = true);
            },
            icon: const Icon(Icons.search),
            label: const Text('عرض التقرير'),
          ),
          const SizedBox(height: 24),
          if (searched) ...[
            const Card(
              color: Color(0xFFFFF5D9),
              child: Padding(
                padding: EdgeInsets.all(16),
                child: Text(
                  'تم تحديد فلاتر التقرير، لكن لم يتم تحميل سجلات من الخادم بعد. لا يعني ذلك عدم وجود حركات. عرض النتائج الحقيقية يحتاج إلى ربط Backend وPostgreSQL.',
                  textAlign: TextAlign.center,
                ),
              ),
            ),
            const SizedBox(height: 10),
            const Text('تصدير التقرير', style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(child: OutlinedButton.icon(
                onPressed: null,
                icon: const Icon(Icons.picture_as_pdf_outlined),
                label: const Text('PDF'),
              )),
              const SizedBox(width: 10),
              Expanded(child: OutlinedButton.icon(
                onPressed: null,
                icon: const Icon(Icons.table_chart_outlined),
                label: const Text('Excel'),
              )),
            ]),
            const Text('سيتم تفعيل التصدير بعد توفر نتائج التقرير الفعلية.',
                style: TextStyle(fontSize: 12, color: Colors.black54)),
          ] else
            const Center(child: Text('حدد الفلاتر ثم اضغط عرض التقرير')),
        ],
      ),
    );
  }
}
