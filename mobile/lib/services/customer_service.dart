import 'dart:convert';
import 'dart:typed_data';

import 'api_client.dart';
import 'api_config.dart';

class CustomerModel {
  final int customerId;
  final String? fullNameAr;
  final String? fullNameEn;
  final String? street;
  final String? city;
  final String? phone;
  final String? country;
  final String? workSector;
  final String? profession;
  final String? notes;
  final String? customerStatus;
  final String? documentType;
  final String? documentNumber;
  final bool hasDocumentImage;
  final int? branchId;
  final int? createdByUserId;
  final bool isActive;
  final DateTime? createdAt;

  const CustomerModel({
    required this.customerId,
    this.fullNameAr,
    this.fullNameEn,
    this.street,
    this.city,
    this.phone,
    this.country,
    this.workSector,
    this.profession,
    this.notes,
    this.customerStatus,
    this.documentType,
    this.documentNumber,
    this.hasDocumentImage = false,
    this.branchId,
    this.createdByUserId,
    this.isActive = true,
    this.createdAt,
  });

  factory CustomerModel.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['customer_id']);
    if (id == null) {
      throw const FormatException('استجابة بيانات الزبون غير صالحة.');
    }
    return CustomerModel(
      customerId: id,
      fullNameAr: json['full_name_ar'] as String?,
      fullNameEn: json['full_name_en'] as String?,
      street: json['street'] as String?,
      city: json['city'] as String?,
      phone: json['phone'] as String?,
      country: json['country'] as String?,
      workSector: json['work_sector'] as String?,
      profession: json['profession'] as String?,
      notes: json['notes'] as String?,
      customerStatus: json['customer_status'] as String?,
      documentType: json['document_type'] as String?,
      documentNumber: json['document_number'] as String?,
      hasDocumentImage: json['has_document_image'] == true,
      branchId: _asInt(json['branch_id']),
      createdByUserId: _asInt(json['created_by_user_id']),
      isActive: json['is_active'] != false,
      createdAt: json['created_at'] == null
          ? null
          : DateTime.tryParse(json['created_at'].toString()),
    );
  }
}

class CustomerDocumentExtraction {
  final String? fullNameArabic;
  final String? fullNameEnglish;
  final String? documentNumber;
  final String? country;
  final String? city;

  const CustomerDocumentExtraction({
    this.fullNameArabic,
    this.fullNameEnglish,
    this.documentNumber,
    this.country,
    this.city,
  });

  factory CustomerDocumentExtraction.fromJson(Map<String, dynamic> json) {
    return CustomerDocumentExtraction(
      fullNameArabic: json['full_name_ar'] as String?,
      fullNameEnglish: json['full_name_en'] as String?,
      documentNumber: json['document_number'] as String?,
      country: json['country'] as String?,
      city: json['city'] as String?,
    );
  }
}

class CustomerTransactionModel {
  final int transactionId;
  final String transactionType;
  final String transactionStatus;
  final DateTime? createdAt;
  final String amount;
  final String fromCurrency;
  final String? convertedAmount;
  final String toCurrency;
  final String? exchangeRate;
  final String? transferReference;
  final String? payoutStatus;
  final String? branchName;
  final String? employeeName;

  const CustomerTransactionModel({
    required this.transactionId,
    required this.transactionType,
    required this.transactionStatus,
    this.createdAt,
    required this.amount,
    required this.fromCurrency,
    this.convertedAmount,
    required this.toCurrency,
    this.exchangeRate,
    this.transferReference,
    this.payoutStatus,
    this.branchName,
    this.employeeName,
  });

  factory CustomerTransactionModel.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['transaction_id']);
    if (id == null) {
      throw const FormatException('استجابة سجل العملية غير صالحة.');
    }
    return CustomerTransactionModel(
      transactionId: id,
      transactionType: json['transaction_type']?.toString() ?? '',
      transactionStatus: json['transaction_status']?.toString() ?? '',
      createdAt: DateTime.tryParse(json['created_at']?.toString() ?? ''),
      amount: json['amount']?.toString() ?? '0',
      fromCurrency: json['from_currency']?.toString() ?? '',
      convertedAmount: json['converted_amount']?.toString(),
      toCurrency: json['to_currency']?.toString() ?? '',
      exchangeRate: json['exchange_rate']?.toString(),
      transferReference: json['transfer_reference'] as String?,
      payoutStatus: json['payout_status'] as String?,
      branchName: json['branch_name'] as String?,
      employeeName: json['employee_name'] as String?,
    );
  }
}

class CustomerStatement {
  final int customerId;
  final String customerName;
  final List<CustomerTransactionModel> items;
  final bool hasMore;
  final List<String> currencies;

  const CustomerStatement({
    required this.customerId,
    required this.customerName,
    required this.items,
    required this.hasMore,
    required this.currencies,
  });

