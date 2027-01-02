import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:mobile/services/transfer_service.dart';
import 'package:mobile/session_context.dart';
import 'package:mobile/today_transfers_card.dart';
import 'package:mobile/transfer_store.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

void main() {
  tearDown(FinExSession.clear);

  Future<(RecordingApi, Widget)> open(http.Response Function() answer) async {
    final api = await RecordingApi.signIn((_) => answer());
    final service = TransferService(apiClient: api.client);
    return (api, Scaffold(body: TodayTransfersCard(service: service)));
  }

  String shown(WidgetTester tester) =>
      tester.widget<Text>(find.byKey(const ValueKey('today-transfers'))).data!;

  testWidgets('the count is the one of the server', (tester) async {
    final (api, card) = await open(() => jsonReply({'issued': 7}));
    await showScreen(tester, card);
    expect(shown(tester), '7');
    expect(api.requests.single.url.path, '/transfers/today');
    // Signing out empties the session, not the count of the day.
    FinExSession.clear();
    await showScreen(tester, const SizedBox());
    await showScreen(tester, card);
    expect(shown(tester), '7');
  });

  testWidgets('it says whose transfers are counted', (tester) async {
    final (_, card) = await open(() => jsonReply({'issued': 7}));
    for (final (manager, words) in [
      (true, 'حوالات كل موظفي فرعك اليوم'),
      (false, 'الحوالات التي أصدرتها اليوم'),
    ]) {
      FinExSession.setVerifiedSession(
        user: 'ali',
        branch: '1',
        branchLabel: 'الخليل',
        manager: manager,
        grants: const {},
      );
      await showScreen(tester, const SizedBox());
      await showScreen(tester, card);
      expect(find.textContaining(words), findsOneWidget);
    }
  });

  testWidgets('it is read again after a transfer, a screen and a pause', (
    tester,
  ) async {
    var count = 1;
    final (_, card) = await open(() => jsonReply({'issued': count}));
    await showScreen(tester, card);
    expect(shown(tester), '1');

    count = 2;
    recordIssuedTransfer(
      TransferView.fromJson(transferJson(status: 'pending')),
    );
    await tester.pumpAndSettle();
    expect(shown(tester), '2');

    final navigator = tester.state<NavigatorState>(find.byType(Navigator).last);
    navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold()));
    await tester.pumpAndSettle();
    count = 3;
    navigator.pop();
    await tester.pumpAndSettle();
    expect(shown(tester), '3');

    // The next day.
    count = 0;
    for (final state in [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(shown(tester), '0');
  });

  testWidgets('a failure shows no number, and a tap tries again', (
    tester,
  ) async {
    var fail = true;
    final (_, card) = await open(
      () => fail ? jsonReply({'detail': 'x'}, 500) : jsonReply({'issued': 4}),
    );
    await showScreen(tester, card);
    expect(shown(tester), '—');
    expect(find.textContaining('تعذر تحميل العدد'), findsOneWidget);
    fail = false;
    await tester.tap(find.byType(InkWell));
    await tester.pumpAndSettle();
    expect(shown(tester), '4');
  });
}
