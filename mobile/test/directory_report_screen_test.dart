import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/directory_report_screen.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

Map<String, dynamic> _user(int id, {bool active = true}) => {
  'user_id': id,
  'employee_number': id,
  'branch_id': 1,
  'full_name_ar': 'موظف رقم $id',
  'identity_number': '987654321',
  'phone': id == 1 ? '0591234567' : null,
  'username': 'user$id',
  'role': id == 1 ? 'manager' : 'employee',
  'is_active': active,
  'has_id_image': false,
  'hourly_wage_ils': '37.50',
};

void main() {
  tearDown(FinExSession.clear);

  /// Nothing on the screen adds or changes anything.
  void readsOnly(RecordingApi api) {
    expect(find.byType(TextField), findsOneWidget); // the search
    expect(find.byType(FilledButton), findsNothing);
    expect(find.byType(ElevatedButton), findsNothing);
    expect(find.byType(Switch), findsNothing);
    expect(find.byIcon(Icons.edit_outlined), findsNothing);
    expect(api.requests.every((request) => request.method == 'GET'), isTrue);
  }

  testWidgets('the employees are listed and cannot be changed', (tester) async {
    final api = await RecordingApi.signIn(
      (_) => jsonReply([_user(1), _user(2, active: false)]),
    );
    await showScreen(
      tester,
      DirectoryReportScreen.employees(
        userService: UserService(apiClient: api.client),
      ),
    );
    expect(find.text('العدد: 2'), findsOneWidget);
    expect(find.text('موظف رقم 1'), findsOneWidget);
    expect(find.textContaining('الدور: مدير'), findsOneWidget);
    expect(find.textContaining('0591234567'), findsOneWidget);
    expect(find.text('غير نشط'), findsOneWidget);
    // Identity numbers and wages are not part of a list of names.
    expect(find.textContaining('987654321'), findsNothing);
    expect(find.textContaining('37.5'), findsNothing);
    readsOnly(api);

    await tester.enterText(find.byType(TextField), 'رقم 2');
    await tester.pumpAndSettle();
    expect(find.text('موظف رقم 1'), findsNothing);
    expect(find.text('العدد: 1'), findsOneWidget);
  });

  testWidgets('more than one page of employees is read', (tester) async {
    final api = await RecordingApi.signIn((request) {
      final skip = int.parse(request.url.queryParameters['skip']!);
      return jsonReply([
        for (var id = skip + 1; id <= 130 && id <= skip + 100; id++) _user(id),
      ]);
    });
    await showScreen(
      tester,
      DirectoryReportScreen.employees(
        userService: UserService(apiClient: api.client),
      ),
    );
    expect(find.text('العدد: 130'), findsOneWidget);
    expect(api.requests, hasLength(2));
  });

  testWidgets('the branches are listed and cannot be changed', (tester) async {
    final api = await RecordingApi.signIn((_) => jsonReply([branchJson()]));
    await showScreen(
      tester,
      DirectoryReportScreen.branches(
        branchService: BranchService(apiClient: api.client),
      ),
    );
    expect(find.text('الخليل'), findsOneWidget);
    expect(find.textContaining('العنوان: الشارع الرئيسي'), findsOneWidget);
    readsOnly(api);
  });

  testWidgets('a failure is not shown as an empty list', (tester) async {
    var fail = true;
    final api = await RecordingApi.signIn(
      (_) => fail ? jsonReply({'detail': 'x'}, 500) : jsonReply([_user(1)]),
    );
    await showScreen(
      tester,
      DirectoryReportScreen.employees(
        userService: UserService(apiClient: api.client),
      ),
    );
    expect(find.text('تعذر تحميل المستخدمين.'), findsOneWidget);
    expect(find.text('لا توجد نتائج.'), findsNothing);
    fail = false;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(find.text('موظف رقم 1'), findsOneWidget);
  });
}
