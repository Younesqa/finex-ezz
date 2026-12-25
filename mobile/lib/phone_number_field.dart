import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

// The server enforces the same rules in backend/app/schemas/phone.py.

/// 05 followed by exactly 8 digits.
abstract final class MobilePhone {
  static const example = '0591234567';
  static const errorMessage =
      'رقم المحمول يجب أن يبدأ بـ 05 ويتكون من 10 أرقام فقط';
  static final _pattern = RegExp(r'^05[0-9]{8}$');

  static bool isValid(String value) => _pattern.hasMatch(value);
}

/// A Palestinian area code (02, 04, 08 or 09) followed by exactly 7 digits.
abstract final class LandlinePhone {
  static const example = '022345678';
  static final _pattern = RegExp(r'^0[2489][0-9]{7}$');

  static bool isValid(String value) => _pattern.hasMatch(value);
}

const mobileOrLandlineError =
    'أدخل رقم محمول من 10 أرقام يبدأ بـ 05، '
    'أو رقمًا أرضيًا من 9 أرقام يبدأ بـ 02 أو 04 أو 08 أو 09';

String? validatePhone(
  String? value, {
  bool required = true,
  bool allowLandline = false,
}) {
  final phone = value ?? '';
  if (phone.isEmpty) return required ? 'رقم الهاتف مطلوب' : null;
  if (MobilePhone.isValid(phone)) return null;
  if (!allowLandline) return MobilePhone.errorMessage;
  return LandlinePhone.isValid(phone) ? null : mobileOrLandlineError;
}

/// Refuses an edit that would exceed 10 digits instead of cutting it, so that
/// pasting a longer number never leaves a different, valid-looking one. An old
/// stored number that is already longer can still be shortened.
class _PhoneLengthFormatter extends TextInputFormatter {
  const _PhoneLengthFormatter();

  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) =>
      newValue.text.length <= MobilePhone.example.length ||
          newValue.text.length < oldValue.text.length
      ? newValue
      : oldValue;
}

/// Phone input used by every form. It validates while typing and on submit.
class PhoneNumberField extends StatelessWidget {
  const PhoneNumberField({
    super.key,
    required this.controller,
    required this.decoration,
    this.required = true,
    this.allowLandline = false,
    this.enabled = true,
    this.textAlign = TextAlign.start,
  });

  final TextEditingController controller;
  final InputDecoration decoration;
  final bool required;

  /// People have a mobile number; a branch or the company may have a landline.
  final bool allowLandline;
  final bool enabled;
  final TextAlign textAlign;

  @override
  Widget build(BuildContext context) =>
      ValueListenableBuilder<TextEditingValue>(
        valueListenable: controller,
        builder: (context, value, _) => TextFormField(
          controller: controller,
          enabled: enabled,
          textAlign: textAlign,
          keyboardType: TextInputType.phone,
          inputFormatters: [
            FilteringTextInputFormatter.digitsOnly,
            const _PhoneLengthFormatter(),
          ],
          // An emptied field shows no error until the form is submitted.
          autovalidateMode: value.text.isEmpty
              ? AutovalidateMode.disabled
              : AutovalidateMode.onUserInteraction,
          // After Form.reset() the field's own value is the last built text, not
          // the cleared one, so the controller is what gets validated.
          validator: (_) => validatePhone(
            controller.text,
            required: required,
            allowLandline: allowLandline,
          ),
          decoration: decoration.copyWith(
            helperText: allowLandline
                ? 'مثال: ${MobilePhone.example} أو ${LandlinePhone.example}'
                : 'مثال: ${MobilePhone.example}',
            errorMaxLines: 3,
          ),
        ),
      );
}
