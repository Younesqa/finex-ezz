
import 'package:flutter/material.dart';
import 'app_theme.dart';
import 'exchange_screen.dart';

class ExchangeMenu extends StatelessWidget {
  const ExchangeMenu({super.key});

  @override
  Widget build(BuildContext context) {

    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('شراء / بيع العملات'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
      ),
      body: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Icon(
              Icons.currency_exchange,
              size: 65,
              color: context.colors.goldInk,
            ),
            const SizedBox(height: 20),
            Text(
              'اختر نوع التعامل',
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 22,
                fontWeight: FontWeight.bold,
                color: context.colors.ink,
              ),
            ),
            const SizedBox(height: 30),

            Card(
              child: ListTile(
                leading: Icon(
                  Icons.flash_on,
                  color: context.colors.success,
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
                leading: Icon(
                  Icons.account_balance_wallet,
                  color: context.colors.goldInk,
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
