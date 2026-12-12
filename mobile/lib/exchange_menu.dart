
import 'package:flutter/material.dart';
import 'exchange_screen.dart';

class ExchangeMenu extends StatelessWidget {
  const ExchangeMenu({super.key});

  @override
  Widget build(BuildContext context) {
    const navy = Color(0xFF001329);
    const gold = Color(0xFFFFB900);

    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('شراء / بيع العملات'),
        centerTitle: true,
        backgroundColor: navy,
        foregroundColor: Colors.white,
      ),
      body: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Icon(
              Icons.currency_exchange,
              size: 65,
              color: gold,
            ),
            const SizedBox(height: 20),
            const Text(
              'اختر نوع التعامل',
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 22,
                fontWeight: FontWeight.bold,
                color: navy,
              ),
            ),
            const SizedBox(height: 30),

            Card(
              child: ListTile(
                leading: const Icon(
                  Icons.flash_on,
                  color: Colors.green,
                  size: 32,
                ),
                title: const Text('تعاملات سريعة'),
                subtitle: const Text('شراء وبيع العملات بشكل سريع'),
                trailing: const Icon(Icons.arrow_forward_ios),
                onTap: () {
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) =>
                          const ExchangeScreen(isQuick: true),
                    ),
                  );
                },
              ),
            ),

            const SizedBox(height: 15),

            Card(
              child: ListTile(
                leading: const Icon(
                  Icons.account_balance_wallet,
                  color: gold,
                  size: 32,
                ),
                title: const Text('تعاملات نقدية'),
                subtitle: const Text('شراء وبيع العملات للزبائن'),
                trailing: const Icon(Icons.arrow_forward_ios),
                onTap: () {
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) =>
                          const ExchangeScreen(isQuick: false),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