  factory CustomerStatement.fromJson(Map<String, dynamic> json) {
    final customerId = _asInt(json['customer_id']);
    if (customerId == null || json['items'] is! List) {
      throw const FormatException('استجابة كشف التعاملات غير صالحة.');
    }
    return CustomerStatement(
      customerId: customerId,
      customerName: json['customer_name']?.toString() ?? '',
      items: (json['items'] as List)
          .map(
            (item) => CustomerTransactionModel.fromJson(
              Map<String, dynamic>.from(item as Map),
            ),
          )
          .toList(),
      hasMore: json['has_more'] == true,
      currencies: (json['currencies'] as List? ?? const [])
          .map((currency) => currency.toString())
          .toList(),
    );
  }
}

class BeneficiaryModel {
  final int beneficiaryId;
  final int customerId;
  final String fullNameAr;
  final String? fullNameEn;
  final String? phone;
  final String country;
  final String? city;
  final String? address;
  final String? documentType;
  final String? documentNumber;
  final DateTime? createdAt;

  const BeneficiaryModel({
    required this.beneficiaryId,
    required this.customerId,
    required this.fullNameAr,
    this.fullNameEn,
    this.phone,
    required this.country,
    this.city,
    this.address,
    this.documentType,
    this.documentNumber,
    this.createdAt,
  });

  factory BeneficiaryModel.fromJson(Map<String, dynamic> json) {
    return BeneficiaryModel(
      beneficiaryId: json['beneficiary_id'] as int,
      customerId: json['customer_id'] as int,
      fullNameAr: json['full_name_ar'] as String,
      fullNameEn: json['full_name_en'] as String?,
      phone: json['phone'] as String?,
      country: json['country'] as String,
      city: json['city'] as String?,
      address: json['address'] as String?,
      documentType: json['document_type'] as String?,
      documentNumber: json['document_number'] as String?,
      createdAt: json['created_at'] == null
          ? null
          : DateTime.tryParse(json['created_at'].toString()),
    );
  }

  Map<String, dynamic> toJson() => {
    'customer_id': customerId,
    'full_name_ar': fullNameAr,
    'full_name_en': fullNameEn,
    'phone': phone,
    'country': country,
    'city': city,
    'address': address,
    'document_type': documentType,
    'document_number': documentNumber,
  };
}

class CustomerService {
  final ApiClient _apiClient;

  CustomerService({ApiClient? apiClient})
    : _apiClient = apiClient ?? ApiClient();

  String get _baseEndpoint => ApiConfig.customersEndpoint;

