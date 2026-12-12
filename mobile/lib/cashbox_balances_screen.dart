import 'package:flutter/material.dart';
import 'session_context.dart';

class CashboxCurrencyBalance {
  final String code;
  final String name;
  final double? balance;
  const CashboxCurrencyBalance(this.code, this.name, this.balance);
}

/// Supply the complete currency list and balances from the authenticated backend.
/// Null balance means the amount is not yet verified or loaded.
class CashboxBalancesStore {
  static final ValueNotifier<List<CashboxCurrencyBalance>> balances = ValueNotifier([
    const CashboxCurrencyBalance('USD', 'الدولار الأمريكي', null),
    const CashboxCurrencyBalance('JOD', 'الدينار الأردني', null),
    const CashboxCurrencyBalance('ILS', 'الشيكل', null),
    const CashboxCurrencyBalance('EUR', 'اليورو', null),
  ]);
  static void updateFromBackend(List<CashboxCurrencyBalance> items) {
    balances.value = List.unmodifiable(items);
  }
  static void clear() {
    balances.value = [
      const CashboxCurrencyBalance('USD', 'الدولار الأمريكي', null),
      const CashboxCurrencyBalance('JOD', 'الدينار الأردني', null),
      const CashboxCurrencyBalance('ILS', 'الشيكل', null),
      const CashboxCurrencyBalance('EUR', 'اليورو', null),
    ];
  }
}

class CashboxBalancesScreen extends StatelessWidget {
  const CashboxBalancesScreen({super.key});

  static const Color _navy = Color(0xFF001329);
  static const Color _gold = Color(0xFFFFB900);

  @override
  Widget build(BuildContext context) {
    final verified = FinExSession.hasActiveCashbox;
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('عملات صندوقي'),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(color: _navy, borderRadius: BorderRadius.circular(14)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('الصندوق الحالي', style: TextStyle(color: _gold, fontWeight: FontWeight.bold, fontSize: 17)),
              const SizedBox(height: 12),
              Text('الموظف: ${FinExSession.username ?? 'غير محدد'}', style: const TextStyle(color: Colors.white)),
              const SizedBox(height: 7),
              Text('الفرع: ${FinExSession.branchName ?? 'غير مرتبط بالخادم'}', style: const TextStyle(color: Colors.white)),
              const SizedBox(height: 7),
              Text('الصندوق: ${verified ? (FinExSession.cashboxName ?? FinExSession.cashboxId!) : 'لا يوجد صندوق موثق'}', style: const TextStyle(color: Colors.white)),
            ]),
          ),
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: const Color(0xFFFFF3D6), borderRadius: BorderRadius.circular(12)),
            child: const Text(
              'الأرصدة الفعلية غير متاحة حالياً. يجب تحميل رصيد كل عملة لصندوق الموظف من Backend بعد تسجيل الدخول. لا نعرض أرقاماً افتراضية على أنها أرصدة حقيقية.',
              textAlign: TextAlign.right,
              style: TextStyle(color: Color(0xFF705000), height: 1.5),
            ),
          ),
          const SizedBox(height: 20),
          const Text('أرصدة العملات في صندوقي', textAlign: TextAlign.right,
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: _navy)),
          const SizedBox(height: 12),
          ValueListenableBuilder<List<CashboxCurrencyBalance>>(
            valueListenable: CashboxBalancesStore.balances,
            builder: (context, currencies, _) => Column(children: [
          for (final currency in currencies)
            Card(
              margin: const EdgeInsets.only(bottom: 10),
              color: Colors.white,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 18),
                child: Row(children: [
                  CircleAvatar(backgroundColor: const Color(0xFFFFF3D6), child: Icon(Icons.monetization_on_outlined, color: _navy)),
                  const SizedBox(width: 12),
                  Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(currency.code, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
                    Text(currency.name, style: const TextStyle(color: Colors.black54)),
                  ])),
                  Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                    Text(currency.balance == null ? 'غير متاح' : currency.balance!.toStringAsFixed(2),
                      style: const TextStyle(color: _navy, fontWeight: FontWeight.bold)),
                    Text(currency.balance == null ? 'بانتظار الربط' : currency.code,
                      style: const TextStyle(color: Colors.black45, fontSize: 11)),
                  ]),
                ]),
              ),
            ),
            ])),
          const SizedBox(height: 8),
          const Text('هذه الشاشة خاصة بصندوق الموظف، وليست أرصدة الخزنة الداخلية أو بقية الفروع.',
            textAlign: TextAlign.right, style: TextStyle(color: Colors.black54)),
        ],
      ),
    );
  }
}
