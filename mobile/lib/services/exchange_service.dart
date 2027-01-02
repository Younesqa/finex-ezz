import 'dart:convert';

import 'package:http/http.dart' as http;

import '../session_context.dart';
import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'pending_operation_store.dart';
import 'transfer_service.dart'
    show
        TransferException,
        TransferKeyConflict,
        TransferOutcomeUnknown,
        PendingOperationExists,
        TransferRejected;

export 'transfer_service.dart'
    show TransferException, TransferOutcomeUnknown, TransferRejected;

/// [text] as a whole number of units of 10^-[decimals], or null when it is not
/// a positive decimal of that precision.
BigInt? parseDecimal(String text, int decimals) {
  final match = RegExp(r'^(\d{0,15})(?:\.(\d*))?$').firstMatch(text.trim());
  if (match == null) return null;
  final fraction = (match[2] ?? '').replaceFirst(RegExp(r'0+$'), '');
  if (fraction.length > decimals) return null;
  final value = BigInt.parse('0${match[1]}${fraction.padRight(decimals, '0')}');
  return value > BigInt.zero ? value : null;
}

/// The opposite of [parseDecimal], with at least [keep] decimals.
String formatDecimal(BigInt value, int decimals, {int keep = 2}) {
  final digits = value.toString().padLeft(decimals + 1, '0');
  final whole = digits.substring(0, digits.length - decimals);
  var fraction = digits.substring(digits.length - decimals);
  while (fraction.length > keep && fraction.endsWith('0')) {
    fraction = fraction.substring(0, fraction.length - 1);
  }
  return fraction.isEmpty ? whole : '$whole.$fraction';
}

/// A decimal string of the server without needless zeros.
String trimDecimal(Object value, {int keep = 2}) {
  final parts = '$value'.split('.');
  final fraction = (parts.length > 1 ? parts[1] : '').padRight(8, '0');
  return formatDecimal(BigInt.parse('${parts[0]}$fraction'), 8, keep: keep);
}

final BigInt _rateUnit = BigInt.from(100000000);

/// numerator / denominator rounded half up, as PostgreSQL rounds.
BigInt _divide(BigInt numerator, BigInt denominator) =>
    (numerator * BigInt.two + denominator) ~/ (denominator * BigInt.two);

/// Amounts in cents, rates in units of 10^-8.
BigInt quoteFor(BigInt base, BigInt rate) => _divide(base * rate, _rateUnit);
BigInt baseFor(BigInt quote, BigInt rate) => _divide(quote * _rateUnit, rate);
BigInt rateFor(BigInt base, BigInt quote) => _divide(quote * _rateUnit, base);

/// The managers' rates of one pair. Rates stay decimal strings.
class ExchangeRate {
  const ExchangeRate({
    required this.id,
    required this.pair,
    required this.buy,
    required this.sell,
    required this.margin,
    required this.updatedAt,
  });

  final int id;
  final String pair, buy, sell;

  /// How far, in percent, the rate of one exchange may differ.
  final String margin;
  final DateTime updatedAt;
}

class ExchangeOptions {
  ExchangeOptions.fromJson(Map<String, dynamic> json)
    : currencyIds = {
        for (final item in json['currencies'] as List)
          item['currency_code'] as String: item['currency_id'] as int,
      },
      approvalThresholdUsd = json['approval_threshold_usd'] == null
          ? null
          : trimDecimal(json['approval_threshold_usd'], keep: 0) {
    final codes = {
      for (final entry in currencyIds.entries) entry.value: entry.key,
    };
    for (final item in json['rates'] as List) {
      final base = codes[item['base_currency_id']];
      final quote = codes[item['quote_currency_id']];
      if (base == null || quote == null) continue;
      rates['$base/$quote'] = ExchangeRate(
        id: item['rate_id'] as int,
        pair: '$base/$quote',
        buy: trimDecimal(item['buy_rate']),
        sell: trimDecimal(item['sell_rate']),
        margin: trimDecimal(item['margin_percent'], keep: 0),
        updatedAt: DateTime.parse(item['updated_at'] as String).toLocal(),
      );
    }
  }

