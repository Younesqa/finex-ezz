import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mobile/audit_logs_screen.dart';
import 'package:mobile/branches_screen.dart';
import 'package:mobile/customers_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_errors.dart';
import 'package:mobile/services/attendance_service.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/cashbox_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/exchange_service.dart';
import 'package:mobile/services/payout_authorization_service.dart';
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/services/valuation_rate_service.dart';
import 'package:mobile/session_context.dart';

import 'transfer_test_support.dart';

const _entered = '987654321-secret-أحمد';

Map<String, dynamic> _item(
  String field,
  String type, {
  String msg = 'Some English rule',
  Map<String, dynamic>? ctx,
}) => {
  'loc': ['body', field],
  'type': type,
  'msg': msg,
  'input': _entered,
  'ctx': ?ctx,
};

final _refusedPhone = {
  'detail': [
    _item('phone', 'phone_number_invalid', msg: 'رقم الهاتف غير صالح.'),
    _item('full_name_ar', 'missing'),
  ],
};

void main() {
  late http.Response answer;
  late ApiClient api;

  Future<void> signIn() async {
    AuthService.resetForTesting();
    final auth = AuthService(storage: MemoryStorage());
    await http.runWithClient(
      () => auth.login(username: 'ali', password: 'x', rememberMe: true),
      loginClient,
    );
    api = ApiClient(authService: auth, client: MockClient((_) async => answer));
    FinExSession.clear();
    FinExSession.setVerifiedSession(
      user: 'ali',
      branch: '1',
      branchLabel: '1',
      manager: true,
    );
  }

  tearDown(FinExSession.clear);

  test('the kinds of errors stay and keep their reasons', () async {
    await signIn();
    final uri = Uri.parse('http://x/y');
    answer = jsonReply({'detail': 'Branch not found'}, 403);
    await expectLater(
      api.get(uri),
      throwsA(
        isA<Forbidden>()
            .having((e) => e.responseBody, 'body', contains('Branch not found'))
            .having((e) => '$e', 'text', isNot(contains('Branch'))),
      ),
    );
    answer = jsonReply(_refusedPhone, 422);
    await expectLater(api.get(uri), throwsA(isA<ValidationError>()));
    for (final status in [400, 404, 409, 500]) {
      answer = jsonReply({'detail': 'x'}, status);
      expect((await api.get(uri)).statusCode, status);
    }
  });

  test('a readable reason is shown, a technical one is not', () {
    expect(describeDetail('الطلب معالج مسبقاً.'), 'الطلب معالج مسبقاً.');
    expect(describeDetail('Customer not found'), 'الزبون غير موجود في فرعك.');
    expect(
      describeDetail('You do not have permission to manage users'),
      forbiddenMessage,
    );
    for (final technical in [
      'duplicate key value violates unique constraint "users_pkey"',
      '{"name": "أحمد"}',
      '[أحمد]',
      '',
      7,
      null,
      {'أ': 'ب'},
      <Object?>[],
    ]) {
      expect(describeDetail(technical), isNull, reason: '$technical');
    }
  });

  test('a refused field gets its name and rule, never its value', () {
    final detail = [
      _item('phone', 'phone_number_invalid', msg: 'رقم الهاتف غير صالح.'),
      _item('full_name_ar', 'string_too_long', ctx: {'max_length': 150}),
      _item('username', 'string_too_short', ctx: {'min_length': 3}),
      _item('branch_name', 'string_too_short', ctx: {'min_length': 1}),
      _item('amount', 'greater_than', ctx: {'gt': 0}),
      _item('email', 'value_error', msg: 'Value error, Invalid email address'),
      _item(
        'document_number',
        'value_error',
        msg: 'Value error, $_entered x'.replaceAll('أحمد', ''),
      ),
      _item('unknown_field', 'something_new'),
      'not a map',
    ];
    expect(fieldErrors(detail), {
      'phone': 'رقم الهاتف غير صالح.',
      'full_name_ar': 'الحد الأقصى 150 حرفًا.',
      'username': 'الحد الأدنى 3 أحرف.',
      'branch_name': 'هذا الحقل مطلوب.',
      'amount': 'يجب أن تكون القيمة أكبر من 0.',
      'email': 'البريد الإلكتروني غير صحيح.',
      'document_number': 'القيمة غير صالحة.',
      'unknown_field': 'القيمة غير صالحة.',
    });
    final text = describeDetail(detail)!;
    expect(text, contains('رقم الهاتف: رقم الهاتف غير صالح.'));
    expect(text, contains('البيانات: القيمة غير صالحة.'));
    for (final hidden in [
      'secret',
      '987654321',
      'أحمد',
      'unknown_field',
      '{',
    ]) {
      expect(text, isNot(contains(hidden)));
    }
  });

  test('whatever is thrown becomes a text for users', () {
    for (final (error, text) in [
      (const NetworkError(), 'تعذر الاتصال بالخادم.'),
      (const Forbidden(), forbiddenMessage),
      (const Forbidden('<html>'), forbiddenMessage),
      (
        const ValidationError('not json'),
        'رفض الخادم البيانات المدخلة لأنها غير صالحة.',
      ),
      (Exception('تعذر الحفظ.'), 'تعذر الحفظ.'),
      (Exception('socket 104'), 'تعذر إكمال العملية. حاول مجدداً.'),
      (StateError('bad'), 'تعذر إكمال العملية. حاول مجدداً.'),
      (
        const FormatException('Unexpected char'),
        'استجابة غير صالحة من الخادم.',
      ),
      (null, 'تعذر إكمال العملية. حاول مجدداً.'),
    ]) {
      expect(errorMessage(error), text, reason: '$error');
    }
  });

  group('every service', () {
    late Map<String, Future<Object?> Function()> calls;

    void services() => calls = {
      'branches': BranchService(apiClient: api).getBranches,
      'users': UserService(apiClient: api).getUsers,
      'customers': CustomerService(apiClient: api).getCustomers,
      'attendance': AttendanceService(apiClient: api).getStatus,
      'cashboxes': CashboxService(apiClient: api).getMine,
      'exchanges': ExchangeService(apiClient: api).list,
      'transfers': TransferService(apiClient: api).currencies,
      'valuations': ValuationRateService(apiClient: api).load,
      'payouts': PayoutAuthorizationService(apiClient: api).list,
    };

    Future<String> messageOf(Future<Object?> Function() call) async {
      try {
        await call();
      } catch (error) {
        return errorMessage(error);
      }
      fail('no error');
    }

    test('passes the reason of 403 and the fields of 422 on', () async {
      await signIn();
      services();
      for (final MapEntry(key: name, value: call) in calls.entries) {
        answer = jsonReply({'detail': 'يلزم مدير الفرع المستلم.'}, 403);
        expect(await messageOf(call), 'يلزم مدير الفرع المستلم.', reason: name);
        answer = jsonReply({'detail': 'permission denied for table x'}, 403);
        expect(await messageOf(call), forbiddenMessage, reason: name);
        answer = jsonReply(_refusedPhone, 422);
        final refused = await messageOf(call);
        expect(refused, contains('رقم الهاتف غير صالح.'), reason: name);
        expect(refused, contains('الاسم بالعربي: هذا الحقل مطلوب.'));
        expect(refused, isNot(contains('secret')), reason: name);
      }
    });

    test('shows a reason of 409 and hides technical texts', () async {
      await signIn();
      services();
      for (final MapEntry(key: name, value: call) in calls.entries) {
        for (final status in [400, 404, 409, 500]) {
          answer = jsonReply({
            'detail': 'psycopg.errors.UndefinedTable: relation "x"',
          }, status);
          final text = await messageOf(call);
          expect(text, isNot(contains('psycopg')), reason: '$name $status');
          expect(text, matches(RegExp('[؀-ۿ]')), reason: '$name $status');
        }
        if (name == 'cashboxes') continue; // It only reads: no conflicts.
        answer = jsonReply({'detail': 'تغيّرت البيانات أثناء العملية.'}, 409);
        expect(
          await messageOf(call),
          'تغيّرت البيانات أثناء العملية.',
          reason: name,
        );
      }
    });
  });

  group('screens', () {
    Future<String> show(WidgetTester tester, Widget screen) async {
      tester.view
        ..physicalSize = const Size(1000, 3000)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(MaterialApp(home: screen));
      await tester.pumpAndSettle();
      return tester
          .widgetList<Text>(find.byType(Text))
          .map((text) => text.data)
          .join('\n');
    }

    testWidgets('customers show the field, not the answer', (tester) async {
      await signIn();
      answer = jsonReply(_refusedPhone, 422);
      final text = await show(
        tester,
        CustomersListScreen(service: CustomerService(apiClient: api)),
      );
      expect(text, contains('رقم الهاتف غير صالح.'));
      for (final raw in ['{', 'loc', 'secret', 'ValidationError', 'HTTP 422']) {
        expect(text, isNot(contains(raw)));
      }
    });

    testWidgets('branches show the reason of a refusal', (tester) async {
      await signIn();
      answer = jsonReply({'detail': 'Branch not found'}, 404);
      final text = await show(
        tester,
        BranchesScreen(branchService: BranchService(apiClient: api)),
      );
      expect(text, contains('الفرع غير موجود.'));
      expect(text, isNot(contains('Exception')));
    });

    testWidgets('a screen without a session says so in Arabic', (tester) async {
      AuthService.resetForTesting();
      final text = await show(tester, const AuditLogsScreen());
      expect(text, contains('انتهت الجلسة'));
      expect(text, isNot(contains('session has expired')));
    });
  });

  test('bodies in UTF-8 without a charset are read', () {
    final body = utf8.decode(jsonReply({'detail': 'نص'}, 403).bodyBytes);
    expect(describeApiError(Forbidden(body)), 'نص');
  });
}
