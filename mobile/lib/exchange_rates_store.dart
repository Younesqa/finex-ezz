import 'services/exchange_service.dart';

/// Every pair that the server accepts: the order of the currencies is fixed.
const exchangeRatePairs = [
  'USD/ILS',
  'EUR/ILS',
  'JOD/ILS',
  'USD/JOD',
  'USD/EUR',
  'JOD/EUR',
];

class ExchangeRateEntry {
  ExchangeRateEntry(ExchangeRate rate)
    : buy = double.parse(rate.buy),
      sell = double.parse(rate.sell);

  final double buy, sell;
}

class ExchangeRatesStore {
  /// The managers' rates for the dashboard; none while they cannot be loaded.
  static Future<Map<String, ExchangeRateEntry>> load() async {
    try {
      return (await ExchangeService().options()).rates.map(
        (pair, rate) => MapEntry(pair, ExchangeRateEntry(rate)),
      );
    } catch (_) {
      return {};
    }
  }
}