  final Map<String, int> currencyIds;
  final Map<String, ExchangeRate> rates = {};
  final String? approvalThresholdUsd;
}

class ExchangeRateChange {
  ExchangeRateChange.fromJson(this.pair, Map<String, dynamic> json)
    : buy = trimDecimal(json['new_buy_rate']),
      sell = trimDecimal(json['new_sell_rate']),
      margin = json['new_margin_percent'] == null
          ? null
          : trimDecimal(json['new_margin_percent'], keep: 0),
      changedAt = DateTime.parse(json['changed_at'] as String).toLocal();

  final String pair, buy, sell;
  final String? margin;
  final DateTime changedAt;
}

/// An exchange exactly as the server recorded it. Amounts stay decimal strings.
class ExchangeRecord {
  ExchangeRecord.fromJson(Map<String, dynamic> json)
    : id = json['transaction_id'] as int,
      isBuy = json['operation'] == 'buy',
      isQuick = json['category'] == 'quick',
      status = json['status'] as String,
      base = json['base_currency_code'] as String,
      quote = json['quote_currency_code'] as String,
      baseAmount = trimDecimal(json['base_amount']),
      quoteAmount = trimDecimal(json['quote_amount']),
      rate = trimDecimal(json['rate']),
      currentRate = json['current_rate'] == null
          ? null
          : trimDecimal(json['current_rate']),
      customerName = json['customer_name'] as String?,
      employeeId = json['employee_id'] as int,
      employeeName = json['employee_name'] as String,
      branchName = json['branch_name'] as String,
      notes = json['notes'] as String?,
      reviewNotes = json['review_notes'] as String?,
      reviewedBy = json['reviewed_by_name'] as String?,
      cancelReason = json['cancel_reason'] as String?,
      canCancel = json['can_cancel'] == true,
      createdAt = DateTime.parse(json['created_at'] as String).toLocal();

  final int id, employeeId;
  final bool isBuy, isQuick;
  final String status, base, quote, baseAmount, quoteAmount, rate;
  final String employeeName, branchName;
  final String? currentRate, customerName, notes, reviewNotes, reviewedBy;
  final DateTime createdAt;

  /// Why a completed exchange was taken back.
  final String? cancelReason;

  /// Whether the server lets the signed-in manager take it back now.
  final bool canCancel;

  bool get isPending => status == 'pending';
  bool get isCompleted => status == 'completed';

  /// Buying: the company receives the base currency and pays the quote currency.
  String get received => isBuy ? '$baseAmount $base' : '$quoteAmount $quote';
  String get paid => isBuy ? '$quoteAmount $quote' : '$baseAmount $base';

  String get statusLabel => switch (status) {
    'pending' => 'بانتظار موافقة المدير',
    'completed' => 'منفذة',
    'rejected' => 'مرفوضة',
    'cancelled' => 'ملغاة',
    _ => status,
  };
}

/// Buys and sells currency on the server. A request whose answer was lost is
/// kept on the device and can only be repeated with its own key.
class ExchangeService {
  ExchangeService({ApiClient? apiClient, PendingOperationStore? store})
    : _api = apiClient ?? ApiClient(),
      _store =
          store ?? PendingOperationStore(name: 'pending_exchange_operations');

  final ApiClient _api;
  final PendingOperationStore _store;

  /// One exchange at a time, whichever screen sends it.
  static bool _sending = false;

  Future<ExchangeOptions> options() => _read(
    () => _api.get(Uri.parse('${ApiConfig.exchangesEndpoint}/options')),
    (data) => ExchangeOptions.fromJson(_map(data)),
  );

