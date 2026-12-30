import 'dart:convert';

import 'api_client.dart';

/// Every text about a failed request that a user may read.
///
/// The backend answers with {"detail": ...}: a text, or for HTTP 422 a list of
/// fields. Arabic texts are written for users and shown as they are. English
/// ones are translated, or else replaced: they may be technical. The list also
/// repeats what was entered, so nothing of it is shown but the field and rule.
class ApiFailure implements Exception {
  ApiFailure(Object? body, String fallback)
    : this._(body is Map ? body['detail'] : null, fallback);

  ApiFailure._(Object? detail, String fallback)
    : message = describeDetail(detail) ?? fallback,
      fields = fieldErrors(detail);

  final String message;

  /// The reason for each refused field, by its name in the API.
  final Map<String, String> fields;

  @override
  String toString() => message;
}

const forbiddenMessage = 'ليست لديك صلاحية لتنفيذ هذه العملية.';

/// For failures that never became an answer, and for 403 and 422.
String describeApiError(ApiClientException error) => switch (error) {
  SessionExpired() ||
  Unauthorized() => 'انتهت الجلسة. سجّل الدخول ثم أعد المحاولة.',
  Forbidden(:final responseBody) =>
    describeDetail(detailOf(responseBody)) ?? forbiddenMessage,
  ValidationError(:final responseBody) =>
    describeDetail(detailOf(responseBody)) ??
        'رفض الخادم البيانات المدخلة لأنها غير صالحة.',
  NetworkError() => 'تعذر الاتصال بالخادم.',
  TimeoutError() => 'انتهت مهلة الاتصال بالخادم.',
};

/// What a screen shows for whatever a service threw.
String errorMessage(Object? error) {
  if (error is ApiClientException) return describeApiError(error);
  final text = error is FormatException
      ? error.message
      : '$error'.replaceFirst('Exception: ', '').trim();
  if (_isForUsers(text)) return text;
  return error is FormatException
      ? 'استجابة غير صالحة من الخادم.'
      : 'تعذر إكمال العملية. حاول مجدداً.';
}

/// The refused fields of a failure, by their names in the API.
Map<String, String> refusedFields(Object error) => switch (error) {
  ApiFailure(:final fields) => fields,
  ValidationError(:final responseBody) => fieldErrors(detailOf(responseBody)),
  _ => const {},
};

/// The "detail" of an answer that was kept as text.
Object? detailOf(String? responseBody) {
  try {
    final body = jsonDecode(responseBody ?? '');
    return body is Map ? body['detail'] : null;
  } on FormatException {
    return null;
  }
}

/// Null if the backend gave no reason that a user can read.
String? describeDetail(Object? detail) {
  if (detail is List) {
    final lines = {
      for (final MapEntry(:key, :value) in fieldErrors(detail).entries)
        '${_fieldLabels[key] ?? 'البيانات'}: $value',
    };
    return lines.isEmpty ? null : lines.join('\n');
  }
  if (detail is! String) return null;
  final text = detail.trim();
  if (_isForUsers(text)) return text;
  if (text.startsWith(_noBranchRate)) {
    final code = text.substring(_noBranchRate.length);
    return 'لا يمكن الصرف الآن: يحتاج فرع الصرف إلى تسجيل سعر تقييم رسمي سارٍ '
        'لعملة $code. لم يُنفَّذ أي صرف، وتبقى الحوالة جاهزة للصرف بعد تسجيل السعر.';
  }
  if (text.startsWith('No accounting valuation rate for currency')) {
    return 'العملة غير مفعّلة محاسبياً: لا يوجد سعر تقييم رسمي سارٍ.';
  }
  if (text.startsWith('You do not have permission') ||
      text.startsWith('Not authorized')) {
    return _translations[text] ?? forbiddenMessage;
  }
  return _translations[text];
}

