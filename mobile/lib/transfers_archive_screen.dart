import 'package:flutter/material.dart';
import 'transfer_store.dart';

class TransfersArchiveScreen extends StatefulWidget {
  const TransfersArchiveScreen({super.key});
  @override
  State<TransfersArchiveScreen> createState() => _TransfersArchiveScreenState();
}

class _TransfersArchiveScreenState extends State<TransfersArchiveScreen> {
  final number = TextEditingController();
  final customer = TextEditingController();
  DateTime? from, to;
  @override
  void dispose() { number.dispose(); customer.dispose(); super.dispose(); }
  Future<void> chooseDate(bool start) async {
    final d = await showDatePicker(context: context, initialDate: start ? (from ?? DateTime.now()) : (to ?? DateTime.now()), firstDate: DateTime(2020), lastDate: DateTime(2100));
    if (d != null) setState(() { if (start) { from = d; } else { to = d; } });
  }
  String date(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFFF8F9FB),
    appBar: AppBar(backgroundColor: const Color(0xFF001329), foregroundColor: Colors.white, centerTitle: true, title: const Text('أرشيف الحوالات')),
    body: ValueListenableBuilder<List<TransferRecord>>(
      valueListenable: transferRecords,
      builder: (context, records, _) {
        final filtered = records.where((r) {
          final q1 = number.text.trim().toLowerCase();
          final q2 = customer.text.trim().toLowerCase();
          final day = DateTime(r.createdAt.year, r.createdAt.month, r.createdAt.day);
          return (q1.isEmpty || r.number.toLowerCase().contains(q1)) &&
            (q2.isEmpty || r.sender.toLowerCase().contains(q2) || r.recipient.toLowerCase().contains(q2)) &&
            (from == null || !day.isBefore(from!)) && (to == null || !day.isAfter(to!));
        }).toList();
        return ListView(padding: const EdgeInsets.all(16), children: [
          TextField(controller: number, onChanged: (_) => setState(() {}), decoration: const InputDecoration(labelText: 'بحث برقم الحوالة', prefixIcon: Icon(Icons.search), border: OutlineInputBorder())),
          const SizedBox(height: 12),
          TextField(controller: customer, onChanged: (_) => setState(() {}), decoration: const InputDecoration(labelText: 'بحث باسم المرسل أو المستفيد', prefixIcon: Icon(Icons.person_search), border: OutlineInputBorder())),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: OutlinedButton(onPressed: () => chooseDate(true), child: Text(from == null ? 'من تاريخ' : date(from!)))),
            const SizedBox(width: 8),
            Expanded(child: OutlinedButton(onPressed: () => chooseDate(false), child: Text(to == null ? 'إلى تاريخ' : date(to!)))),
            IconButton(tooltip: 'مسح التواريخ', onPressed: () => setState(() { from = null; to = null; }), icon: const Icon(Icons.clear)),
          ]),
          const SizedBox(height: 18),
          Text('عدد النتائج: ${filtered.length}', textAlign: TextAlign.right, style: const TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 10),
          if (filtered.isEmpty) const Padding(padding: EdgeInsets.all(28), child: Column(children: [Icon(Icons.inventory_2_outlined, size: 52, color: Colors.grey), SizedBox(height: 12), Text('لا توجد حوالات مطابقة. سيظهر الأرشيف الفعلي بعد ربط Backend.', textAlign: TextAlign.center)])),
          ...filtered.map((r) => Card(color: Colors.white, child: ListTile(
            title: Text('حوالة صادرة #${r.number}', style: const TextStyle(fontWeight: FontWeight.bold)),
            subtitle: Text('من: ${r.sender}  |  إلى: ${r.recipient}\n${date(r.createdAt)}  •  ${r.amount.toStringAsFixed(2)} ${r.currency}  •  عمولة ${r.fee.toStringAsFixed(2)}', textDirection: TextDirection.rtl),
            isThreeLine: true, trailing: const Icon(Icons.chevron_right),
            onTap: () => showDialog(context: context, builder: (ctx) => AlertDialog(title: Text('تفاصيل الحوالة ${r.number}'), content: SingleChildScrollView(child: Text('المرسل: ${r.sender}\nمدينة المرسل: ${r.senderCity}\nالمستفيد: ${r.recipient}\nمدينة المستفيد: ${r.recipientCity}\nهاتف المستفيد: ${r.recipientPhone}\nالمبلغ: ${r.amount} ${r.currency}\nالعمولة: ${r.fee} ${r.currency}\nالإجمالي: ${r.total} ${r.currency}\nطريقة الاستلام: ${r.method}\nالتاريخ: ${date(r.createdAt)}\nملاحظات: ${r.notes}')), actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('إغلاق'))])),
          )))
        ]);
      },
    ),
  );
}
