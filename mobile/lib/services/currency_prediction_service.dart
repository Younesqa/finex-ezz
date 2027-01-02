import 'dart:convert';

import 'package:http/http.dart' as http;

import '../currency_predictions_screen.dart' show CurrencyPrediction;
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

class CurrencyPredictionException implements Exception {
  const CurrencyPredictionException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// The predictions of today. The server asks the model and keeps its answer.
class CurrencyPredictionService {
  CurrencyPredictionService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  Future<List<CurrencyPrediction>> load() async {
    final http.Response response;
    try {
      response = await _api.request(
        'GET',
        Uri.parse(ApiConfig.currencyPredictionsEndpoint),
        // The first request of a day waits for the model.
        requestTimeout: const Duration(seconds: 35),
      );
    } on ApiClientException catch (error) {
      throw CurrencyPredictionException(describeApiError(error));
    }
    Object? body;
    try {
      body = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode == 200) {
        return [
          for (final item in body as List)
            CurrencyPrediction.fromJson(Map<String, dynamic>.from(item as Map)),
        ];
      }
    } catch (_) {
      throw const CurrencyPredictionException('استجابة غير صالحة من الخادم.');
    }
    throw CurrencyPredictionException(
      ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message,
    );
  }
}
