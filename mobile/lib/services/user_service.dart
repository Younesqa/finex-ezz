import 'dart:convert';

import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'api_config.dart';

const userPermissionLabels = <String, String>{
  'can_manage_branches': 'إدارة الفروع',
  'can_manage_users': 'إدارة المستخدمين والموظفين',
  'can_manage_system_settings': 'إدارة إعدادات النظام',
  'can_manage_exchange_rates': 'إدارة أسعار الصرف',
  'can_trade_currency': 'شراء وبيع العملات',
  'can_issue_transfers': 'إصدار الحوالات',
  'can_payout_transfers': 'صرف الحوالات',
  'can_view_financial_reports': 'عرض التقارير المالية',
  'can_manage_cashboxes': 'إدارة الصناديق',
  'can_view_customer_documents': 'عرض بيانات الزبائن ووثائقهم',
  'can_view_customers': 'عرض قائمة الزبائن',
  'can_manage_customers': 'إضافة وتعديل الزبائن',
};

class EmployeeRecord {
  const EmployeeRecord({
    required this.id,
    required this.employeeNumber,
    required this.branchId,
    required this.fullNameArabic,
    required this.fullNameEnglish,
    required this.identityNumber,
    required this.hasIdImage,
    required this.phone,
    required this.address,
    required this.username,
    required this.role,
    required this.active,
    required this.mustChangePassword,
    required this.hourlyWageIls,
    required this.createdAt,
    required this.createdByUserId,
    required this.permissions,
  });

  final int id;
  final int employeeNumber;
  final int branchId;
  final String fullNameArabic;
  final String? fullNameEnglish;
  final String? identityNumber;
  final bool hasIdImage;
  final String? phone;
  final String? address;
  final String username;
  final String role;
  final bool active;
  final bool mustChangePassword;
  final String? hourlyWageIls;
  final DateTime? createdAt;
  final int? createdByUserId;
  final Map<String, bool> permissions;

  factory EmployeeRecord.fromJson(Map<String, dynamic> json) {
    final id = _asInt(json['user_id']);
    final employeeNumber = _asInt(json['employee_number']);
    final branchId = _asInt(json['branch_id']);
    final name = json['full_name_ar'];
    final username = json['username'];
    final role = json['role'];
    final active = json['is_active'];
    final hasImage = json['has_id_image'];
    if (id == null ||
        employeeNumber == null ||
        branchId == null ||
        name is! String ||
        username is! String ||
        (role != 'manager' && role != 'employee') ||
        active is! bool ||
        hasImage is! bool) {
      throw const FormatException('استجابة بيانات الموظف غير صالحة.');
    }

    return EmployeeRecord(
      id: id,
      employeeNumber: employeeNumber,
      branchId: branchId,
      fullNameArabic: name,
      fullNameEnglish: json['full_name_en'] as String?,
      identityNumber: json['identity_number'] as String?,
      hasIdImage: hasImage,
      phone: json['phone'] as String?,
      address: json['address'] as String?,
      username: username,
      role: role as String,
      active: active,
      mustChangePassword: json['must_change_password'] == true,
      hourlyWageIls: json['hourly_wage_ils']?.toString(),
      createdAt: json['created_at'] is String
          ? DateTime.tryParse(json['created_at'] as String)
          : null,
      createdByUserId: _asInt(json['created_by_user_id']),
      permissions: {
        for (final permission in userPermissionLabels.keys)
          permission: json[permission] == true,
      },
    );
  }
}

class EmployeeDraft {
  const EmployeeDraft({
    required this.fullNameArabic,
    required this.fullNameEnglish,
    required this.identityNumber,
    required this.phone,
    required this.address,
    required this.branchId,
    required this.role,
    required this.active,
    required this.username,
    required this.hourlyWageIls,
    required this.permissions,
    this.initialPassword,
    this.idImage,
  });

  final String fullNameArabic;
  final String? fullNameEnglish;
  final String identityNumber;
  final String phone;
  final String address;
  final int branchId;
  final String role;
  final bool active;
  final String username;
  final String? initialPassword;
  final String hourlyWageIls;
  final Uint8List? idImage;
  final Map<String, bool> permissions;

  Map<String, dynamic> toJson({bool includeCreationFields = false}) => {
    'full_name_ar': fullNameArabic,
    'full_name_en': fullNameEnglish,
    'identity_number': identityNumber,
    'phone': phone,
    'address': address,
    'branch_id': branchId,
    'role': role,
    'username': username,
    if (idImage != null) 'id_image_base64': base64Encode(idImage!),
    if (includeCreationFields) ...{
      'is_active': active,
      'initial_password': initialPassword,
      'hourly_wage_ils': hourlyWageIls,
      ...permissions,
    },
  };
}

class UserService {
  UserService({ApiClient? apiClient}) : _apiClient = apiClient ?? ApiClient();

  final ApiClient _apiClient;

