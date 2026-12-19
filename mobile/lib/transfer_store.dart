import 'package:flutter/foundation.dart';

class TransferRecord {
  final String number, sender, recipient, senderCity, recipientCity;
  final String recipientPhone, currency, notes, method;
  final double amount, fee;
  final String? receivingBranchId, receivingBranchName;
  final DateTime createdAt;
  const TransferRecord({required this.number, required this.sender, required this.recipient, required this.senderCity, required this.recipientCity, required this.recipientPhone, required this.currency, required this.notes, required this.method, this.receivingBranchId, this.receivingBranchName, required this.amount, required this.fee, required this.createdAt});
  double get total => amount + fee;
}

// UI-only in-memory state. Replace with backend API calls later.
final ValueNotifier<List<TransferRecord>> transferRecords = ValueNotifier([]);

// Demo tariff; backend must provide manager-controlled fees and enabled currencies.
const demoCurrencies = ['ILS', 'USD', 'JOD'];
double demoFee(String currency, double amount) {
  if (amount <= 0) return 0;
  final fees = currency == 'ILS' ? [5.0, 10.0, 15.0, 25.0] : [2.0, 4.0, 6.0, 10.0];
  if (amount <= 1000) return fees[0];
  if (amount <= 2000) return fees[1];
  if (amount <= 3000) return fees[2];
  if (amount <= 5000) return fees[3];
  return double.parse((amount * (currency == 'ILS' ? .005 : .003)).toStringAsFixed(2));
}
