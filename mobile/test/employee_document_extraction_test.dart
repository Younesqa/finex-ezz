import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/users_screen.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

const _extracted = {
  'full_name_ar': 'أحمد محمد حسن الخطيب',
  'full_name_en': 'Ahmed Mohammed Hassan Alkhatib',
  'document_number': '123456789',
  'country': 'فلسطين',
  'city': 'الخليل',
  'confidence': <String, double>{},
  'needs_review': true,
};
const _arabic = 'الاسم الكامل بالعربي *';
const _identity = 'رقم الهوية الفلسطينية (9 أرقام إنجليزية) *';
const _address = 'مكان السكن والعنوان *';
final _extract = find.text('استخراج البيانات باستخدام OCR والذكاء الاصطناعي');

String _text(WidgetTester tester, String label) => tester
    .widget<TextFormField>(find.widgetWithText(TextFormField, label))
    .controller!
    .text;

Future<void> _enter(WidgetTester tester, String label, String value) =>
    tester.enterText(find.widgetWithText(TextFormField, label), value);

Future<void> _attach(WidgetTester tester, String button, String source) async {
  await tester.tap(find.text(button));
  await tester.pumpAndSettle();
  await tester.tap(find.text(source));
  await tester.pumpAndSettle();
}

Future<void> _runExtraction(WidgetTester tester) async {
  await tester.tap(_extract);
  await tester.pumpAndSettle();
  await tester.tap(find.text('متابعة'));
  await tester.pumpAndSettle();
}