  Future<List<ExchangeRecord>> list({bool pendingOnly = false}) => _read(
    () => _api.get(
      Uri.parse(ApiConfig.exchangesEndpoint).replace(
        queryParameters: {'limit': '100', if (pendingOnly) 'status': 'pending'},
      ),
    ),
    (data) => [
      for (final item in data as List) ExchangeRecord.fromJson(_map(item)),
    ],
  );

  /// [decision] is approve, reject or cancel. The server settles a request
  /// once, so repeating a decision whose answer was lost is harmless.
  Future<ExchangeRecord> decide(int id, String decision, {String? notes}) =>
      _read(
        () => _api.post(
          Uri.parse('${ApiConfig.exchangesEndpoint}/$id/decision'),
          body: {'decision': decision, 'notes': notes},
        ),
        (data) => ExchangeRecord.fromJson(_map(data)),
      );

  /// Takes a completed exchange back. The server does it once, so repeating a
  /// request whose answer was lost is harmless.
  Future<ExchangeRecord> cancel(int id, String reason) => _read(
    () => _api.post(
      Uri.parse('${ApiConfig.exchangesEndpoint}/$id/cancellation'),
      body: {'reason': reason},
    ),
    (data) => ExchangeRecord.fromJson(_map(data)),
  );

  Future<void> saveRate({
    required ExchangeOptions options,
    required String pair,
    required String buy,
    required String sell,
    required String margin,
  }) {
    final values = {
      'buy_rate': buy,
      'sell_rate': sell,
      'margin_percent': margin,
    };
    final existing = options.rates[pair];
    final codes = pair.split('/');
    return _read(
      () => existing == null
          ? _api.post(
              Uri.parse(ApiConfig.exchangeRatesEndpoint),
              body: {
                'base_currency_id': options.currencyIds[codes[0]],
                'quote_currency_id': options.currencyIds[codes[1]],
                ...values,
              },
            )
          : _api.patch(
              Uri.parse('${ApiConfig.exchangeRatesEndpoint}/${existing.id}'),
              body: values,
            ),
      (_) {},
    );
  }

  Future<List<ExchangeRateChange>> rateHistory(ExchangeOptions options) async {
    final changes = await Future.wait([
      for (final rate in options.rates.values)
        _read(
          () => _api.get(
            Uri.parse(
              '${ApiConfig.exchangeRatesEndpoint}/${rate.id}/history?limit=20',
            ),
          ),
          (data) => [
            for (final item in data as List)
              ExchangeRateChange.fromJson(rate.pair, _map(item)),
          ],
        ),
    ]);
    return changes.expand((items) => items).toList()
      ..sort((a, b) => b.changedAt.compareTo(a.changedAt));
  }

  /// The exchange whose result is unknown, if there is one.
  Future<PendingOperation?> unconfirmed() async {
    final user = FinExSession.username;
    if (user == null || _sending) return null;
    final operations = await _store.load(user);
    return operations.isEmpty ? null : operations.first;
  }

  Future<ExchangeRecord> create(
    Map<String, dynamic> payload, {
    required String summary,
  }) => _exclusively((user) async {
    final PendingOperation operation;
    try {
      if ((await _store.load(user)).isNotEmpty) {
        throw const PendingOperationExists();
      }
      final key = newUuid();
      operation = PendingOperation(
        key: key,
        type: TransferOperationType.exchange,
        reference: key,
        payload: payload,
        summary: summary,
        createdAt: DateTime.now(),
      );
      await _store.save(user, operation);
    } on TransferException {
      rethrow;
    } catch (_) {
      throw const TransferRejected(
        'تعذر حفظ مفتاح العملية على الجهاز، لذلك لم يُرسل أي طلب.',
      );
    }
    return _send(user, operation, firstAttempt: true);
  });

  /// Repeats a stored exchange with its original key and data.
  Future<ExchangeRecord> retry(PendingOperation operation) =>
      _exclusively((user) => _send(user, operation, firstAttempt: false));

