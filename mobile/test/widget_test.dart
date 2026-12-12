
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/main.dart';

void main() {
  testWidgets('FinEx app launches successfully', (WidgetTester tester) async {
    await tester.pumpWidget(const FinExApp());

    expect(find.byType(FinExApp), findsOneWidget);
  });
}
