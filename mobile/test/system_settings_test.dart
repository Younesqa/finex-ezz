import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/receipt_parts.dart';
import 'package:mobile/services/system_settings_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/system_settings_screen.dart';
import 'package:pdf/widgets.dart' as pw;

import 'form_test_support.dart';
import 'transfer_test_support.dart';

/// One transparent pixel.
const _png =
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

Map<String, dynamic> settingsJson([Map<String, dynamic> changes = const {}]) => {
  'company_name_ar': 'شركة الصرافة',
  'company_name_en': null,
  'company_phone': null,
  'company_address': null,
  'company_email': null,
  'company_logo': _png,
  'receipt_show_logo': true,
  'receipt_show_address': true,
  'receipt_footer': null,
  'receipt_paper': 'A4',
  'transfer_max_usd': null,
  'transfer_approval_threshold_usd': '5000',
  'exchange_approval_threshold_usd': '5000',
  'customer_identification_threshold_usd': '5000',
  'password_min_length': 12,
  'access_token_minutes': 30,
  'updated_at': null,
  'updated_by_name': null,
  ...changes,
};

void main() {
  tearDown(FinExSession.clear);

  final save = find.byKey(const ValueKey('save-settings'));
  Finder field(String key) => find.byKey(ValueKey(key));

  Future<RecordingApi> open(WidgetTester tester, {bool refuse = false}) async {
    var current = settingsJson();
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'PATCH') {
        if (refuse) return jsonReply({'detail': 'قيمة غير صالحة'}, 400);
        current = {
          ...current,
          ...jsonDecode(request.body) as Map<String, dynamic>,
          'updated_by_name': 'مدير الفرع',
          'updated_at': '2027-01-01T10:00:00Z',
        };
      }
      return jsonReply(current);
    });
    await showScreen(
      tester,
      SystemSettingsScreen(
        service: SystemSettingsService(apiClient: api.client),
      ),
    );
    await tester.pumpAndSettle();
    return api;
  }

  Future<void> tap(WidgetTester tester, Finder finder) async {
    await tester.ensureVisible(finder);
    await tester.pumpAndSettle();
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  testWidgets('only what was changed is sent', (tester) async {
    final api = await open(tester);
    await tap(tester, save);
    expect(find.text('لا توجد تغييرات للحفظ.'), findsOneWidget);
    await tap(tester, find.text('معلومات الشركة'));
    await tester.enterText(field('company_address'), ' الخليل ');
    await tap(tester, find.text('إزالة الشعار'));
    await tap(tester, save);
    expect(jsonDecode(api.sent('PATCH').single.body), {
      'company_address': 'الخليل',
      'company_logo': null,
    });
    expect(find.textContaining('آخر تعديل: مدير الفرع'), findsOneWidget);
    expect(api.sent('PATCH').single.url.path, endsWith('/system-settings'));
  });

  testWidgets('a new logo is sent', (tester) async {
    FakeImagePicker.install();
    final api = await open(tester);
    await tap(tester, find.text('معلومات الشركة'));
    await tap(tester, find.text('تغيير الشعار'));
    await tap(tester, save);
    expect(jsonDecode(api.sent('PATCH').single.body), {
      'company_logo': base64Encode(documentBytes),
    });
  });

  testWidgets('limits are confirmed, and may not be empty or zero', (
    tester,
  ) async {
    final api = await open(tester);
    await tap(tester, find.text('حدود الحوالات والصرافة'));
    await tester.enterText(field('transfer_approval_threshold_usd'), '0');
    // The section is closed again: it is checked all the same.
    await tap(tester, find.text('حدود الحوالات والصرافة'));
    await tap(tester, save);
    expect(find.textContaining('راجع الحقول'), findsOneWidget);
    await tap(tester, find.text('حدود الحوالات والصرافة'));
    await tester.enterText(field('transfer_approval_threshold_usd'), '3000');
    await tester.enterText(field('transfer_max_usd'), '20000');
    await tap(tester, save);
    expect(find.textContaining('جميع الفروع.'), findsOneWidget);
    expect(api.sent('PATCH'), isEmpty);
    await tester.tap(find.text('تأكيد'));
    await tester.pumpAndSettle();
    expect(jsonDecode(api.sent('PATCH').single.body), {
      'transfer_max_usd': '20000',
      'transfer_approval_threshold_usd': '3000',
    });
  });

  testWidgets('a refusal keeps what was entered', (tester) async {
    await open(tester, refuse: true);
    await tap(tester, find.text('معلومات الشركة'));
    await tester.enterText(field('company_name_en'), 'Exchange');
    await tap(tester, save);
    expect(find.text('قيمة غير صالحة'), findsOneWidget);
    expect(find.text('Exchange'), findsOneWidget);
  });

  testWidgets('without the permission nothing is read', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply(settingsJson()));
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: false,
    );
    await showScreen(
      tester,
      SystemSettingsScreen(
        service: SystemSettingsService(apiClient: api.client),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('لا تملك صلاحية إعدادات النظام.'), findsOneWidget);
    expect(api.requests, isEmpty);
  });

  testWidgets('a receipt uses them, and the defaults without an answer', (
    tester,
  ) async {
    var status = 200;
    final api = await RecordingApi.signIn(
      (_) => jsonReply(
        settingsJson({
          'company_name_en': 'Exchange Co',
          'company_phone': '022345678',
          'receipt_paper': '80mm',
        }),
        status,
      ),
    );
    final service = SystemSettingsService(apiClient: api.client);
    final settings = await service.forReceipt();
    expect(api.requests.single.url.path, endsWith('/system-settings/receipt'));
    final font = pw.Font.helvetica();
    List<pw.Widget> header(ReceiptSettings settings) =>
        receiptHeader(settings, regular: font, bold: font, arabic: false);
    final document = pw.Document()
      ..addPage(
        pw.Page(build: (_) => pw.Column(children: header(settings))),
      );
    expect(await tester.runAsync(document.save), isNotEmpty);
    expect(header(settings), hasLength(3)); // logo, name, phone

    status = 500;
    final defaults = await service.forReceipt();
    expect((defaults.nameAr, defaults.paper), (null, 'A4'));
    expect(header(defaults), hasLength(1));

    await showScreen(
      tester,
      Builder(
        builder: (context) => TextButton(
          onPressed: () => chooseReceiptPaper(context, settings),
          child: const Text('print'),
        ),
      ),
    );
    await tester.tap(find.text('print'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(FilledButton, 'إيصال 80mm'), findsOneWidget);
    expect(find.widgetWithText(TextButton, 'A4'), findsOneWidget);
  });
}