/// The reasons of an HTTP 422 answer. Never contains what was entered.
Map<String, String> fieldErrors(Object? detail) => {
  if (detail is List)
    for (final item in detail)
      if (item is Map) _fieldOf(item): _rule(item),
};

final _arabic = RegExp(r'[\u0600-\u06ff]');

/// An Arabic sentence, and not JSON that contains one.
bool _isForUsers(String text) =>
    _arabic.hasMatch(text) && !text.startsWith(RegExp(r'[{\[]'));

String _fieldOf(Map<dynamic, dynamic> item) {
  final location = item['loc'];
  if (location is! List) return '';
  final names = location.whereType<String>().where(
    (part) => part != 'body' && part != 'query' && part != 'path',
  );
  return names.isEmpty ? '' : names.last;
}

String _rule(Map<dynamic, dynamic> item) {
  final limits = item['ctx'] is Map ? item['ctx'] as Map : const {};
  final message = '${item['msg']}'.replaceFirst('Value error, ', '').trim();
  return switch (item['type']) {
    'missing' => 'هذا الحقل مطلوب.',
    'string_too_short' when limits['min_length'] == 1 => 'هذا الحقل مطلوب.',
    'string_too_short' => 'الحد الأدنى ${limits['min_length']} أحرف.',
    'string_too_long' => 'الحد الأقصى ${limits['max_length']} حرفًا.',
    'greater_than' => 'يجب أن تكون القيمة أكبر من ${limits['gt']}.',
    'greater_than_equal' => 'يجب ألا تقل القيمة عن ${limits['ge']}.',
    'less_than' => 'يجب أن تكون القيمة أقل من ${limits['lt']}.',
    'less_than_equal' => 'يجب ألا تزيد القيمة على ${limits['le']}.',
    'decimal_max_places' =>
      'الحد الأقصى ${limits['decimal_places']} منازل عشرية.',
    'decimal_max_digits' || 'decimal_whole_digits' => 'الرقم أكبر من المسموح.',
    'extra_forbidden' => 'هذا الحقل غير مسموح.',
    _ when _isForUsers(message) => message,
    _ => _translations[message] ?? 'القيمة غير صالحة.',
  };
}

const _noBranchRate =
    'The paying branch has no official valuation rate for currency ';

const _fieldLabels = {
  'full_name_ar': 'الاسم بالعربي',
  'full_name_en': 'الاسم بالإنجليزي',
  'identity_number': 'رقم الهوية',
  'id_image_base64': 'صورة الهوية',
  'document_type': 'نوع الوثيقة',
  'document_number': 'رقم الوثيقة',
  'document_image_base64': 'صورة الوثيقة',
  'phone': 'رقم الهاتف',
  'email': 'البريد الإلكتروني',
  'address': 'العنوان',
  'street': 'الشارع',
  'city': 'المدينة',
  'country': 'الدولة',
  'work_sector': 'قطاع العمل',
  'profession': 'المهنة',
  'customer_status': 'تصنيف الزبون',
  'notes': 'الملاحظات',
  'username': 'اسم المستخدم',
  'initial_password': 'كلمة المرور الأولية',
  'role': 'الدور',
  'hourly_wage_ils': 'أجر الساعة',
  'is_active': 'الحالة',
  'branch_id': 'الفرع',
  'branch_name': 'اسم الفرع',
  'location': 'الموقع / العنوان',
  'to_branch_id': 'الفرع المستقبل',
  'receiving_branch_id': 'فرع الاستلام',
  'user_id': 'الموظف',
  'customer_id': 'الزبون',
  'beneficiary_id': 'المستفيد',
  'currency_id': 'العملة',
  'amount': 'المبلغ',
  'fee_amount': 'العمولة',
  'cashbox_id': 'الصندوق',
  'reason': 'السبب',
  'decision_notes': 'الملاحظات',
  'transfer_reference': 'رقم الحوالة',
  'usd_per_unit': 'سعر التقييم',
  'effective_at': 'بداية السريان',
  'approval_source': 'مصدر الاعتماد',
  'buy_rate': 'سعر الشراء',
  'sell_rate': 'سعر البيع',
  'margin_percent': 'هامش السعر',
  'approved_hours': 'الساعات المعتمدة',
  'checked_in_at': 'وقت الحضور',
  'checked_out_at': 'وقت الانصراف',
  'device_name': 'اسم الجهاز',
};

