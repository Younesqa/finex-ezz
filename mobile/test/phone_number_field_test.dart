import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/phone_number_field.dart';

void main() {
  test('accepts exactly 10 digits that start with 05', () {
    expect(validatePhone('0591234567'), isNull);
    expect(validatePhone(MobilePhone.example), isNull);
  });

  for (final (reason, value) in [
    ('9 digits', '059123456'),
    ('11 digits', '05912345678'),
    ('no leading zero', '591234567'),
    ('another prefix', '0691234567'),
    ('international prefix', '+970591234567'),
    ('a space inside', '05 91234567'),
    ('a space around', ' 0591234567'),
    ('a trailing newline', '0591234567\n'),
    ('letters', 'AB91234567'),
    ('symbols', '059-123456'),
    ('Arabic digits', '٠٥٩١٢٣٤٥٦٧'),
  ]) {
    test('refuses $reason', () {
      expect(validatePhone(value), MobilePhone.errorMessage);
    });
  }

  for (final number in ['022345678', '042345678', '082345678', '092345678']) {
    test('$number is valid only where a landline is allowed', () {
      expect(LandlinePhone.isValid(number), isTrue);
      expect(MobilePhone.isValid(number), isFalse);
      expect(validatePhone(number), MobilePhone.errorMessage);
      expect(validatePhone(number, allowLandline: true), isNull);
    });
  }

  test('a mobile is not a landline but both are valid for a branch', () {
    expect(LandlinePhone.isValid('0591234567'), isFalse);
    expect(validatePhone('0591234567', allowLandline: true), isNull);
  });

  for (final number in [
    '02234567',
    '0223456789',
    '22345678',
    '032345678',
    '059123456',
    '05912345678',
    '+97022345678',
    '02 2345678',
    '0223456AB',
  ]) {
    test('$number is neither a landline nor a mobile', () {
      expect(validatePhone(number, allowLandline: true), mobileOrLandlineError);
    });
  }

  test('an empty number is refused only where it is required', () {
    expect(validatePhone(''), 'رقم الهاتف مطلوب');
    expect(validatePhone(null), 'رقم الهاتف مطلوب');
    expect(validatePhone('', required: false), isNull);
    expect(
      validatePhone('059', required: false),
      MobilePhone.errorMessage,
    );
  });

  group('field', () {
    late TextEditingController controller;
    final form = GlobalKey<FormState>();

    Future<void> show(WidgetTester tester, [String initial = '']) async {
      controller = TextEditingController(text: initial);
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Form(
              key: form,
              child: PhoneNumberField(
                controller: controller,
                decoration: const InputDecoration(labelText: 'الهاتف'),
              ),
            ),
          ),
        ),
      );
    }

    Future<void> type(WidgetTester tester, String text) async {
      await tester.enterText(find.byType(TextFormField), text);
      await tester.pump();
    }

    testWidgets('validates while typing and shows an example', (tester) async {
      await show(tester);
      expect(find.text('مثال: 0591234567'), findsOneWidget);
      expect(find.text(MobilePhone.errorMessage), findsNothing);

      await type(tester, '059123456');
      expect(find.text(MobilePhone.errorMessage), findsOneWidget);

      await type(tester, '0591234567');
      expect(find.text(MobilePhone.errorMessage), findsNothing);
      expect(form.currentState!.validate(), isTrue);
    });

    testWidgets('letters and symbols never enter the field', (tester) async {
      await show(tester);
      await type(tester, 'AB05-9');
      expect(controller.text, '059');
    });

    testWidgets('an 11th digit is refused without changing the number', (
      tester,
    ) async {
      await show(tester);
      await type(tester, '0591234567');
      await type(tester, '05912345678');
      expect(controller.text, '0591234567');
    });

    testWidgets('a longer pasted number is refused, not cut', (tester) async {
      await show(tester);
      await type(tester, '05912345678');
      expect(controller.text, isEmpty);
    });

    testWidgets('an old number is shown whole and can be corrected', (
      tester,
    ) async {
      await show(tester, '+970590000001');
      expect(controller.text, '+970590000001');
      expect(form.currentState!.validate(), isFalse);

      await type(tester, '+97059000000');
      expect(controller.text, '97059000000');
      await type(tester, '0590000001');
      expect(form.currentState!.validate(), isTrue);
    });

    testWidgets('clearing a saved form shows no error', (tester) async {
      await show(tester);
      await type(tester, '0591234567');
      form.currentState!.reset();
      controller.clear();
      await tester.pump();
      expect(find.text('رقم الهاتف مطلوب'), findsNothing);
      expect(form.currentState!.validate(), isFalse);
      await tester.pump();
      expect(find.text('رقم الهاتف مطلوب'), findsOneWidget);
    });
  });
}
