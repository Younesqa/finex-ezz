import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/work_sectors.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _customer({String? sector, String? profession}) => {
  'customer_id': 9,
  'full_name_ar': 'أحمد محمد',
  'phone': '0591234567',
  'country': 'فلسطين',
  'work_sector': sector,
  'profession': profession,
  'customer_status': 'regular',
  'document_type': 'palestinian_id',
  'document_number': '123456789',
  'has_document_image': true,
  'is_active': true,
  'created_at': '2026-12-01T00:00:00Z',
};

final _sector = find.byKey(const ValueKey('customer-work-sector'));
final _profession = find.descendant(
  of: find.byKey(const ValueKey('customer-profession')),
  matching: find.byType(TextField),
);

/// What an open menu offers; the field also lays out hidden entries.
Finder _offered(String label) =>
    find.widgetWithText(MenuItemButton, label).hitTestable();

void main() {
  tearDown(FinExSession.clear);

  Future<RecordingApi> open(
    WidgetTester tester, {
    String? sector,
    String? profession,
  }) async {
    final customer = _customer(sector: sector, profession: profession);
    final api = await RecordingApi.signIn((_) => jsonReply(customer));
    await showScreen(
      tester,
      AddCustomerScreen(
        customer: CustomerModel.fromJson(customer),
        service: CustomerService(apiClient: api.client),
      ),
    );
    return api;
  }

  Future<void> choose(WidgetTester tester, String sector) async {
    await tester.tap(_sector);
    await tester.pumpAndSettle();
    await tester.tap(find.text(sector).last);
    await tester.pumpAndSettle();
  }

  String typed(WidgetTester tester) =>
      tester.widget<TextField>(_profession).controller!.text;

  Future<(Object?, Object?)> save(WidgetTester tester, RecordingApi api) async {
    await tester.tap(find.text('حفظ التعديلات'));
    await tester.pumpAndSettle();
    final sent = api.lastBody;
    return (sent['work_sector'], sent['profession']);
  }

  testWidgets('a sector offers its professions', (tester) async {
    final api = await open(tester);
    await choose(tester, 'القانون');
    await tester.tap(_profession);
    await tester.pumpAndSettle();
    expect(_offered('كاتب عدل'), findsOneWidget);
    expect(_offered('طبيب'), findsNothing);
    await tester.tap(_offered('كاتب عدل'));
    await tester.pumpAndSettle();
    expect(typed(tester), 'كاتب عدل');

    // It does not belong to the next sector.
    await choose(tester, 'الصحة');
    expect(typed(tester), isEmpty);
    await tester.tap(_profession);
    await tester.pumpAndSettle();
    expect(_offered('كاتب عدل'), findsNothing);
    await tester.tap(_offered('صيدلي'));
    await tester.pumpAndSettle();
    expect(await save(tester, api), ('الصحة', 'صيدلي'));
  });

  testWidgets('a typed profession is kept exactly as typed', (tester) async {
    final api = await open(tester);
    await choose(tester, 'التعليم');
    await tester.tap(_profession);
    await tester.pumpAndSettle();
    // Also the beginning of an entry, which must not replace it.
    await tester.enterText(_profession, 'مدير');
    await tester.pumpAndSettle();
    expect(_offered('مدير مدرسة'), findsOneWidget);
    expect(_offered('معلم'), findsNothing);
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(typed(tester), 'مدير');

    await choose(tester, 'الصحة');
    expect(typed(tester), 'مدير');
    expect(await save(tester, api), ('الصحة', 'مدير'));
  });

  testWidgets('older values that are in no list are kept', (tester) async {
    final api = await open(tester, sector: 'قطاع قديم', profession: 'فلكي');
    expect(find.text('قطاع قديم'), findsOneWidget);
    expect(typed(tester), 'فلكي');
    expect(await save(tester, api), ('قطاع قديم', 'فلكي'));
  });

  testWidgets('both may stay empty', (tester) async {
    final api = await open(tester, sector: 'القانون');
    await choose(tester, 'غير محدد');
    expect(await save(tester, api), (null, null));
  });

  test('no profession is listed twice', () {
    final all = professionsOf(null);
    expect(all.toSet().length, all.length);
  });
}