  Future<List<EmployeeRecord>> getUsers({
    int? branchId,
    String? search,
    int skip = 0,
    int limit = 100,
  }) async {
    final query = <String, String>{};
    if (branchId != null) query['branch_id'] = '$branchId';
    if (search != null && search.trim().isNotEmpty) {
      query['search'] = search.trim();
    }
    query['skip'] = '$skip';
    query['limit'] = '$limit';
    final uri = Uri.parse(ApiConfig.usersEndpoint)
        .replace(queryParameters: query.isEmpty ? null : query);
    final response = await _apiClient.get(uri);
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw Exception(_errorMessage(decoded, 'تعذر تحميل المستخدمين.'));
    }
    if (decoded is! List) {
      throw const FormatException('قائمة المستخدمين من الخادم غير صالحة.');
    }
    return decoded.map((item) {
      if (item is! Map<String, dynamic>) {
        throw const FormatException('بيانات موظف غير صالحة.');
      }
      return EmployeeRecord.fromJson(item);
    }).toList();
  }

  Future<EmployeeRecord> createUser(EmployeeDraft draft) async {
    if (draft.idImage == null) {
      throw ArgumentError('صورة الهوية مطلوبة لإنشاء الموظف.');
    }
    if (draft.initialPassword == null) {
      throw ArgumentError('كلمة المرور الأولية مطلوبة لإنشاء الموظف.');
    }
    final response = await _apiClient.post(
      Uri.parse(ApiConfig.usersEndpoint),
      body: jsonEncode(draft.toJson(includeCreationFields: true)),
      headers: const {'Content-Type': 'application/json'},
    );
    return _employeeResponse(response.body, response.statusCode, 201);
  }

  Future<EmployeeRecord> updateUser(int userId, EmployeeDraft draft) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId'),
      body: jsonEncode(draft.toJson()),
      headers: const {'Content-Type': 'application/json'},
    );
    return _employeeResponse(response.body, response.statusCode, 200);
  }

  Future<EmployeeRecord> setUserActive(int userId, bool active) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/status'),
      body: jsonEncode({'is_active': active}),
      headers: const {'Content-Type': 'application/json'},
    );
    return _employeeResponse(response.body, response.statusCode, 200);
  }

  Future<EmployeeRecord> updatePermissions(
    int userId,
    Map<String, bool> permissions,
  ) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/permissions'),
      body: jsonEncode(permissions),
      headers: const {'Content-Type': 'application/json'},
    );
    return _employeeResponse(response.body, response.statusCode, 200);
  }

  Future<EmployeeRecord> updateHourlyWage(
    int userId,
    String hourlyWageIls,
  ) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/hourly-wage'),
      body: jsonEncode({'hourly_wage_ils': hourlyWageIls}),
      headers: const {'Content-Type': 'application/json'},
    );
    return _employeeResponse(response.body, response.statusCode, 200);
  }

  Future<String> resetPassword(int userId) async {
    final response = await _apiClient.post(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/reset-password'),
    );
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw Exception(_errorMessage(decoded, 'تعذر إعادة تعيين كلمة المرور.'));
    }
    if (decoded is! Map<String, dynamic> ||
        decoded['temporary_password'] is! String ||
        decoded['must_change_password'] != true) {
      throw const FormatException('استجابة إعادة تعيين كلمة المرور غير صالحة.');
    }
    return decoded['temporary_password'] as String;
  }

  Future<Uint8List> getIdentityImage(int userId) async {
    final response = await _apiClient.get(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/id-image'),
      headers: const {'Accept': 'image/jpeg, image/png'},
    );
    if (response.statusCode != 200) {
      final decoded = _decode(response.body);
      throw Exception(_errorMessage(decoded, 'تعذر تحميل صورة الهوية.'));
    }
    return response.bodyBytes;
  }

  Future<List<Map<String, dynamic>>> getBranchHistory(int userId) =>
      _getHistory(userId, 'branch-history');

  Future<List<Map<String, dynamic>>> getWageHistory(int userId) =>
      _getHistory(userId, 'wage-history');

  Future<List<Map<String, dynamic>>> _getHistory(
    int userId,
    String endpoint,
  ) async {
    final response = await _apiClient.get(
      Uri.parse('${ApiConfig.usersEndpoint}/$userId/$endpoint'),
    );
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw Exception(_errorMessage(decoded, 'تعذر تحميل سجل الموظف.'));
    }
    if (decoded is! List) {
      throw const FormatException('سجل الموظف من الخادم غير صالح.');
    }
    return decoded.map((item) {
      if (item is! Map<String, dynamic>) {
        throw const FormatException('عنصر من سجل الموظف غير صالح.');
      }
      return item;
    }).toList();
  }

  EmployeeRecord _employeeResponse(
    String body,
    int statusCode,
    int expectedStatus,
  ) {
    final decoded = _decode(body);
    if (statusCode != expectedStatus) {
      throw Exception(_errorMessage(decoded, 'تعذر حفظ بيانات الموظف.'));
    }
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('استجابة الموظف من الخادم غير صالحة.');
    }
    return EmployeeRecord.fromJson(decoded);
  }

  dynamic _decode(String body) {
    try {
      return jsonDecode(body);
    } on FormatException {
      throw const FormatException('استجابة الخادم غير صالحة.');
    }
  }

  String _errorMessage(dynamic decoded, String fallback) {
    final detail = decoded is Map ? decoded['detail'] : null;
    if (detail is String) return detail;
    if (detail is List) {
      final messages = detail
          .whereType<Map>()
          .map((item) => item['msg'])
          .whereType<String>()
          .toSet()
          .toList();
      if (messages.isNotEmpty) return messages.join('\n');
    }
    return fallback;
  }
}

int? _asInt(dynamic value) {
  if (value is int) return value;
  if (value is String) return int.tryParse(value);
  return null;
}

class UserDirectory {
  static final ValueNotifier<List<EmployeeRecord>> records =
      ValueNotifier<List<EmployeeRecord>>([]);
  static final UserService _service = UserService();

  static Future<void> refresh({
    int? branchId,
    String? search,
    UserService? service,
  }) async {
    final users = <EmployeeRecord>[];
    var skip = 0;
    while (true) {
      final page = await (service ?? _service).getUsers(
        branchId: branchId,
        search: search,
        skip: skip,
      );
      users.addAll(page);
      if (page.length < 100) break;
      skip += page.length;
    }
    records.value = users;
  }
}
