import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'transfer_service.dart' show TransferRejected;

export 'transfer_service.dart' show TransferException, TransferRejected;

/// One currency of a shift. Amounts stay decimal strings.
class ShiftCurrency {
  ShiftCurrency.fromJson(Map<String, dynamic> json)
    : currencyId = json['currency_id'] as int,
      currency = json['currency_code'] as String,
      opening = '${json['opening_balance']}',
      totalIn = '${json['total_in']}',
      totalOut = '${json['total_out']}',
      expected = '${json['expected']}',
      counted = json['counted'] as String?,
      difference = json['difference'] as String?;

  final int currencyId;
  final String currency, opening, totalIn, totalOut, expected;

  /// Null while the shift is open.
  final String? counted, difference;
}

class CashboxClosing {
  CashboxClosing.fromJson(Map<String, dynamic> json)
    : id = json['closing_id'] as int,
      status = json['status'] as String,
      employee = json['employee_name'] as String,
      openedAt = _time(json['opened_at']),
      createdAt = _time(json['created_at'])!,
      notes = json['notes'] as String?,
      decidedBy = json['decided_by_name'] as String?,
      decidedAt = _time(json['decided_at']),
      reason = json['decision_reason'] as String?,
      voucherId = json['journal_entry_id'] as int?,
      reopenedAt = _time(json['reopened_at']),
      currencies = _currencies(json);

  final int id;
  final String status, employee;
  final DateTime createdAt;
  final DateTime? openedAt, decidedAt, reopenedAt;
  final String? notes, decidedBy, reason;

  /// Of the differences; null if there were none, or not yet.
  final int? voucherId;
  final List<ShiftCurrency> currencies;

  static const statusLabels = {
    'pending': 'بانتظار موافقة مدير الفرع',
    'closed': 'مغلق',
    'rejected': 'مرفوض',
    'cancelled': 'ملغى',
  };

  bool get isPending => status == 'pending';
  String get statusLabel => statusLabels[status] ?? status;

  /// Such as "عجز 5.00 USD، زيادة 1.00 ILS"; empty if the cash agreed.
  String get differences => [
    for (final item in currencies)
      ?describeDifference(item.difference!, item.currency),
  ].join('، ');
}

/// Null if there is none.
String? describeDifference(String difference, String currency) =>
    difference.startsWith('-')
    ? 'عجز ${difference.substring(1)} $currency'
    : RegExp('[1-9]').hasMatch(difference)
    ? 'زيادة $difference $currency'
    : null;

/// The own cashbox now. [closing] keeps it from being open.
class CashboxShift {
  CashboxShift.fromJson(Map<String, dynamic> json)
    : openedAt = _time(json['opened_at']),
      currencies = _currencies(json),
      closing = json['closing'] == null
          ? null
          : CashboxClosing.fromJson(_map(json['closing']));

  final DateTime? openedAt;
  final List<ShiftCurrency> currencies;
  final CashboxClosing? closing;
}

typedef CashCount = ({int currencyId, String expected, String counted});

/// The server closes, decides and opens once, so nothing here needs a key:
/// after a lost answer the shift is read again.
class CashboxClosingService {
  CashboxClosingService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  static const int pageSize = 50;
  static const _closings = '${ApiConfig.baseUrl}/cashboxes/closings';

  Future<CashboxShift> shift() => _call(
    () => _api.get(Uri.parse('${ApiConfig.baseUrl}/cashboxes/shift')),
    (data) => CashboxShift.fromJson(_map(data)),
  );

  /// Newest first: for a manager those of the branch, else the own ones.
  Future<List<CashboxClosing>> closings({String? status, int? beforeId}) =>
      _call(
        () => _api.get(
          Uri.parse(_closings).replace(
            queryParameters: {
              'status': ?status,
              if (beforeId != null) 'before_id': '$beforeId',
              'limit': '$pageSize',
            },
          ),
        ),
        (data) => [
          for (final item in data as List) CashboxClosing.fromJson(_map(item)),
        ],
      );

  Future<CashboxClosing> close(List<CashCount> counts, {String? notes}) =>
      _call(
        () => _api.post(
          Uri.parse(_closings),
          body: {
            'counts': [
              for (final item in counts)
                {
                  'currency_id': item.currencyId,
                  'expected': item.expected,
                  'counted': item.counted,
                },
            ],
            'notes': ?notes,
          },
        ),
        (data) => CashboxClosing.fromJson(_map(data)),
      );

  Future<CashboxClosing> decide(
    int id, {
    required bool approve,
    String? reason,
  }) => _call(
    () => _api.post(
      Uri.parse('$_closings/$id/decision'),
      body: {'decision': approve ? 'approve' : 'reject', 'reason': ?reason},
    ),
    (data) => CashboxClosing.fromJson(_map(data)),
  );

  Future<CashboxClosing> cancel(int id) => _call(
    () => _api.post(Uri.parse('$_closings/$id/cancel'), body: const {}),
    (data) => CashboxClosing.fromJson(_map(data)),
  );

  Future<CashboxShift> openShift(int id) => _call(
    () => _api.post(Uri.parse('$_closings/$id/reopen'), body: const {}),
    (data) => CashboxShift.fromJson(_map(data)),
  );

  Future<T> _call<T>(
    Future<http.Response> Function() send,
    T Function(dynamic data) parse,
  ) async {
    final http.Response response;
    try {
      response = await send();
    } on ApiClientException catch (error) {
      throw TransferRejected(describeApiError(error));
    }
    Object? body;
    try {
      body = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode == 200 || response.statusCode == 201) {
        return parse(body);
      }
    } catch (_) {
      if (response.statusCode < 300) {
        throw const TransferRejected('استجابة غير صالحة من الخادم.');
      }
    }
    throw TransferRejected(
      ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message,
    );
  }
}

Map<String, dynamic> _map(Object? value) =>
    Map<String, dynamic>.from(value as Map);

DateTime? _time(Object? value) =>
    value == null ? null : DateTime.parse(value as String);

List<ShiftCurrency> _currencies(Map<String, dynamic> json) => [
  for (final item in json['currencies'] as List)
    ShiftCurrency.fromJson(_map(item)),
];
