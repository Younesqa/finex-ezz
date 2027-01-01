import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/branches_screen.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/outgoing_transfer_screen.dart';
import 'package:mobile/phone_number_field.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/services/system_settings_service.dart'
    show SystemSettingsService;
import 'package:mobile/system_settings_screen.dart';
import 'package:mobile/users_screen.dart';

import 'form_test_support.dart';
import 'system_settings_test.dart' show settingsJson;
import 'transfer_test_support.dart';

final _phone = find.descendant(
  of: find.byType(PhoneNumberField),
  matching: find.byType(TextFormField),
);
final _phoneError = find.byWidgetPredicate(
  (widget) =>
      widget is Text &&
      (widget.data == MobilePhone.errorMessage ||
          widget.data == mobileOrLandlineError),
);

/// What a user may type, with what the field keeps of it.
const _invalid = [
  '059123456', // 9 digits
  '05912345678', // 11 digits
  '591234567',
  '0691234567',
  '+970591234567',
  'AB91234567',
];

Map<String, dynamic> _customer({String phone = '0591234567'}) => {
  'customer_id': 5,
  'full_name_ar': 'أحمد محمد',
  'phone': phone,
  'city': 'الخليل',
  'country': 'فلسطين',
  'customer_status': 'regular',
  'document_type': 'palestinian_id',
  'document_number': '123456789',
  'has_document_image': true,
  'is_active': true,
};

Map<String, dynamic> _employee({String phone = '0591234567'}) => {
  'user_id': 29,
  'employee_number': 29,
  'branch_id': 1,
  'full_name_ar': 'عز الموظف',
  'identity_number': '123456789',
  'has_id_image': true,
  'phone': phone,
  'address': 'الخليل',
  'username': 'ezz.employee',
  'role': 'employee',
  'is_active': true,
  'hourly_wage_ils': '10.00',
};

