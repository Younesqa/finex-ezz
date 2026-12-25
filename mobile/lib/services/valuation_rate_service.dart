import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

class ValuationRateException implements Exception {
  const ValuationRateException(this.message);

  final String message;

  @override
  String toString() => message;
}

class ValuationCurrency {
  ValuationCurrency.fromJson(Map<String, dynamic> json)
    : id = json['currency_id'] as int,
      code = json['currency_code'] as String,
      enabled = json['enabled'] as bool;

  final int id;
  final String code;
  final bool enabled;
}

enum ValuationRateStatus { current, scheduled, superseded, cancelled }

class ValuationRate {
  ValuationRate.fromJson(Map<String, dynamic> json)
    : id = json['valuation_id'] as int,
      currencyCode = json['currency_code'] as String,
      baseCurrencyCode = json['base_currency_code'] as String,
      usdPerUnit = _trim(json['usd_per_unit'] as String),
      effectiveAt = DateTime.parse(json['effective_at'] as String).toLocal(),
      approvalSource = json['approval_source'] as String,
      notes = json['notes'] as String?,
      createdAt = DateTime.parse(json['created_at'] as String).toLocal(),
      createdBy = json['created_by_name'] as String?,
      cancelledBy = json['cancelled_by_name'] as String?,
      status = ValuationRateStatus.values.byName(json['status'] as String);

  final int id;
  final String currencyCode, baseCurrencyCode, usdPerUnit, approvalSource;
  final DateTime effectiveAt, createdAt;
  final String? notes, createdBy, cancelledBy;
  final ValuationRateStatus status;

  static String _trim(String value) =>
      value.contains('.') ? value.replaceFirst(RegExp(r'\.?0+$'), '') : value;
}

class ValuationRates {
  ValuationRates.fromJson(Map<String, dynamic> json)
    : currencies = [
        for (final item in json['currencies'] as List)
          ValuationCurrency.fromJson(Map<String, dynamic>.from(item as Map)),
      ],
      rates = [
        for (final item in json['rates'] as List)
          ValuationRate.fromJson(Map<String, dynamic>.from(item as Map)),
      ];

  final List<ValuationCurrency> currencies;
  final List<ValuationRate> rates;
}

/// Official accounting rates. Only the backend decides who may change them.
class ValuationRateService {
  ValuationRateService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  Future<ValuationRates> load() =>
      _send(() => _api.get(Uri.parse(ApiConfig.valuationRatesEndpoint)));

  /// Without [effectiveAt] the rate applies from its registration.
  Future<ValuationRates> add({
    required int currencyId,
    required String usdPerUnit,
    required String approvalSource,
    DateTime? effectiveAt,
    String? notes,
  }) => _send(
    () => _api.post(
      Uri.parse(ApiConfig.valuationRatesEndpoint),
      body: {
        'currency_id': currencyId,
        'usd_per_unit': usdPerUnit,
        'approval_source': approvalSource,
        'effective_at': effectiveAt?.toUtc().toIso8601String(),
        'notes': notes,
      },
    ),
  );

  Future<ValuationRates> cancel(int rateId) => _send(
    () => _api.post(
      Uri.parse('${ApiConfig.valuationRatesEndpoint}/$rateId/cancel'),
    ),
  );

  Future<ValuationRates> _send(Future<http.Response> Function() request) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw ValuationRateException(describeApiError(error));
    }
    Object? body;
    try {
      body = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode == 200 || response.statusCode == 201) {
        return ValuationRates.fromJson(Map<String, dynamic>.from(body as Map));
      }
    } catch (_) {
      throw const ValuationRateException('استجابة غير صالحة من الخادم.');
    }
    throw ValuationRateException(
      ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message,
    );
  }
}
