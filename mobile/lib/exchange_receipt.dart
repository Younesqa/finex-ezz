import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

import 'receipt_parts.dart';
import 'services/exchange_service.dart';
import 'services/system_settings_service.dart';

/// Asks for the paper size and prints a completed exchange.
Future<void> printExchangeReceipt(
  BuildContext context,
  ExchangeRecord record,
) async {
  final messenger = ScaffoldMessenger.of(context);
  final settings = await SystemSettingsService().forReceipt();
  if (!context.mounted) return;
  final paper = await chooseReceiptPaper(context, settings);
  if (paper == null) return;
  try {
    final pdf = await _build(record, paper, settings);
    await Printing.layoutPdf(onLayout: (_) async => pdf, format: paper);
  } catch (_) {
    messenger.showSnackBar(
      const SnackBar(content: Text('العملية منفذة، لكن تعذرت طباعة السند.')),
    );
  }
}

Future<Uint8List> _build(
  ExchangeRecord record,
  PdfPageFormat paper,
  ReceiptSettings settings,
) async {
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
          ...receiptHeader(
            settings,
            regular: regular,
            bold: bold,
            arabic: arabic,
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
          ...receiptFooter(settings, regular, arabic: arabic),
        ],
      ),
    ),
  );
  return document.save();
}
