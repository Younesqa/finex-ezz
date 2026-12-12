
import 'dart:convert';

import 'api_config.dart';
import 'api_client.dart';

class CashboxService {
  final ApiClient _apiClient = ApiClient();

  Future<List<Map<String, dynamic>>> getBalances() async {
    final response = await _apiClient.get(
      Uri.parse(ApiConfig.cashboxBalancesEndpoint),
    );

    final dynamic data;

    try {
      data = jsonDecode(response.body);
    } catch (_) {
      throw Exception('استجابة غير صالحة من الخادم.');
    }

    if (response.statusCode != 200) {
      throw Exception(
        data is Map
            ? data['detail'] ?? 'فشل تحميل أرصدة الصناديق'
            : 'فشل تحميل أرصدة الصناديق',
      );
    }

    if (data is! Map || data['balances'] is! List) {
      throw Exception('استجابة الخادم غير صحيحة.');
    }

    return (data['balances'] as List)
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
  }
}