  Future<List<CustomerModel>> getCustomers({
    String? search,
    int? branchId,
    String? city,
    String? documentType,
    String? customerStatus,
    bool? isActive,
    int skip = 0,
    int limit = 50,
  }) async {
    final uri = Uri.parse(_baseEndpoint).replace(
      queryParameters: {
        ...?_optionalQuery('search', search),
        ...?_optionalQuery('branch_id', branchId?.toString()),
        ...?_optionalQuery('city', city),
        ...?_optionalQuery('document_type', documentType),
        ...?_optionalQuery('customer_status', customerStatus),
        ...?_optionalQuery('is_active', isActive?.toString()),
        'skip': '$skip',
        'limit': '$limit',
      },
    );
    final response = await _apiClient.get(uri);
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تحميل قائمة الزبائن');
    }
    if (data is! List) {
      throw Exception('استجابة قائمة الزبائن غير صحيحة.');
    }
    return data
        .map(
          (item) =>
              CustomerModel.fromJson(Map<String, dynamic>.from(item as Map)),
        )
        .toList();
  }

  Future<CustomerModel> getCustomer(int customerId) async {
    final response = await _apiClient.get(
      Uri.parse('$_baseEndpoint/$customerId'),
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تحميل بيانات الزبون');
    }
    return CustomerModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<CustomerModel> createCustomer(Map<String, dynamic> payload) async {
    final response = await _apiClient.post(
      Uri.parse(_baseEndpoint),
      body: payload,
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 201) {
      throw _apiError(data, 'فشل إضافة الزبون');
    }
    return CustomerModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<CustomerModel> updateCustomer(
    int customerId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _apiClient.patch(
      Uri.parse('$_baseEndpoint/$customerId'),
      body: payload,
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تعديل بيانات الزبون');
    }
    return CustomerModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<CustomerModel> updateCustomerStatus(
    int customerId,
    bool isActive,
  ) async {
    final response = await _apiClient.patch(
      Uri.parse('$_baseEndpoint/$customerId/status'),
      body: {'is_active': isActive},
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تغيير حالة الزبون');
    }
    return CustomerModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<bool> checkDocument(String documentType, String documentNumber) async {
    final response = await _apiClient.post(
      Uri.parse('$_baseEndpoint/check-document'),
      body: {'document_type': documentType, 'document_number': documentNumber},
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'تعذر التحقق من رقم الوثيقة');
    }
    if (data is! Map || data['exists'] is! bool) {
      throw Exception('استجابة التحقق من الوثيقة غير صحيحة.');
    }
    return data['exists'] as bool;
  }

  Future<CustomerDocumentExtraction> extractDocument({
    required String documentType,
    required String imageBase64,
  }) async {
    final response = await _apiClient.post(
      Uri.parse('$_baseEndpoint/extract-document'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'document_type': documentType,
        'document_image_base64': imageBase64,
      }),
      requestTimeout: const Duration(seconds: 130),
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'تعذر استخراج بيانات الوثيقة');
    }
    return CustomerDocumentExtraction.fromJson(
      Map<String, dynamic>.from(data as Map),
    );
  }

  Future<Uint8List> getDocumentImage(int customerId) async {
    final response = await _apiClient.get(
      Uri.parse('$_baseEndpoint/$customerId/document'),
    );
    if (response.statusCode != 200) {
      throw _apiError(_decodeResponse(response), 'تعذر تحميل صورة الوثيقة');
    }
    return response.bodyBytes;
  }

  Future<CustomerStatement> getStatement({
    required int customerId,
    DateTime? from,
    DateTime? to,
    String? transactionType,
    String? currency,
    int skip = 0,
    int limit = 50,
  }) async {
    final uri = Uri.parse('$_baseEndpoint/$customerId/statement').replace(
      queryParameters: {
        ...?_optionalQuery('from', from == null ? null : _dateOnly(from)),
        ...?_optionalQuery('to', to == null ? null : _dateOnly(to)),
        ...?_optionalQuery('transaction_type', transactionType),
        ...?_optionalQuery('currency', currency),
        'skip': '$skip',
        'limit': '$limit',
      },
    );
    final response = await _apiClient.get(uri);
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'تعذر تحميل كشف التعاملات');
    }
    return CustomerStatement.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<Uint8List> exportStatementCsv({
    required int customerId,
    DateTime? from,
    DateTime? to,
    String? transactionType,
    String? currency,
  }) async {
    final uri = Uri.parse('$_baseEndpoint/$customerId/statement/export')
        .replace(
          queryParameters: {
            ...?_optionalQuery('from', from == null ? null : _dateOnly(from)),
            ...?_optionalQuery('to', to == null ? null : _dateOnly(to)),
            ...?_optionalQuery('transaction_type', transactionType),
            ...?_optionalQuery('currency', currency),
          },
        );
    final response = await _apiClient.get(uri);
    if (response.statusCode != 200) {
      throw _apiError(_decodeResponse(response), 'تعذر تصدير كشف التعاملات');
    }
    return response.bodyBytes;
  }

  Future<List<BeneficiaryModel>> getBeneficiaries(int customerId) async {
    final response = await _apiClient.get(
      Uri.parse('$_baseEndpoint/$customerId/beneficiaries'),
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تحميل المستفيدين');
    }
    if (data is! List) {
      throw Exception('استجابة المستفيدين غير صحيحة.');
    }
    return data
        .map(
          (item) =>
              BeneficiaryModel.fromJson(Map<String, dynamic>.from(item as Map)),
        )
        .toList();
  }

  Future<BeneficiaryModel> createBeneficiary(
    int customerId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _apiClient.post(
      Uri.parse('$_baseEndpoint/$customerId/beneficiaries'),
      body: {...payload, 'customer_id': customerId},
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 201) {
      throw _apiError(data, 'فشل إضافة المستفيد');
    }
    return BeneficiaryModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<BeneficiaryModel> updateBeneficiary(
    int customerId,
    int beneficiaryId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _apiClient.patch(
      Uri.parse('$_baseEndpoint/$customerId/beneficiaries/$beneficiaryId'),
      body: payload,
    );
    final data = _decodeResponse(response);
    if (response.statusCode != 200) {
      throw _apiError(data, 'فشل تعديل المستفيد');
    }
    return BeneficiaryModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  dynamic _decodeResponse(dynamic response) {
    try {
      return jsonDecode(response.body);
    } on FormatException {
      throw Exception('استجابة غير صالحة من الخادم.');
    }
  }

  Exception _apiError(dynamic data, String fallback) {
    if (data is Map && data['detail'] != null) {
      return Exception(data['detail'].toString());
    }
    return Exception(fallback);
  }
}

int? _asInt(dynamic value) {
  if (value is int) return value;
  if (value is String) return int.tryParse(value);
  return null;
}

String _dateOnly(DateTime value) =>
    '${value.year.toString().padLeft(4, '0')}-'
    '${value.month.toString().padLeft(2, '0')}-'
    '${value.day.toString().padLeft(2, '0')}';

Map<String, String>? _optionalQuery(String key, String? value) {
  if (value == null || value.trim().isEmpty) return null;
  return {key: value.trim()};
}
