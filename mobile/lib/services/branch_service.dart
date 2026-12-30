import 'dart:convert';

import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'api_config.dart';
import 'api_errors.dart';

class BranchRecord {
  const BranchRecord({
    required this.id,
    required this.name,
    required this.location,
    required this.phone,
    required this.email,
    required this.active,
    required this.createdAt,
    required this.createdByUserId,
    required this.createdByName,
    required this.createdByUsername,
  });

  final int id;
  final String name;
  final String? location;
  final String? phone;
  final String? email;
  final bool active;
  final DateTime? createdAt;
  final int? createdByUserId;
  final String? createdByName;
  final String? createdByUsername;

  factory BranchRecord.fromJson(Map<String, dynamic> json) {
    final rawId = json['branch_id'];
    final id = rawId is int ? rawId : int.tryParse('$rawId');
    final rawName = json['branch_name'];
    final active = json['is_active'];
    if (id == null || rawName is! String || active is! bool) {
      throw const FormatException('Invalid branch response');
    }

    final rawCreatedAt = json['created_at'];
    final rawCreatorId = json['created_by_user_id'];
    return BranchRecord(
      id: id,
      name: rawName,
      location: json['location'] as String?,
      phone: json['phone'] as String?,
      email: json['email'] as String?,
      active: active,
      createdAt: rawCreatedAt is String
          ? DateTime.tryParse(rawCreatedAt)
          : null,
      createdByUserId: rawCreatorId is int
          ? rawCreatorId
          : int.tryParse('$rawCreatorId'),
      createdByName: json['created_by_name'] as String?,
      createdByUsername: json['created_by_username'] as String?,
    );
  }
}

class BranchService {
  BranchService({ApiClient? apiClient}) : _apiClient = apiClient ?? ApiClient();

  final ApiClient _apiClient;

  Future<List<BranchRecord>> getBranches({bool? active}) async {
    final uri = Uri.parse(
      ApiConfig.branchesEndpoint,
    ).replace(queryParameters: active == null ? null : {'active': '$active'});
    final response = await _apiClient.get(uri);
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      throw ApiFailure(decoded, 'تعذر تحميل الفروع.');
    }
    if (decoded is! List) {
      throw const FormatException('استجابة الفروع من الخادم غير صالحة.');
    }
    return decoded.map((item) {
      if (item is! Map<String, dynamic>) {
        throw const FormatException('بيانات فرع غير صالحة.');
      }
      return BranchRecord.fromJson(item);
    }).toList();
  }

  Future<BranchRecord> createBranch({
    required String name,
    required String location,
    required String phone,
    String? email,
    bool active = true,
  }) async {
    final response = await _apiClient.post(
      Uri.parse(ApiConfig.branchesEndpoint),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({
        'branch_name': name,
        'location': location,
        'phone': phone,
        'email': email,
        'is_active': active,
      }),
    );
    return _branchResponse(response.body, response.statusCode, 201);
  }

  Future<BranchRecord> updateBranch(
    int branchId, {
    required String name,
    required String location,
    required String phone,
    String? email,
  }) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.branchesEndpoint}/$branchId'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({
        'branch_name': name,
        'location': location,
        'phone': phone,
        'email': email,
      }),
    );
    return _branchResponse(response.body, response.statusCode, 200);
  }

  Future<BranchRecord> setBranchActive(int branchId, bool active) async {
    final response = await _apiClient.patch(
      Uri.parse('${ApiConfig.branchesEndpoint}/$branchId/status'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({'is_active': active}),
    );
    return _branchResponse(response.body, response.statusCode, 200);
  }

  BranchRecord _branchResponse(
    String body,
    int statusCode,
    int expectedStatus,
  ) {
    final decoded = _decode(body);
    if (statusCode != expectedStatus) {
      throw ApiFailure(decoded, 'تعذر حفظ بيانات الفرع.');
    }
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('استجابة الفرع من الخادم غير صالحة.');
    }
    return BranchRecord.fromJson(decoded);
  }

  dynamic _decode(String body) {
    try {
      return jsonDecode(body);
    } on FormatException {
      throw const FormatException('استجابة الخادم غير صالحة.');
    }
  }
}

class BranchDirectory {
  static final ValueNotifier<List<BranchRecord>> records =
      ValueNotifier<List<BranchRecord>>([]);
  static final BranchService _service = BranchService();
  static Future<void>? _pendingRefresh;

  static Future<void> refresh({
    bool force = false,
    bool includeInactive = false,
    BranchService? service,
  }) {
    if (!force && _pendingRefresh != null) return _pendingRefresh!;
    final request = _refresh(
      service ?? _service,
      active: includeInactive ? null : true,
    );
    _pendingRefresh = request;
    return request.whenComplete(() {
      if (identical(_pendingRefresh, request)) _pendingRefresh = null;
    });
  }

  static Future<void> _refresh(
    BranchService service, {
    required bool? active,
  }) async {
    records.value = [];
    records.value = await service.getBranches(active: active);
  }
}
