import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

import 'services/exchange_service.dart';

// Fill these values from the manager's company settings API later.
class FinExReceiptSettings {
  static String companyName = 'FinEx';
  static String? logoAssetPath;
}

/// Asks for the paper size and prints a completed exchange.
Future<void> printExchangeReceipt(
  BuildContext context,
  ExchangeRecord record,
) async {
  final messenger = ScaffoldMessenger.of(context);
  final paper = await showDialog<PdfPageFormat>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: const Text('حجم ورقة الطباعة'),
      content: const Text('اختر حجم الورقة المناسب لطابعتك.'),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(dialogContext),
          child: const Text('إلغاء'),
        ),
        TextButton(
          onPressed: () => Navigator.pop(dialogContext, PdfPageFormat.a4),
          child: const Text('A4'),
        ),
        TextButton(
          onPressed: () => Navigator.pop(
            dialogContext,
            PdfPageFormat(80 * PdfPageFormat.mm, 200 * PdfPageFormat.mm),
          ),
          child: const Text('إيصال 80mm'),
        ),
      ],
    ),
  );
  if (paper == null) return;
  try {
    final pdf = await _build(record, paper);
    await Printing.layoutPdf(onLayout: (_) async => pdf, format: paper);
  } catch (_) {
    messenger.showSnackBar(
      const SnackBar(content: Text('العملية منفذة، لكن تعذرت طباعة السند.')),
    );
  }
}

Future<Uint8List> _build(ExchangeRecord record, PdfPageFormat paper) async {
  final document = pw.Document();
  pw.Font? arabicRegular;
  pw.Font? arabicBold;
  try {
    arabicRegular = await PdfGoogleFonts.notoNaskhArabicRegular();
    arabicBold = await PdfGoogleFonts.notoNaskhArabicBold();
  } catch (_) {
    // English labels while the Arabic fonts cannot be downloaded.
  }
  final arabic = arabicRegular != null && arabicBold != null;
  final regular = arabicRegular ?? pw.Font.helvetica();
  final bold = arabicBold ?? pw.Font.helveticaBold();
  final direction = arabic ? pw.TextDirection.rtl : pw.TextDirection.ltr;
  pw.MemoryImage? logo;
  if (FinExReceiptSettings.logoAssetPath != null) {
    try {
      final data = await rootBundle.load(FinExReceiptSettings.logoAssetPath!);
      logo = pw.MemoryImage(data.buffer.asUint8List());
    } catch (_) {}
  }

  pw.Widget text(String value, {double size = 10, bool strong = false}) =>
      pw.Text(
        value,
        textDirection: direction,
        style: pw.TextStyle(font: strong ? bold : regular, fontSize: size),
      );
  pw.Widget field(String ar, String en, String value, {double size = 10}) =>
      pw.Padding(
        padding: const pw.EdgeInsets.symmetric(vertical: 5),
        child: pw.Row(
          children: [
            pw.Expanded(child: text(arabic ? ar : en)),
            pw.SizedBox(width: 8),
            text(value, size: size, strong: true),
          ],
        ),
      );
  // Names are Arabic; without an Arabic font they would be broken glyphs.
  pw.Widget name(String ar, String en, String? value) =>
      arabic && value != null ? field(ar, en, value) : pw.SizedBox();

  String two(int value) => value.toString().padLeft(2, '0');
  final time = record.createdAt;
  document.addPage(
    pw.Page(
      pageFormat: paper,
      margin: const pw.EdgeInsets.all(16),
      build: (_) => pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.stretch,
        mainAxisSize: pw.MainAxisSize.min,
        children: [
          if (logo != null) pw.Center(child: pw.Image(logo, height: 58)),
          pw.Center(
            child: text(
              arabic ? FinExReceiptSettings.companyName : 'FinEx',
              size: 18,
              strong: true,
            ),
          ),
          pw.SizedBox(height: 8),
          pw.Center(
            child: text(
              arabic ? 'سند صرافة' : 'EXCHANGE RECEIPT',
              size: 12,
              strong: true,
            ),
          ),
          pw.Divider(),
          field('رقم العملية', 'Transaction', '${record.id}'),
          field(
            'التاريخ',
            'Date',
            '${time.year}-${two(time.month)}-${two(time.day)} '
                '${two(time.hour)}:${two(time.minute)}',
          ),
          field(
            'العملية',
            'Operation',
            '${record.isBuy ? 'BUY' : 'SELL'} ${record.base}/${record.quote}',
          ),
          field('سعر الصرف', 'Exchange rate', record.rate),
          pw.Divider(),
          field('الشركة تستلم', 'Company receives', record.received, size: 14),
          field('الشركة تدفع', 'Company pays', record.paid, size: 14),
          pw.Divider(),
          name('الزبون', 'Customer', record.customerName),
          name('الفرع', 'Branch', record.branchName),
          name('الموظف', 'Employee', record.employeeName),
        ],
      ),
    ),
  );
  return document.save();
}
