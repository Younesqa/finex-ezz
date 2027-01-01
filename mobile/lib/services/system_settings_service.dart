import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';
import 'transfer_service.dart' show TransferRejected;

export 'transfer_service.dart' show TransferException, TransferRejected;

/// What the printed receipts show. The defaults hold until a manager has set up
/// the company.
class ReceiptSettings {
  const ReceiptSettings({
    this.nameAr,
    this.nameEn,
    this.phone,
    this.address,
    this.email,
    this.logo,
    this.showLogo = true,
    this.showAddress = true,
    this.footer,
    this.paper = 'A4',
  });

  ReceiptSettings.fromJson(Map<String, dynamic> json)
    : nameAr = json['company_name_ar'] as String?,
      nameEn = json['company_name_en'] as String?,
      phone = json['company_phone'] as String?,
      address = json['company_address'] as String?,
      email = json['company_email'] as String?,
      logo = json['company_logo'] == null
          ? null
          : base64Decode(json['company_logo'] as String),
      showLogo = json['receipt_show_logo'] as bool,
      showAddress = json['receipt_show_address'] as bool,
      footer = json['receipt_footer'] as String?,
      paper = json['receipt_paper'] as String;

  final String? nameAr, nameEn, phone, address, email, footer;
  final Uint8List? logo;
  final bool showLogo, showAddress;

  /// A4 or 80mm: the size that is offered first.
  final String paper;
}

/// The settings of the company, which apply to all branches. Amounts stay
/// decimal strings.
class SystemSettings {
  SystemSettings.fromJson(Map<String, dynamic> json)
    : receipt = ReceiptSettings.fromJson(json),
      transferMax = _text(json['transfer_max_usd']),
      transferApproval = _text(json['transfer_approval_threshold_usd']),
      exchangeApproval = _text(json['exchange_approval_threshold_usd']),
      customerIdentification = _text(
        json['customer_identification_threshold_usd'],
      ),
      passwordMinLength = json['password_min_length'] as int,
      accessTokenMinutes = json['access_token_minutes'] as int,
      updatedAt = json['updated_at'] == null
          ? null
          : DateTime.parse(json['updated_at'] as String),
      updatedBy = json['updated_by_name'] as String?;

  final ReceiptSettings receipt;

  /// Null: no limit.
  final String? transferMax;
  final String? transferApproval, exchangeApproval, customerIdentification;
  final int passwordMinLength, accessTokenMinutes;
  final DateTime? updatedAt;
  final String? updatedBy;

  static String? _text(Object? value) => value == null ? null : '$value';
}

class SystemSettingsService {
  SystemSettingsService({ApiClient? apiClient})
    : _api = apiClient ?? ApiClient();

  final ApiClient _api;

  static final _uri = Uri.parse('${ApiConfig.baseUrl}/system-settings');

  Future<SystemSettings> read() =>
      _call(() => _api.get(_uri), SystemSettings.fromJson);

  /// Only what is in [changes] is changed; null clears it.
  Future<SystemSettings> update(Map<String, Object?> changes) => _call(
    () => _api.patch(_uri, body: changes),
    SystemSettings.fromJson,
  );

  /// Without an answer a receipt is still printed, with the defaults.
  Future<ReceiptSettings> forReceipt() async {
    try {
      return await _call(
        () => _api.get(Uri.parse('$_uri/receipt')),
        ReceiptSettings.fromJson,
      );
    } catch (_) {
      return const ReceiptSettings();
    }
  }

  Future<T> _call<T>(
    Future<http.Response> Function() send,
    T Function(Map<String, dynamic> json) parse,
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
      if (response.statusCode == 200) {
        return parse(Map<String, dynamic>.from(body as Map));
      }
    } catch (_) {
      if (response.statusCode == 200) {
        throw const TransferRejected('استجابة غير صالحة من الخادم.');
      }
    }
    throw TransferRejected(
      ApiFailure(body, 'رفض الخادم الطلب (${response.statusCode}).').message,
    );
  }
}