const _translations = {
  // Accounts and sessions.
  'Too many failed sign-in attempts. Try again later.':
      'محاولات دخول كثيرة. انتظر قليلاً ثم حاول مجدداً.',
  'Password change required': 'يجب تغيير كلمة المرور أولاً.',
  'User not found': 'المستخدم غير موجود.',
  'Username or identity number is already in use':
      'اسم المستخدم أو رقم الهوية مستخدم مسبقاً.',
  'This user management operation is not permitted':
      'لا يُسمح بهذا التغيير على حساب الموظف.',
  'This employee belongs to another branch': 'هذا الموظف من فرع آخر.',
  'Manager privileges are granted by role':
      'صلاحيات المدير تأتي من دوره ولا تُمنح منفردة.',
  "Only a manager of the employee's branch can access wages":
      'الأجور متاحة لمدير فرع الموظف فقط.',
  'Password reset request not found or no longer available':
      'طلب إعادة التعيين غير موجود أو لم يعد متاحاً.',
  'Identity image not found': 'لا توجد صورة هوية محفوظة.',
  'Access to this image is denied': 'ليست لديك صلاحية عرض هذه الصورة.',
  'Inactive user': 'الحساب غير نشط.',
  'At least one user field must be provided': 'لم يتغير شيء لحفظه.',
  'At least one permission must be provided': 'لم تتغير أي صلاحية.',
  'Identity number must be exactly 9 English digits':
      'يجب أن يتكون من 9 أرقام إنجليزية.',
  'Arabic full name must contain Arabic characters':
      'يجب أن يُكتب بأحرف عربية.',
  // Branches.
  'Branch not found': 'الفرع غير موجود.',
  'Branch does not exist or is inactive': 'الفرع غير موجود أو غير نشط.',
  'Only managers can list inactive branches':
      'عرض الفروع غير النشطة متاح لمن يدير الفروع فقط.',
  'At least one branch field must be provided': 'لم يتغير شيء لحفظه.',
  'Cannot deactivate a branch with pending transactions, '
          'unpaid transfers, or unsettled cashbox balances':
      'لا يمكن تعطيل فرع لديه عمليات معلّقة أو حوالات غير مصروفة أو أرصدة في صناديقه.',
  'Invalid email address': 'البريد الإلكتروني غير صحيح.',
  // Customers.
  'Customer not found': 'الزبون غير موجود في فرعك.',
  'Beneficiary not found for this customer': 'المستفيد غير موجود لهذا الزبون.',
  'Customer data conflicts with database constraints':
      'بيانات الزبون تتعارض مع بيانات مسجلة، مثل وثيقة مسجلة مسبقاً.',
  'Beneficiary data conflicts with database constraints':
      'بيانات المستفيد تتعارض مع بيانات مسجلة.',
  'You may only view customers from your branch': 'يمكنك عرض زبائن فرعك فقط.',
  'You may not update customer identity documents':
      'ليست لديك صلاحية تعديل وثائق الزبون.',
  'Customer document image not found': 'لا توجد صورة وثيقة محفوظة.',
  'Start date must be on or before end date':
      'يجب ألا يكون تاريخ البداية بعد تاريخ النهاية.',
  'Narrow the date range to export at most 10,000 rows':
      'ضيّق الفترة لتصدير 10,000 عملية كحد أقصى.',
  'Arabic customer name cannot be empty': 'هذا الحقل مطلوب.',
  'Arabic beneficiary name cannot be empty': 'هذا الحقل مطلوب.',
  'Customer name must contain Arabic characters': 'يجب أن يُكتب بأحرف عربية.',
  'Document number cannot be empty': 'هذا الحقل مطلوب.',
  'Palestinian ID must contain exactly 9 digits':
      'رقم الهوية يجب أن يتكون من 9 أرقام.',
  'Passport number must contain English letters and digits':
      'رقم الجواز يقبل الأحرف الإنجليزية والأرقام فقط.',
  'This field is required': 'هذا الحقل مطلوب.',
  'This field cannot be empty': 'هذا الحقل مطلوب.',
  // Transfers.
  'Transfer not found': 'لا توجد حوالة بهذا الرقم.',
  'Transfer not found or QR code expired':
      'الحوالة غير موجودة أو انتهت صلاحية رمز QR. ابحث برقم الحوالة.',
  'Insufficient payout cashbox balance': 'رصيد الصندوق لا يكفي لصرف الحوالة.',
  'Transfer already paid/cancelled': 'الحوالة مصروفة أو ملغاة.',
  'Transfer not approved for payout':
      'الحوالة غير جاهزة للصرف: لم تُحصّل بعد أو سبق صرفها.',
  'Transfer not pending': 'الحوالة محصّلة سابقاً أو ليست بانتظار التحصيل.',
  'Already collected': 'الحوالة محصّلة سابقاً.',
  'Invalid collection employee': 'التحصيل متاح لموظفي الفرع المرسل فقط.',
  'Wrong collection cashbox currency or branch':
      'الصندوق لا يطابق عملة الحوالة أو فرعها.',
  'Wrong payout cashbox currency or inactive box':
      'الصندوق غير نشط أو لا يطابق عملة الحوالة.',
  'Employee does not belong to payout branch': 'الصندوق لا يتبع فرعك.',
  'Invalid sender or beneficiary': 'المرسل أو المستفيد غير صالح.',
  'The sending branch is inactive or unavailable': 'فرعك غير نشط.',
  'The receiving branch is inactive or unavailable': 'فرع الاستلام غير نشط.',
  'The transfer operation could not be completed': 'تعذر إكمال عملية الحوالة.',
  'This operation conflicts with an existing record':
      'تتعارض العملية مع سجل موجود.',
  // Cashboxes and rates.
  'Cashbox not found': 'لا يوجد صندوق لهذا الموظف في فرعك.',
  'Invalid amount': 'المبلغ غير صالح.',
  'Exchange rate not found': 'سعر الصرف غير موجود.',
  'New rates must differ from current rates': 'لم تتغير الأسعار.',
  'Exchange rate pair already exists':
      'أُدخل سعر هذا الزوج من جهاز آخر. حدّث القائمة ثم عدّله.',
  'Both currencies must exist and be active': 'إحدى العملتين غير نشطة.',
  'Base and quote currencies must be different': 'اختر عملتين مختلفتين.',
  'Valuation rates cannot start in the past':
      'لا يمكن أن يبدأ سريان السعر في الماضي.',
  'A valuation rate already starts at this time':
      'يوجد سعر لهذه العملة يبدأ في الوقت نفسه.',
  'Historical accounting valuation rates cannot be updated or deleted':
      'لا يمكن إلغاء سعر بدأ سريانه أو أُلغي سابقاً.',
  'Not authorized to manage valuation rates':
      'ليست لديك صلاحية إدارة أسعار التقييم.',
  'Not authorized to read valuation rates':
      'ليست لديك صلاحية الاطلاع على أسعار التقييم.',
  'Invalid accounting valuation rate': 'سعر التقييم غير صالح.',
  'Approval source is required': 'مصدر الاعتماد مطلوب.',
  'Valuation rate not found': 'السعر غير موجود في فرعك.',
  // Requests that need a reason.
  'A reason of at least 5 characters is required':
      'اكتب سبباً من 5 أحرف على الأقل.',
  'The reason must be at least 5 characters of text':
      'اكتب سبباً من 5 أحرف على الأقل.',
};
