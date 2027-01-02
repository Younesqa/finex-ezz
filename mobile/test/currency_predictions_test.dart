import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/currency_predictions_screen.dart';
import 'package:mobile/services/currency_prediction_service.dart';
import 'package:mobile/session_context.dart';

import 'form_test_support.dart';
import 'transfer_test_support.dart';

void main() {
  tearDown(() {
    FinExSession.clear();
    CurrencyPredictionsStore.updateFromBackend([]);
  });

  testWidgets('shows why there is no prediction, then the one of the server', (
    tester,
  ) async {
    var ready = false;
    final api = await RecordingApi.signIn(
      (_) => ready
          ? jsonReply([
              {
                'pair': 'USD/ILS',
                'days': 1,
                'direction': 'down',
                'confidence': 0.55,
                'explanation': 'شرح قصير',
                'target_date': '2027-01-03',
                'predicted_at': '2027-01-02T08:00:00Z',
              },
            ])
          : jsonReply({'detail': 'خدمة التوقع غير مهيأة.'}, 503),
    );
    await showScreen(
      tester,
      CurrencyPredictionsScreen(
        service: CurrencyPredictionService(apiClient: api.client),
      ),
    );
    expect(find.text('خدمة التوقع غير مهيأة.'), findsOneWidget);

    ready = true;
    await tester.tap(find.text('إعادة المحاولة'));
    await tester.pumpAndSettle();
    expect(api.sent('GET').last.url.path, '/currency-predictions');
    expect(find.text('انخفاض'), findsOneWidget);
    expect(find.text('الثقة: 55.0%'), findsOneWidget);
    expect(find.text('شرح قصير'), findsOneWidget);
  });
}
