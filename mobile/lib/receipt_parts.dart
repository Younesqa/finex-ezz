import 'package:flutter/material.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;

import 'services/system_settings_service.dart';

/// Asks for the paper size; the one of the system settings is emphasized.
Future<PdfPageFormat?> chooseReceiptPaper(
  BuildContext context,
  ReceiptSettings settings,
) => showDialog<PdfPageFormat>(
  context: context,
  builder: (dialogContext) {
    Widget paper(String value, String label, PdfPageFormat format) {
      void choose() => Navigator.pop(dialogContext, format);
      return settings.paper == value
          ? FilledButton(onPressed: choose, child: Text(label))
          : TextButton(onPressed: choose, child: Text(label));
    }

    return AlertDialog(
      title: const Text('حجم ورقة الطباعة'),
      content: const Text('اختر حجم الورقة المناسب لطابعتك.'),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(dialogContext),
          child: const Text('إلغاء'),
        ),
        paper('A4', 'A4', PdfPageFormat.a4),
        paper(
          '80mm',
          'إيصال 80mm',
          const PdfPageFormat(80 * PdfPageFormat.mm, 300 * PdfPageFormat.mm),
        ),
      ],
    );
  },
);

/// The company at the top of a receipt. Without [arabic] fonts only what is
/// written in Latin letters is shown, instead of broken glyphs.
List<pw.Widget> receiptHeader(
  ReceiptSettings settings, {
  required pw.Font regular,
  required pw.Font bold,
  bool arabic = true,
}) {
  pw.Widget line(String text, pw.Font font, double size) => pw.Center(
    child: pw.Text(
      text,
      textAlign: pw.TextAlign.center,
      textDirection: arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr,
      style: pw.TextStyle(font: font, fontSize: size),
    ),
  );
  pw.MemoryImage? logo;
  if (settings.showLogo && settings.logo != null) {
    try {
      logo = pw.MemoryImage(settings.logo!);
    } catch (_) {
      // A receipt without its logo is better than none.
    }
  }
  final contact = [
    ?settings.phone,
    ?settings.email,
  ].join(' - ');
  return [
    if (logo != null) pw.Center(child: pw.Image(logo, height: 58)),
    line(
      (arabic ? settings.nameAr : null) ?? settings.nameEn ?? 'FinEx',
      bold,
      18,
    ),
    if (arabic && settings.nameAr != null && settings.nameEn != null)
      line(settings.nameEn!, regular, 10),
    if (arabic && settings.showAddress && settings.address != null)
      line(settings.address!, regular, 9),
    if (contact.isNotEmpty) line(contact, regular, 9),
  ];
}

/// The text of the system settings at the bottom of a receipt.
List<pw.Widget> receiptFooter(
  ReceiptSettings settings,
  pw.Font font, {
  bool arabic = true,
}) => [
  if (arabic && settings.footer != null) ...[
    pw.Divider(),
    pw.Center(
      child: pw.Text(
        settings.footer!,
        textAlign: pw.TextAlign.center,
        textDirection: pw.TextDirection.rtl,
        style: pw.TextStyle(font: font, fontSize: 9),
      ),
    ),
  ],
];
