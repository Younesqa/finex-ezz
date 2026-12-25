import 'package:flutter/material.dart';

/// Asks before an identity document is sent for OCR.
Future<bool> confirmDocumentExtraction(BuildContext context) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('استخراج بيانات الوثيقة'),
        content: const Text(
          'سيتم إرسال صورة الوثيقة إلى Gemini عبر الخادم لاستخراج البيانات. '
          'راجع البيانات المستخرجة وصححها قبل الحفظ.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('إلغاء'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('متابعة'),
          ),
        ],
      ),
    ) ??
    false;

class DocumentExtractionButton extends StatelessWidget {
  const DocumentExtractionButton({
    super.key,
    required this.extracting,
    required this.onPressed,
  });

  final bool extracting;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
    onPressed: extracting ? null : onPressed,
    icon: extracting
        ? const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          )
        : const Icon(Icons.auto_awesome_outlined),
    label: Text(
      extracting
          ? 'جارٍ استخراج البيانات...'
          : 'استخراج البيانات باستخدام OCR والذكاء الاصطناعي',
    ),
  );
}