void main() {
  tearDown(() {
    FinExSession.clear();
    BranchDirectory.records.value = [];
    UserDirectory.records.value = [];
  });

  /// Submits every invalid number, then a valid one: only that may be sent.
  Future<void> checkSubmit(
    WidgetTester tester,
    RecordingApi api,
    String method,
    Finder submit, {
    String valid = '0597654321',
    bool landline = false,
    bool optional = false,
  }) async {
    for (final number in [..._invalid, if (!landline) '022345678']) {
      // Too long to be pasted: refused whole, leaving an optional field empty.
      final digits = number.replaceAll(RegExp('[^0-9]'), '');
      if (optional && digits.length > 10) continue;
      await tester.enterText(_phone, '');
      await tester.enterText(_phone, number);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(api.sent(method), isEmpty, reason: number);
    }
    await tester.enterText(_phone, '059123456');
    await tester.pump();
    expect(_phoneError, findsOneWidget);

    await tester.enterText(_phone, valid);
    await tester.pumpAndSettle();
    expect(_phoneError, findsNothing);
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(api.sent(method), isNotEmpty);
    expect(api.sent(method).first.body, contains('"phone":"$valid"'));
  }

  Future<void> createCustomer(WidgetTester tester, {required bool manager}) async {
    FakeImagePicker.install();
    final api = await RecordingApi.signIn(
      (request) => request.url.path.endsWith('/check-document')
          ? jsonReply({'exists': true})
          : jsonReply(_customer(), 201),
    );
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: manager,
    );
    await showScreen(
      tester,
      AddCustomerScreen(service: CustomerService(apiClient: api.client)),
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'الاسم الرباعي بالعربي *'),
      'أحمد محمد',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'رقم الهوية الفلسطينية *'),
      '123456789',
    );
    await tester.tap(find.text('تصوير / إرفاق صورة الوثيقة *'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('اختيار من المعرض'));
    await tester.pumpAndSettle();
    final submit = find.text('حفظ الزبون');
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);
    expect(api.requests, isEmpty);
    for (final number in _invalid) {
      await tester.enterText(_phone, '');
      await tester.enterText(_phone, number);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(api.requests, isEmpty, reason: number);
    }

    await tester.enterText(_phone, '0597654321');
    await tester.tap(submit);
    await tester.pumpAndSettle();
    // The form went on to the next step: looking the document up.
    expect(api.requests.single.url.path, endsWith('/check-document'));
  }

  testWidgets(
    'creating a customer',
    (tester) => createCustomer(tester, manager: true),
  );

  testWidgets(
    'an employee without any permission creates a customer',
    (tester) => createCustomer(tester, manager: false),
  );

  testWidgets('editing a customer with an old number', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply(_customer()));
    await showScreen(
      tester,
      AddCustomerScreen(
        customer: CustomerModel.fromJson(_customer(phone: '+970591234567')),
        service: CustomerService(apiClient: api.client),
      ),
    );
    await tester.tap(find.text('حفظ التعديلات'));
    await tester.pumpAndSettle();
    expect(_phoneError, findsOneWidget);
    await checkSubmit(tester, api, 'PATCH', find.text('حفظ التعديلات'));
  });

  testWidgets('a customer cannot be saved after deleting the number', (
    tester,
  ) async {
    final api = await RecordingApi.signIn((_) => jsonReply(_customer()));
    await showScreen(
      tester,
      AddCustomerScreen(
        customer: CustomerModel.fromJson(_customer()),
        service: CustomerService(apiClient: api.client),
      ),
    );
    await tester.enterText(_phone, '');
    await tester.tap(find.text('حفظ التعديلات'));
    await tester.pumpAndSettle();
    expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);
    expect(api.requests, isEmpty);
  });

  http.Response usersReply(http.Request request) => switch (request.method) {
    'GET' => jsonReply([_employee(phone: '+970591234567')]),
    'POST' => jsonReply(_employee(), 201),
    _ => jsonReply(_employee()),
  };

  testWidgets('creating an employee', (tester) async {
    FakeImagePicker.install();
    final api = await RecordingApi.signIn(usersReply);
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await tester.tap(find.text('إضافة موظف'));
    await tester.pumpAndSettle();
    for (final (label, value) in [
      ('الاسم الكامل بالعربي *', 'عز الموظف'),
      ('رقم الهوية الفلسطينية (9 أرقام إنجليزية) *', '123456789'),
      ('مكان السكن والعنوان *', 'الخليل'),
      ('اسم المستخدم (إنجليزي) *', 'ezz.employee'),
      ('كلمة المرور الأولية (12 خانة على الأقل) *', 'SecureInitialPass123'),
      ('أجر الساعة بالشيكل (ILS) *', '10.00'),
    ]) {
      await tester.enterText(find.widgetWithText(TextFormField, label), value);
    }
    await tester.tap(find.text('تصوير / إرفاق صورة الهوية *'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('اختيار من المعرض'));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(DropdownButtonFormField<int>).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('1 — الخليل').last);
    await tester.pumpAndSettle();
    await checkSubmit(tester, api, 'POST', find.text('إنشاء حساب الموظف'));
    expect(find.text('رقم الهاتف مطلوب'), findsNothing);

    // The emptied form is empty for its validators too.
    await tester.tap(find.text('إضافة موظف'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('إنشاء حساب الموظف'));
    await tester.pumpAndSettle();
    expect(api.sent('POST'), hasLength(1));
    expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);
    expect(find.text('هذا الحقل مطلوب'), findsNWidgets(3));
    expect(
      find.text('رقم الهوية يجب أن يتكون من 9 أرقام إنجليزية'),
      findsOneWidget,
    );
    expect(find.text('اختر فرعاً فعالاً من الخادم'), findsOneWidget);
  });

  testWidgets('editing an employee with an old number', (tester) async {
    final api = await RecordingApi.signIn(usersReply);
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await tester.tap(find.byType(PopupMenuButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تعديل'));
    await tester.pumpAndSettle();
    await checkSubmit(tester, api, 'PATCH', find.text('حفظ التعديلات'));
  });

  http.Response branchesReply(http.Request request) => switch (request.method) {
    'GET' => jsonReply([branchJson(phone: '+970591234567')]),
    'POST' => jsonReply(branchJson(), 201),
    _ => jsonReply(branchJson()),
  };

  testWidgets('creating a branch', (tester) async {
    final api = await RecordingApi.signIn(branchesReply);
    await showScreen(
      tester,
      BranchesScreen(branchService: BranchService(apiClient: api.client)),
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'اسم الفرع *'),
      'الخليل',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'الموقع / العنوان *'),
      'الشارع الرئيسي',
    );
    final submit = find.text('إضافة الفرع');
    await checkSubmit(
      tester,
      api,
      'POST',
      submit,
      valid: '022345678',
      landline: true,
    );

    // The emptied form is empty for its validators too.
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(api.sent('POST'), hasLength(1));
    expect(find.text('هذا الحقل مطلوب'), findsNWidgets(2));
    expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);

    // A second branch is saved with its optional email left empty.
    await tester.enterText(
      find.widgetWithText(TextFormField, 'اسم الفرع *'),
      'رام الله',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'الموقع / العنوان *'),
      'المنارة',
    );
    await tester.enterText(_phone, '0591234567');
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(api.sent('POST'), hasLength(2));
    expect(api.sent('POST').last.body, contains('"phone":"0591234567"'));
  });

  testWidgets('editing a branch with an old number', (tester) async {
    final api = await RecordingApi.signIn(branchesReply);
    await showScreen(
      tester,
      BranchesScreen(branchService: BranchService(apiClient: api.client)),
    );
    await tester.tap(find.byIcon(Icons.edit_outlined).first);
    await tester.pumpAndSettle();
    await checkSubmit(
      tester,
      api,
      'PATCH',
      find.text('حفظ التعديلات'),
      landline: true,
    );
  });

  Future<RecordingApi> openBeneficiaryDialog(WidgetTester tester) async {
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'POST') {
        return jsonReply({
          'beneficiary_id': 2,
          'customer_id': 5,
          'full_name_ar': 'محمد',
          'phone': '0597654321',
          'country': 'فلسطين',
          'city': 'رام الله',
        }, 201);
      }
      return jsonReply(
        request.url.path.endsWith('/customers') ? [_customer()] : [],
      );
    });
    await showScreen(
      tester,
      OutgoingTransferScreen(
        transferService: TransferService(
          apiClient: api.client,
          store: PendingOperationStore(storage: MemoryStorage()),
          currentUser: () => 'ali',
        ),
        customerService: CustomerService(apiClient: api.client),
        branchService: BranchService(apiClient: api.client),
      ),
    );
    Finder field(String hint) => find.widgetWithText(TextFormField, hint);
    await tester.tap(field('اختيار زبون من قاعدة البيانات'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('أحمد محمد'));
    await tester.pumpAndSettle();
    await tester.tap(field('اختيار مستفيد مسجل لهذا الزبون'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('إضافة مستفيد جديد'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, 'اسم المستفيد').last,
      'محمد',
    );
    await tester.enterText(
      find.widgetWithText(TextField, 'المدينة').last,
      'رام الله',
    );
    return api;
  }

  testWidgets('adding a beneficiary from a transfer', (tester) async {
    final api = await openBeneficiaryDialog(tester);
    await checkSubmit(tester, api, 'POST', find.text('حفظ'), optional: true);
  });

  testWidgets('a deleted beneficiary number is sent as null', (tester) async {
    final api = await openBeneficiaryDialog(tester);
    await tester.enterText(_phone, '059123');
    await tester.tap(find.text('حفظ'));
    await tester.pumpAndSettle();
    expect(api.sent('POST'), isEmpty);

    await tester.enterText(_phone, '');
    await tester.tap(find.text('حفظ'));
    await tester.pumpAndSettle();
    final body = jsonDecode(api.sent('POST').single.body) as Map;
    expect(body.containsKey('phone'), isTrue);
    expect(body['phone'], isNull);
    expect(body['full_name_ar'], 'محمد');
  });

  // The field with the focus used to keep the saved text for its validator.
  testWidgets('a saved branch empties the field edited last', (tester) async {
    final api = await RecordingApi.signIn(branchesReply);
    await showScreen(
      tester,
      BranchesScreen(branchService: BranchService(apiClient: api.client)),
    );
    await tester.enterText(_phone, '022345678');
    for (final label in ['الموقع / العنوان *', 'اسم الفرع *']) {
      await tester.enterText(find.widgetWithText(TextFormField, label), 'نص');
    }
    await tester.tap(find.byType(SwitchListTile).first); // rebuilds the form
    await tester.pumpAndSettle();
    for (var taps = 0; taps < 2; taps++) {
      await tester.tap(find.text('إضافة الفرع'));
      await tester.pumpAndSettle();
      expect(api.sent('POST'), hasLength(1));
    }
    expect(find.text('هذا الحقل مطلوب'), findsNWidgets(2));
    expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);
  });

  testWidgets('cancelling an edit empties the field edited last', (
    tester,
  ) async {
    final api = await RecordingApi.signIn(usersReply);
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await tester.tap(find.byType(PopupMenuButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تعديل'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextFormField, 'الاسم الكامل بالعربي *'),
      'عز الموظف الجديد',
    );
    await tester.tap(find.byType(SwitchListTile).first); // rebuilds the form
    await tester.pumpAndSettle();
    await tester.tap(find.text('إلغاء التعديل'));
    await tester.pumpAndSettle();
    expect(find.byType(TextFormField), findsNothing, reason: 'the list');
    await tester.tap(find.text('إضافة موظف'));
    await tester.pumpAndSettle();
    expect(find.text('هذا الحقل مطلوب'), findsNothing);
    await tester.tap(find.text('إنشاء حساب الموظف'));
    await tester.pumpAndSettle();
    expect(find.text('هذا الحقل مطلوب'), findsNWidgets(3));
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('an optional field can be emptied and saved', (tester) async {
    final api = await RecordingApi.signIn(
      (request) => request.method == 'GET'
          ? jsonReply([
              {..._employee(), 'full_name_en': 'Ezz Employee'},
            ])
          : jsonReply(_employee()),
    );
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await tester.tap(find.byType(PopupMenuButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تعديل'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextFormField, 'الاسم الكامل بالإنجليزي (اختياري)'),
      '',
    );
    await tester.tap(find.text('حفظ التعديلات'));
    await tester.pumpAndSettle();
    final body = jsonDecode(api.sent('PATCH').first.body) as Map;
    expect(body.containsKey('full_name_en'), isTrue);
    expect(body['full_name_en'], isNull);
  });

  testWidgets('the company phone in the settings is optional', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply(settingsJson()));
    await showScreen(
      tester,
      SystemSettingsScreen(
        service: SystemSettingsService(apiClient: api.client),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('معلومات الشركة'));
    await tester.pumpAndSettle();
    await tester.enterText(_phone, '059123456');
    await tester.pump();
    expect(_phoneError, findsOneWidget);
    for (final accepted in ['0591234567', '022345678', '']) {
      await tester.enterText(_phone, accepted);
      await tester.pumpAndSettle();
      if (accepted.isNotEmpty) expect(_phoneError, findsNothing);
      expect(
        tester.state<FormFieldState<String>>(_phone).validate(),
        isTrue,
      );
    }
  });
}
