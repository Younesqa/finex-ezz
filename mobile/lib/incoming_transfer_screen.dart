import 'package:flutter/material.dart';

const _navy = Color(0xFF001329);
const _gold = Color(0xFFFFB900);

/// واجهة فقط: لا تكشف بيانات المستفيد ولا تصرف أموالاً دون تحقق الخادم.
class IncomingTransferScreen extends StatefulWidget {
  const IncomingTransferScreen({super.key});

  @override
  State<IncomingTransferScreen> createState() => _IncomingTransferScreenState();
}

class _IncomingTransferScreenState extends State<IncomingTransferScreen> {
  final _numberController = TextEditingController();

  @override
  void dispose() {
    _numberController.dispose();
    super.dispose();
  }

  void _notConnected() {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text(
        'البحث والتحقق ومسح QR وصرف الحوالة ستتاح بعد ربط Backend.',
      )),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF8F9FB),
      appBar: AppBar(
        title: const Text('استلام حوالة',
            style: TextStyle(fontWeight: FontWeight.bold)),
        centerTitle: true,
        backgroundColor: _navy,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          const Text('البحث عن الحوالة',
              textAlign: TextAlign.right,
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold, color: _navy)),
          const SizedBox(height: 8),
          const Text(
            'أدخل رقم الحوالة أو امسح رمز QR للتحقق من الحوالة قبل إظهار بيانات المستفيد.',
            textAlign: TextAlign.right,
          ),
          const SizedBox(height: 20),
          TextField(
            controller: _numberController,
            textDirection: TextDirection.ltr,
            decoration: InputDecoration(
              labelText: 'رقم الحوالة',
              hintText: 'أدخل رقم الحوالة',
              prefixIcon: const Icon(Icons.confirmation_number_outlined),
              filled: true,
              fillColor: Colors.white,
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _notConnected,
            icon: const Icon(Icons.qr_code_scanner),
            label: const Text('مسح QR Code'),
            style: OutlinedButton.styleFrom(
              foregroundColor: _navy,
              padding: const EdgeInsets.symmetric(vertical: 14),
            ),
          ),
          const SizedBox(height: 12),
          SizedBox(
            height: 52,
            child: ElevatedButton.icon(
              onPressed: _notConnected,
              icon: const Icon(Icons.search),
              label: const Text('بحث وتحقق',
                  style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
              style: ElevatedButton.styleFrom(
                backgroundColor: _gold,
                foregroundColor: _navy,
              ),
            ),
          ),
          const SizedBox(height: 24),
          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: const Color(0xFFE1E5EB)),
            ),
            child: const Column(
              children: [
                Icon(Icons.verified_user_outlined, size: 42, color: _navy),
                SizedBox(height: 10),
                Text('بيانات المستفيد مخفية',
                    style: TextStyle(fontWeight: FontWeight.bold, color: _navy)),
                SizedBox(height: 8),
                Text(
                  'بعد تحقق الخادم من رقم الحوالة أو QR وحالتها وصلاحيات الموظف، ستظهر بيانات المستفيد لمطابقة الهوية قبل الصرف.',
                  textAlign: TextAlign.center,
                ),
                SizedBox(height: 12),
                Text('صرف الحوالة غير متاح قبل ربط النظام',
                    style: TextStyle(color: Colors.black54, fontSize: 12)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
