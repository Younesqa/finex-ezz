// Moving an employee through the real screens, and the backend's own refusals,
// over HTTP against a running backend that uses an isolated test database:
//
//   flutter test test/employee_transfers_e2e_test.dart \
//     --dart-define=FINEX_API_BASE_URL=http://127.0.0.1:8001 \
//     <options printed by payout_authorization_e2e_data.py seed>
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/employee_transfers_screen.dart';
import 'package:mobile/services/api_client.dart';
import 'package:mobile/services/api_errors.dart';
import 'package:mobile/services/auth_service.dart';
import 'package:mobile/services/branch_service.dart';
import 'package:mobile/services/cashbox_service.dart';
import 'package:mobile/services/customer_service.dart';
import 'package:mobile/services/employee_transfer_service.dart';
import 'package:mobile/services/user_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/users_screen.dart';

import 'transfer_test_support.dart' show MemoryStorage;

const _tag = String.fromEnvironment('E2E_TAG');
const _password = String.fromEnvironment('E2E_PASSWORD');

class _Client extends http.BaseClient {
  final _inner = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    // An idle connection would keep a timer of the test clock.
    request.persistentConnection = false;
    return _inner.send(request);
  }
}

void main() {
  testWidgets(
    'request, refusals, approval and what others see',
    (tester) async {
      HttpOverrides.global = null;
      tester.view
        ..physicalSize = const Size(1000, 6000)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final client = _Client();

      Future<ApiClient> signIn(String name) async =>
          (await tester.runAsync(() async {
            AuthService.resetForTesting();
            FinExSession.clear();
            final auth = AuthService(storage: MemoryStorage());
            final user = AuthService.validateUserProfile(
              await auth.login(username: '$name-$_tag', password: _password),
            );
            FinExSession.setVerifiedSession(
              user: user['username'] as String,
              branch: '${user['branch_id']}',
              branchLabel: '${user['branch_id']}',
              manager: user['role'] == 'manager',
              grants: {
                for (final entry in user.entries)
                  if (entry.key.startsWith('can_') && entry.value is bool)
                    entry.key.substring(4): entry.value as bool,
              },
            );
            return ApiClient(authService: auth, client: client);
          }))!;

      Future<void> pumpUntil(bool Function() done, Object what) async {
        for (var i = 0; i < 300; i++) {
          if (done()) {
            await tester.pump(const Duration(milliseconds: 400));
            return;
          }
          await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 25)),
          );
          await tester.pump(const Duration(milliseconds: 25));
        }
        final texts = tester
            .widgetList<Text>(find.byType(Text))
            .map((widget) => widget.data)
            .join(' | ');
        fail('Not found: $what\nOn screen: $texts');
      }

      Future<void> waitFor(Finder finder) =>
          pumpUntil(() => finder.evaluate().isNotEmpty, finder);

      Future<void> tap(Finder finder) async {
        await waitFor(finder);
        await tester.ensureVisible(finder.last);
        await tester.tap(finder.last);
        await tester.pump(const Duration(milliseconds: 400));
        await tester.pump(const Duration(milliseconds: 400));
      }

      /// Pumps, because the services share static futures with the screens.
      Future<T> call<T>(Future<T> Function() request) async {
        T? result;
        Object? failure;
        var done = false;
        request().then<void>(
          (value) => (result, done) = (value, true),
          onError: (Object error) => (failure, done) = (error, true),
        );
        await pumpUntil(() => done, 'an answer');
        if (failure != null) throw failure!;
        return result as T;
      }

      Future<String> refusal(Future<Object?> Function() request) async {
        try {
          await call<Object?>(request);
        } catch (error) {
          return errorMessage(error);
        }
        fail('The backend did not refuse');
      }

      Future<void> show(Widget screen) async {
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(MaterialApp(home: screen));
      }

      Future<void> ask(ApiClient api, String name) async {
        await show(
          UsersScreen(
            userService: UserService(apiClient: api),
            transferService: EmployeeTransferService(apiClient: api),
          ),
        );
        await tap(
          find.descendant(
            of: find.ancestor(
              of: find.textContaining('— $name-$_tag'),
              matching: find.byType(ListTile),
            ),
            matching: find.byType(PopupMenuButton<String>),
          ),
        );
        await tap(find.text('طلب نقل إلى فرع آخر'));
        // The screen reads the branches again when it opens.
        await pumpUntil(
          () => BranchDirectory.records.value.isNotEmpty,
          'the branches',
        );
        await tap(find.byKey(const ValueKey('transfer-branch')));
        await tap(find.text('other-$_tag'));
        await tester.enterText(
          find.byKey(const ValueKey('transfer-reason')),
          'حاجة العمل في الفرع',
        );
        await tap(find.byKey(const ValueKey('transfer-send')));
      }

      var api = await signIn('thirdboss');
      await call(
        () => BranchDirectory.refresh(
          force: true,
          service: BranchService(apiClient: api),
        ),
      );
      await ask(api, 'mover');
      await waitFor(find.textContaining('أُرسل طلب النقل'));
      // The same employee again: the backend's reason is in the dialog.
      await ask(api, 'mover');
      await waitFor(find.text('يوجد طلب نقل معلّق لهذا الموظف.'));

      // The asking manager may not decide, nor may one of a third branch.
      final mine = EmployeeTransferService(apiClient: api);
      final request = (await call(mine.list)).single;
      expect(request.isPending, isTrue);
      expect(
        await refusal(() => mine.approve(request.id)),
        'لا تملك صلاحية تنفيذ هذه العملية.',
      );
      api = await signIn('boss');
      final foreign = EmployeeTransferService(apiClient: api);
      expect(await call(foreign.list), isEmpty);
      expect(
        await refusal(() => foreign.approve(request.id)),
        'لا تملك صلاحية تنفيذ هذه العملية.',
      );

      // The receiving manager decides on the screen, once.
      api = await signIn('stranger');
      final receiving = EmployeeTransferService(apiClient: api);
      await show(EmployeeTransfersScreen(service: receiving));
      await waitFor(find.textContaining('mover-$_tag'));
      await tap(find.text('موافقة'));
      await tap(find.text('تأكيد'));
      await waitFor(find.textContaining('تمت الموافقة'));
      expect(
        await refusal(() => receiving.approve(request.id)),
        'تمت معالجة هذا الطلب مسبقاً.',
      );
      final moved = await call(
        () => UserService(apiClient: api).getUsers(search: 'mover-$_tag'),
      );
      expect('${moved.single.branchId}', FinExSession.branchId);

      // Real answers of 403, 404 and 422, none of them raw.
      api = await signIn('nobody');
      final texts = [
        await refusal(EmployeeTransferService(apiClient: api).list),
        await refusal(CashboxService(apiClient: api).getEmployees),
        await refusal(
          () => CustomerService(apiClient: api).getCustomer(2147483647),
        ),
        await refusal(
          () => CustomerService(apiClient: api).createCustomer({
            'full_name_ar': '',
            'phone': '12-secret',
            'document_type': 'passport',
          }),
        ),
      ];
      expect(texts[0], forbiddenMessage);
      expect(texts[1], forbiddenMessage);
      expect(texts[2], 'الزبون غير موجود في فرعك.');
      expect(texts[3], contains('رقم الهاتف: '));
      expect(texts[3], contains('رقم الوثيقة: هذا الحقل مطلوب.'));
      for (final text in texts) {
        for (final raw in ['secret', '{', 'loc', 'permission', 'HTTP']) {
          expect(text, isNot(contains(raw)));
        }
      }

      await tester.pumpWidget(const SizedBox());
      client.close();
      await tester.pump(const Duration(minutes: 1));
    },
    skip: _tag.isEmpty,
    timeout: const Timeout(Duration(minutes: 3)),
  );
}