void main() {
  late FakeImagePicker picker;
  late RecordingApi api;

  tearDown(() {
    FinExSession.clear();
    BranchDirectory.records.value = [];
    UserDirectory.records.value = [];
  });

  Future<void> showEmployees(
    WidgetTester tester,
    http.Response Function() ocr,
  ) async {
    picker = FakeImagePicker.install();
    api = await RecordingApi.signIn((request) {
      if (request.url.path.endsWith('/extract-document')) return ocr();
      if (request.method == 'GET') return jsonReply([]);
      return jsonReply({
        'user_id': 29,
        'employee_number': 29,
        'branch_id': 1,
        'full_name_ar': 'أحمد',
        'has_id_image': true,
        'username': 'ezz.employee',
        'role': 'employee',
        'is_active': true,
      }, 201);
    });
    await showScreen(
      tester,
      UsersScreen(userService: UserService(apiClient: api.client)),
    );
    BranchDirectory.records.value = [activeBranch];
    await tester.tap(find.text('إضافة موظف'));
    await tester.pumpAndSettle();
  }

  /// Fills what a document never contains and submits the form.
  Future<Map<String, dynamic>> create(WidgetTester tester) async {
    await _enter(tester, 'رقم الجوال *', '0591234567');
    await _enter(tester, 'اسم المستخدم (إنجليزي) *', 'ezz.employee');
    await _enter(
      tester,
      'كلمة المرور الأولية (12 خانة على الأقل) *',
      'SecureInitialPass123',
    );
    await _enter(tester, 'أجر الساعة بالشيكل (ILS) *', '10.00');
    await tester.tap(find.byType(DropdownButtonFormField<int>).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('1 — الخليل').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('إنشاء حساب الموظف'));
    await tester.pumpAndSettle();
    final request = api.sent('POST').last;
    expect(request.url.path, '/api/users');
    return jsonDecode(request.body) as Map<String, dynamic>;
  }

  testWidgets('extracted data is reviewed and corrected before saving', (
    tester,
  ) async {
    await showEmployees(tester, () => jsonReply(_extracted));
    await _attach(tester, 'تصوير / إرفاق صورة الهوية *', 'تصوير الهوية');
    expect(picker.sources, [ImageSource.camera]);
    await _runExtraction(tester);

    final request = api.sent('POST').single;
    expect(request.url.path, '/api/users/extract-document');
    expect(jsonDecode(request.body), {
      'document_image_base64': base64Encode(documentBytes),
    });
    expect(_text(tester, _arabic), _extracted['full_name_ar']);
    expect(
      _text(tester, 'الاسم الكامل بالإنجليزي (اختياري)'),
      _extracted['full_name_en'],
    );
    expect(_text(tester, _identity), '123456789');
    expect(_text(tester, _address), 'الخليل');
    expect(_text(tester, 'رقم الجوال *'), isEmpty);
    expect(api.sent('POST'), hasLength(1), reason: 'nothing is saved alone');

    await _enter(tester, _arabic, 'أحمد محمد الخطيب');
    final body = await create(tester);
    expect(body['full_name_ar'], 'أحمد محمد الخطيب');
    expect(body['identity_number'], '123456789');
    expect(body['id_image_base64'], base64Encode(documentBytes));
    expect(body.containsKey('country'), isFalse);
    expect(body.containsKey('city'), isFalse);
  });

  testWidgets('a failed extraction leaves manual entry open', (tester) async {
    await showEmployees(
      tester,
      () => jsonReply({'detail': 'تعذر الاتصال بخدمة Gemini'}, 502),
    );
    await _enter(tester, _arabic, 'عز الموظف');
    await _attach(tester, 'تصوير / إرفاق صورة الهوية *', 'اختيار من المعرض');
    await _runExtraction(tester);
    expect(find.textContaining('تعذر الاتصال بخدمة Gemini'), findsOneWidget);
    expect(find.textContaining('يمكنك إدخال البيانات يدوياً'), findsOneWidget);
    expect(_text(tester, _arabic), 'عز الموظف');

    await _enter(tester, _identity, '987654321');
    await _enter(tester, _address, 'رام الله');
    final body = await create(tester);
    expect(body['full_name_ar'], 'عز الموظف');
    expect(body['identity_number'], '987654321');
  });

  testWidgets('an unclear document changes nothing and says so', (
    tester,
  ) async {
    await showEmployees(
      tester,
      () => jsonReply({'confidence': {}, 'needs_review': true}),
    );
    await _enter(tester, _arabic, 'عز الموظف');
    await _attach(tester, 'تصوير / إرفاق صورة الهوية *', 'اختيار من المعرض');
    await _runExtraction(tester);
    expect(find.textContaining('لم تُقرأ بيانات واضحة'), findsOneWidget);
    expect(_text(tester, _arabic), 'عز الموظف');
  });

  testWidgets('a typed address is not replaced by the city', (tester) async {
    await showEmployees(tester, () => jsonReply(_extracted));
    await _enter(tester, _address, 'الخليل - عين سارة');
    await _attach(tester, 'تصوير / إرفاق صورة الهوية *', 'اختيار من المعرض');
    await _runExtraction(tester);
    expect(_text(tester, _address), 'الخليل - عين سارة');
    expect(_text(tester, _identity), '123456789');
  });

  testWidgets('nothing is sent without an image or without consent', (
    tester,
  ) async {
    await showEmployees(tester, () => jsonReply(_extracted));
    await tester.tap(_extract);
    await tester.pumpAndSettle();
    expect(find.text('أرفق صورة الهوية أولاً.'), findsOneWidget);

    await _attach(tester, 'تصوير / إرفاق صورة الهوية *', 'اختيار من المعرض');
    await tester.tap(_extract);
    await tester.pumpAndSettle();
    await tester.tap(find.text('إلغاء'));
    await tester.pumpAndSettle();
    expect(api.sent('POST'), isEmpty);
  });

  testWidgets('customer extraction keeps its endpoint and fields', (
    tester,
  ) async {
    FakeImagePicker.install();
    api = await RecordingApi.signIn((_) => jsonReply(_extracted));
    await showScreen(
      tester,
      AddCustomerScreen(service: CustomerService(apiClient: api.client)),
    );
    await _attach(tester, 'تصوير / إرفاق صورة الوثيقة *', 'تصوير الوثيقة');
    await _runExtraction(tester);

    expect(api.requests.single.url.path, '/api/customers/extract-document');
    expect(api.lastBody['document_type'], 'palestinian_id');
    expect(
      _text(tester, 'الاسم الرباعي بالعربي *'),
      _extracted['full_name_ar'],
    );
    expect(_text(tester, 'رقم الهوية الفلسطينية *'), '123456789');
    expect(_text(tester, 'الدولة'), 'فلسطين');
    expect(_text(tester, 'مدينة السكن الحالية'), 'الخليل');
  });
}
