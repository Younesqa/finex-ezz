import 'package:flutter/services.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

import 'receipt_parts.dart';
import 'services/system_settings_service.dart' show ReceiptSettings;
import 'services/transfer_service.dart';

/// Builds the printable receipt of a transfer that the backend confirmed.
Future<Uint8List> createTransferPdf(
  TransferView transfer,
  String? qrToken,
  PdfPageFormat format, [
  ReceiptSettings settings = const ReceiptSettings(),
]) async {
  final doc = pw.Document();
  final arabic = await PdfGoogleFonts.notoNaskhArabicRegular();
  final arabicBold = await PdfGoogleFonts.notoNaskhArabicBold();

  pw.Widget item(String title, String value, {bool strong = false}) =>
      pw.Padding(
        padding: const pw.EdgeInsets.symmetric(vertical: 5),
        child: pw.Row(
          mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
          children: [
            pw.Expanded(
              child: pw.Text(
                value,
                textDirection: pw.TextDirection.rtl,
                style: pw.TextStyle(
                  font: strong ? arabicBold : arabic,
                  fontSize: strong ? 12 : 10,
                ),
              ),
            ),
            pw.SizedBox(width: 10),
            pw.Text(
              title,
              textDirection: pw.TextDirection.rtl,
              style: pw.TextStyle(font: arabicBold, fontSize: 10),
            ),
          ],
        ),
      );

  doc.addPage(
    pw.Page(
      pageFormat: format,
      margin: const pw.EdgeInsets.all(16),
      build: (_) => pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.stretch,
        mainAxisSize: pw.MainAxisSize.min,
        children: [
          ...receiptHeader(settings, regular: arabic, bold: arabicBold),
          pw.Center(
            child: pw.Text(
              'سند حوالة داخلية',
              textDirection: pw.TextDirection.rtl,
              style: pw.TextStyle(font: arabicBold, fontSize: 13),
            ),
          ),
          pw.SizedBox(height: 10),
          pw.Row(
            mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
            children: [
              pw.Expanded(
                child: pw.Column(
                  crossAxisAlignment: pw.CrossAxisAlignment.start,
                  children: [
                    pw.Text(
                      'رقم الحوالة',
                      style: pw.TextStyle(font: arabicBold, fontSize: 10),
                      textDirection: pw.TextDirection.rtl,
                    ),
                    pw.Text(
                      transfer.reference,
                      style: pw.TextStyle(
                        font: pw.Font.helveticaBold(),
                        fontSize: 9,
                      ),
                    ),
                  ],
                ),
              ),
              if (qrToken != null)
                pw.BarcodeWidget(
                  barcode: pw.Barcode.qrCode(),
                  data: qrToken,
                  width: 75,
                  height: 75,
                ),
            ],
          ),
          pw.Divider(),
          item('الحالة', transfer.statusLabel),
          item('المرسل', transfer.senderName ?? '-'),
          item('الفرع المرسل', transfer.sendingBranchName),
          item('المستفيد', transfer.beneficiaryName ?? '-'),
          item('هاتف المستفيد', transfer.beneficiaryPhone ?? '-'),
          item('مدينة المستفيد', transfer.beneficiaryCity ?? '-'),
          item('فرع الاستلام', transfer.receivingBranchName ?? '-'),
          item('المبلغ', '${transfer.amount} ${transfer.currencyCode}'),
          item('العمولة', '${transfer.fee} ${transfer.currencyCode}'),
          pw.Divider(),
          item(
            'الإجمالي',
            '${transfer.total} ${transfer.currencyCode}',
            strong: true,
          ),
          ...receiptFooter(settings, arabic),
        ],
      ),
    ),
  );
  return doc.save();
}
