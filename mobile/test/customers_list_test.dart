import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/customer_picker.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

void main() {
  tearDown(FinExSession.clear);

  /// Keeps the state of customer 9, as the server does.
  Future<(RecordingApi, CustomerService)> connect({
    bool manager = true,
    bool refuse = false,
  }) async {
    var active = true;
    Map<String, dynamic> customer() => {
      'customer_id': 9,
      'full_name_ar': 'أحمد',
      'is_active': active,
    };
    final api = await RecordingApi.signIn((request) {
      if (request.method == 'PATCH') {
        if (refuse) return jsonReply({'detail': 'مرفوض'}, 409);
        active = (jsonDecode(request.body) as Map)['is_active'] as bool;
        return jsonReply(customer());
      }
      final filter = request.url.queryParameters['is_active'];
      return jsonReply([if (filter == null || filter == '$active') customer()]);
    });
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: 'الخليل',
      manager: manager,
      grants: const {'view_customers': true, 'manage_customers': true},
    );
    return (api, CustomerService(apiClient: api.client));
  }

  Future<void> tap(WidgetTester tester, Finder finder) async {
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  for (final manager in [true, false]) {
    testWidgets(
      '${manager ? 'a manager' : 'an employee'} disables and enables again',
      (tester) async {
        final (api, service) = await connect(manager: manager);
        await showScreen(tester, CustomersListScreen(service: service));
        await tap(tester, find.byType(Switch));
        await tap(tester, find.text('رجوع'));
        expect(api.sent('PATCH'), isEmpty);

        await tap(tester, find.byType(Switch));
        await tap(tester, find.text('تعطيل'));
        expect(api.sent('PATCH').single.url.path, endsWith('/9/status'));
        expect(find.text('أحمد (معطّل)'), findsOneWidget);

        // Opened again, it is still there.
        await showScreen(tester, const SizedBox());
        await showScreen(tester, CustomersListScreen(service: service));
        expect(find.text('أحمد (معطّل)'), findsOneWidget);
        await tap(tester, find.byType(Switch));
        expect(find.text('أحمد'), findsOneWidget);
        expect(jsonDecode(api.sent('PATCH').last.body), {'is_active': true});
      },
    );
  }

  testWidgets('it stays in sight under the filter of active ones', (
    tester,
  ) async {
    final (_, service) = await connect();
    await showScreen(tester, CustomersListScreen(service: service));
    await tap(tester, find.byType(DropdownButtonFormField<bool?>));
    await tap(tester, find.text('نشط').last);
    await tap(tester, find.byType(Switch));
    await tap(tester, find.text('تعطيل'));
    expect(find.text('أحمد (معطّل)'), findsOneWidget);
  });

  testWidgets('a refusal changes nothing', (tester) async {
    final (_, service) = await connect(refuse: true);
    await showScreen(tester, CustomersListScreen(service: service));
    await tap(tester, find.byType(Switch));
    await tap(tester, find.text('تعطيل'));
    expect(find.text('مرفوض'), findsOneWidget);
    expect(tester.widget<Switch>(find.byType(Switch)).value, isTrue);
  });

  testWidgets('disabled customers are offered only for reading', (
    tester,
  ) async {
    final (_, service) = await connect();
    await service.updateCustomerStatus(9, false);
    await showScreen(tester, CustomerPicker(service: service));
    expect(find.text('لا يوجد زبون مطابق'), findsOneWidget);
    await showScreen(tester, const SizedBox());
    await showScreen(
      tester,
      CustomerPicker(service: service, includeInactive: true),
    );
    expect(find.text('أحمد (معطّل)'), findsOneWidget);
  });
}
