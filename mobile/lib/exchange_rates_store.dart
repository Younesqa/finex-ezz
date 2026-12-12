import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';

const exchangeRatePairs = ['USD/ILS', 'EUR/ILS', 'JOD/ILS', 'USD/JOD'];

class ExchangeRateEntry {
  final String pair;
  final double buy;
  final double sell;
  final DateTime updatedAt;
  const ExchangeRateEntry(this.pair, this.buy, this.sell, this.updatedAt);

  Map<String, dynamic> toJson() => {
    'pair': pair, 'buy': buy, 'sell': sell,
    'updatedAt': updatedAt.toIso8601String(),
  };

  factory ExchangeRateEntry.fromJson(Map<String, dynamic> json) => ExchangeRateEntry(
    json['pair'] as String,
    (json['buy'] as num).toDouble(),
    (json['sell'] as num).toDouble(),
    DateTime.parse(json['updatedAt'] as String),
  );
}

class ExchangeRatesStore {
  static const _currentKey = 'finex_demo_exchange_rates_v1';
  static const _historyKey = 'finex_demo_exchange_rate_history_v1';

  static Future<Map<String, ExchangeRateEntry>> load() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_currentKey);
    if (raw == null) return {};
    try {
      final data = jsonDecode(raw) as Map<String, dynamic>;
      return data.map((key, value) => MapEntry(key,
        ExchangeRateEntry.fromJson(Map<String, dynamic>.from(value as Map))));
    } catch (_) { return {}; }
  }

  static Future<List<ExchangeRateEntry>> history() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_historyKey);
    if (raw == null) return [];
    try {
      return (jsonDecode(raw) as List).map((e) =>
        ExchangeRateEntry.fromJson(Map<String, dynamic>.from(e as Map))).toList();
    } catch (_) { return []; }
  }

  static Future<void> save(String pair, double buy, double sell) async {
    if (!exchangeRatePairs.contains(pair) || !buy.isFinite || !sell.isFinite || buy <= 0 || sell <= 0) {
      throw ArgumentError('أسعار غير صالحة');
    }
    final prefs = await SharedPreferences.getInstance();
    final current = await load();
    final oldHistory = await history();
    final entry = ExchangeRateEntry(pair, buy, sell, DateTime.now());
    current[pair] = entry;
    oldHistory.insert(0, entry);
    final currentJson = jsonEncode(current.map((key, value) => MapEntry(key, value.toJson())));
    final historyJson = jsonEncode(oldHistory.map((e) => e.toJson()).toList());
    final savedCurrent = await prefs.setString(_currentKey, currentJson);
    final savedHistory = await prefs.setString(_historyKey, historyJson);
    if (!savedCurrent || !savedHistory) throw StateError('تعذر حفظ الأسعار محلياً');
  }
}