  /// Drops an exchange whose key was refused, after the employee checked it.
  Future<void> dismissRefused(PendingOperation operation) async {
    if (!operation.keyRefused) {
      throw StateError('Only an operation with a refused key can be dismissed');
    }
    await _store.remove(FinExSession.username!, operation.key);
  }

  static Future<ExchangeRecord> _exclusively(
    Future<ExchangeRecord> Function(String user) action,
  ) async {
    final user = FinExSession.username;
    if (user == null) {
      throw const TransferRejected(
        'انتهت الجلسة. سجّل الدخول ثم أعد المحاولة.',
      );
    }
    if (_sending) throw const PendingOperationExists();
    _sending = true;
    try {
      return await action(user);
    } finally {
      _sending = false;
    }
  }

  Future<ExchangeRecord> _send(
    String user,
    PendingOperation operation, {
    required bool firstAttempt,
  }) async {
    Never unknown(String message) =>
        throw TransferOutcomeUnknown(operation, message);

    // A leftover operation is harmless: a retry only replays it.
    Future<void> forget() async {
      try {
        await _store.remove(user, operation.key);
      } catch (_) {}
    }

    // Refusals issued before the server looks at the key say nothing about an
    // earlier attempt, so they are final only for the first one.
    Future<Never> refusedEarly(String message) async {
      if (!firstAttempt) unknown(message);
      await forget();
      throw TransferRejected(message);
    }

    final http.Response response;
    try {
      response = await _api.post(
        Uri.parse(ApiConfig.exchangesEndpoint),
        headers: {'Idempotency-Key': operation.key},
        body: operation.payload,
      );
    } on NetworkError {
      unknown('انقطع الاتصال قبل وصول رد الخادم. نتيجة العملية غير مؤكدة.');
    } on TimeoutError {
      unknown('انتهت مهلة انتظار الخادم. نتيجة العملية غير مؤكدة.');
    } on ApiClientException catch (error) {
      return refusedEarly(describeApiError(error));
    } catch (_) {
      unknown('حدث خطأ أثناء الإرسال. نتيجة العملية غير مؤكدة.');
    }

    final status = response.statusCode;
    if (status >= 200 && status < 300) {
      final ExchangeRecord record;
      try {
        record = ExchangeRecord.fromJson(_map(_decode(response)));
      } catch (_) {
        unknown('وصل رد غير مكتمل من الخادم. نتيجة العملية غير مؤكدة.');
      }
      await forget();
      return record;
    }
    if (response.headers['idempotency-status'] == 'conflict') {
      final refused = operation.refused();
      try {
        await _store.save(user, refused);
      } catch (_) {
        // Unchanged; a retry reports the conflict again.
      }
      throw TransferKeyConflict(refused);
    }
    if (status == 400 || status == 409) {
      // The server checked the key first and then rolled the exchange back.
      await forget();
      throw TransferRejected(_detail(response));
    }
    if (status == 401 || status == 404 || status == 405 || status == 422) {
      return refusedEarly(_detail(response));
    }
    unknown('تعذر على الخادم إكمال الطلب ($status). نتيجة العملية غير مؤكدة.');
  }

  static Future<T> _read<T>(
    Future<http.Response> Function() request,
    T Function(dynamic data) parse,
  ) async {
    final http.Response response;
    try {
      response = await request();
    } on ApiClientException catch (error) {
      throw TransferRejected(describeApiError(error));
    }
    if (response.statusCode != 200 && response.statusCode != 201) {
      throw TransferRejected(_detail(response));
    }
    try {
      return parse(_decode(response));
    } catch (_) {
      throw const TransferRejected('استجابة غير صالحة من الخادم.');
    }
  }
}

Map<String, dynamic> _map(dynamic data) =>
    Map<String, dynamic>.from(data as Map);

dynamic _decode(http.Response response) =>
    jsonDecode(utf8.decode(response.bodyBytes));

String _detail(http.Response response) {
  Object? body;
  try {
    body = _decode(response);
  } catch (_) {
    body = null;
  }
  return ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message;
}
