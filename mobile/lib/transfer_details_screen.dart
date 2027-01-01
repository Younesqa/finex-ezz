import 'package:flutter/material.dart';
import 'package:pdf/pdf.dart';
import 'package:printing/printing.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'payout_reason_dialog.dart';
import 'pending_transfers_card.dart';
import 'services/payout_authorization_service.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';
import 'transfer_receipt.dart';

/// Shows a transfer as confirmed by the backend and offers the next step:
/// collecting it from the sender or paying it out.
class TransferDetailsScreen extends StatefulWidget {
  const TransferDetailsScreen({
    super.key,
    required this.transfer,
    this.qrToken,
    this.qrExpiresAt,
    this.service,
    this.authorizationService,
  });

  /// Keeps the original QR code of a transfer that was just issued.
  TransferDetailsScreen.fromOutcome(
    TransferOutcome outcome, {
    super.key,
    this.service,
    this.authorizationService,
  }) : transfer = outcome.transfer,
       qrToken = outcome.qrToken,
       qrExpiresAt = outcome.qrExpiresAt;

  final TransferView transfer;

  /// Known only when the backend has just returned the issued transfer.
  final String? qrToken;
  final DateTime? qrExpiresAt;
  final TransferService? service;
  final PayoutAuthorizationService? authorizationService;

  @override
  State<TransferDetailsScreen> createState() => _TransferDetailsScreenState();
}

class _TransferDetailsScreenState extends State<TransferDetailsScreen> {
  late final TransferService _service = widget.service ?? TransferService();
  late final PayoutAuthorizationService _authorizations =
      widget.authorizationService ?? PayoutAuthorizationService();
  late TransferView _transfer = widget.transfer;
  late int? _cashboxId = _transfer.cashboxIds.firstOrNull;

  bool _processing = false;

  /// True until the stored operations are read and none concerns this transfer.
  bool _blocked = true;
  bool _identityChecked = false;
  String? _error;
  TransferOutcome? _completed;

  /// The own branch's newest request to pay this transfer of another branch.
  PayoutAuthorization? _authorization;
  bool _authorizationLoading = false;
  String? _authorizationError;

  bool get _qrExpired =>
      widget.qrExpiresAt != null &&
      !widget.qrExpiresAt!.isAfter(DateTime.now());

  bool get _canCollect =>
      _transfer.awaitsCollection &&
      FinExSession.hasPermission('issue_transfers') &&
      FinExSession.branchId == '${_transfer.sendingBranchId}';

  /// Neither collected nor allowed to be: nothing to hand to a customer yet.
  bool get _notIssued => _transfer.awaitsApproval || _transfer.isRejected;

  bool get _canPayout =>
      _transfer.awaitsPayout && FinExSession.hasPermission('payout_transfers');

  /// Only the receiving branch pays without its manager's approval.
  bool get _needsAuthorization =>
      _canPayout &&
      _transfer.receivingBranchId != null &&
      FinExSession.branchId != '${_transfer.receivingBranchId}';

  @override
  void initState() {
    super.initState();
    if (_needsAuthorization) _loadAuthorization();
  }

  void _settled(TransferOutcome outcome) {
    setState(() {
      _transfer = outcome.transfer;
      _completed = outcome;
      _error = null;
    });
    if (_needsAuthorization) _loadAuthorization();
  }

  /// With [refresh] the transfer itself is read again, too.
  Future<void> _loadAuthorization({bool refresh = false}) async {
    if (_authorizationLoading) return;
    setState(() {
      _authorizationLoading = true;
      _authorizationError = null;
      if (refresh) _error = null;
    });
    try {
      if (refresh) {
        final transfer = await _service.findByReference(_transfer.reference);
        if (!mounted) return;
        _transfer = transfer;
        _cashboxId = transfer.cashboxIds.contains(_cashboxId)
            ? _cashboxId
            : transfer.cashboxIds.firstOrNull;
      }
      if (_needsAuthorization) {
        final latest = await _authorizations.latestFor(_transfer);
        if (!mounted) return;
        _authorization = latest;
      }
    } on TransferException catch (error) {
      _authorizationError = error.message;
    } on PayoutAuthorizationException catch (error) {
      _authorizationError = error.message;
    } finally {
      if (mounted) setState(() => _authorizationLoading = false);
    }
  }

  /// Reads the transfer again: the manager may have decided.
  Future<void> _refreshApproval() async {
    setState(() {
      _processing = true;
      _error = null;
    });
    try {
      final transfer = await _service.findByReference(_transfer.reference);
      if (!mounted) return;
      _transfer = transfer;
      _cashboxId = transfer.cashboxIds.firstOrNull;
    } on TransferException catch (error) {
      _error = error.message;
    } finally {
      if (mounted) setState(() => _processing = false);
    }
  }

  Widget _awaitsApproval() => Card(
    key: const ValueKey('awaits-approval'),
    color: context.colors.notice,
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'أُرسل طلب الموافقة إلى مدير الفرع بسبب قيمة الحوالة. '
            'لا تستلم المبلغ من المرسل قبل الموافقة.',
            textAlign: TextAlign.right,
          ),
          TextButton.icon(
            onPressed: _processing ? null : _refreshApproval,
            icon: const Icon(Icons.refresh),
            label: const Text('تحديث الحالة'),
          ),
        ],
      ),
    ),
  );

  Future<void> _requestAuthorization() async {
    final reason = await askPayoutReason(
      context,
      title: 'طلب موافقة على الصرف',
      message:
          'يُرسل الطلب إلى مدير فرع ${_transfer.receivingBranchName ?? 'الاستلام'}. '
          'لا تُصرف الحوالة في فرعك قبل موافقته.',
      confirmLabel: 'إرسال الطلب',
    );
    if (reason == null || !mounted || _authorizationLoading) return;
    setState(() {
      _authorizationLoading = true;
      _error = null;
    });
    String? failure;
    try {
      final created = await _authorizations.request(
        _transfer.reference,
        reason,
      );
      _authorization = created;
    } on PayoutAuthorizationException catch (error) {
      failure = error.message;
    }
    if (!mounted) return;
    setState(() {
      _authorizationLoading = false;
      _error = failure;
    });
    // The request may exist although its answer was lost, or be a colleague's.
    if (failure != null) await _loadAuthorization();
  }

  Future<bool> _confirm(String title, String question) async =>
      await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text(title, textAlign: TextAlign.right),
          content: Text(question, textAlign: TextAlign.right),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('إلغاء'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.gold,
                foregroundColor: AppColors.onGold,
              ),
              child: const Text('تأكيد'),
            ),
          ],
        ),
      ) ??
      false;

  Future<void> _run(TransferOperationType type) async {
    final cashboxId = _cashboxId;
    if (_processing || _blocked || cashboxId == null) return;
    setState(() {
      _processing = true;
      _error = null;
    });
    try {
      final collecting = type == TransferOperationType.collect;
      final otherBranch =
          _transfer.receivingBranchName != null &&
          FinExSession.branchId != '${_transfer.receivingBranchId}';
      final confirmed = collecting
          ? await _confirm(
              'تأكيد التحصيل',
              'هل استلمت ${_transfer.total} ${_transfer.currencyCode} '
                  'من ${_transfer.senderName ?? 'المرسل'}؟',
            )
          : await _confirm(
              'تأكيد صرف الحوالة',
              'هل تريد تسليم ${_transfer.amount} ${_transfer.currencyCode} '
                  'إلى ${_transfer.beneficiaryName ?? 'المستفيد'}؟'
                  '${otherBranch ? '\n\nتنبيه: فرع الاستلام المحدد هو ${_transfer.receivingBranchName}.' : ''}',
            );
      if (!confirmed || !mounted) return;
      final outcome = collecting
          ? await _service.collect(_transfer, cashboxId)
          : await _service.payout(_transfer, cashboxId);
      if (mounted) _settled(outcome);
    } on TransferException catch (error) {
      if (mounted) {
        setState(() => _error = error.message);
        // The approval may have ended meanwhile.
        if (_needsAuthorization) await _loadAuthorization();
      }
    } finally {
      if (mounted) setState(() => _processing = false);
    }
  }

  Future<void> _print() async {
    final paper = await showDialog<PdfPageFormat>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('اختيار ورقة الطباعة'),
        content: const Text('اختر A4 أو إيصال 80mm حسب الطابعة المتصلة.'),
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
              PdfPageFormat(80 * PdfPageFormat.mm, 240 * PdfPageFormat.mm),
            ),
            child: const Text('80mm'),
          ),
        ],
      ),
    );
    if (paper == null || !mounted) return;
    try {
      await Printing.layoutPdf(
        onLayout: (format) => createTransferPdf(
          _transfer,
          _qrExpired ? null : widget.qrToken,
          format,
        ),
        format: paper,
        name: 'FinEx_${_transfer.reference}',
      );
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('تعذر فتح الطباعة.')));
    }
  }

  Widget _line(String title, String value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 6),
    child: Row(
      children: [
        Expanded(
          child: Text(
            value,
            textAlign: TextAlign.left,
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
        ),
        const SizedBox(width: 12),
        Text(title, style: TextStyle(color: context.colors.muted)),
      ],
    ),
  );

  String _time(DateTime value) {
    String two(int number) => number.toString().padLeft(2, '0');
    return '${value.year}-${two(value.month)}-${two(value.day)} '
        '${two(value.hour)}:${two(value.minute)}';
  }

  Widget _qr() {
    if (_qrExpired) {
      return const Text(
        'انتهت صلاحية رمز QR. يُصرف باستخدام رقم الحوالة.',
        textAlign: TextAlign.center,
      );
    }
    return Column(
      children: [
        QrImageView(
          key: const ValueKey('transfer-qr'),
          data: widget.qrToken!,
          size: 170,
          backgroundColor: Colors.white,
        ),
        if (widget.qrExpiresAt != null)
          Text(
            'الرمز صالح حتى ${_time(widget.qrExpiresAt!)}',
            style: TextStyle(fontSize: 12, color: context.colors.muted),
          ),
      ],
    );
  }

  Widget _payoutElsewhere() {
    final request = _authorization;
    final branch = _transfer.receivingBranchName ?? '-';
    final known = !_authorizationLoading && _authorizationError == null;
    final approved = known && request != null && request.isApproved;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Card(
          key: const ValueKey('payout-authorization'),
          color: context.colors.notice,
          margin: const EdgeInsets.only(bottom: 12),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'فرع الاستلام هو $branch. الصرف في فرعك يحتاج موافقة مديره.',
                  textAlign: TextAlign.right,
                ),
                const SizedBox(height: 8),
                if (_authorizationLoading)
                  const Center(child: CircularProgressIndicator())
                else if (_authorizationError != null)
                  Text(
                    _authorizationError!,
                    textAlign: TextAlign.center,
                    style: TextStyle(color: context.colors.danger),
                  )
                else if (request != null) ...[
                  Text(
                    'الطلب #${request.id}: ${request.statusLabel}',
                    textAlign: TextAlign.right,
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  if (request.decisionReason != null)
                    Text(
                      'سبب القرار: ${request.decisionReason}',
                      textAlign: TextAlign.right,
                    ),
                  if (request.expiresAt != null)
                    Text(
                      'صلاحية الموافقة: '
                      '${formatHebronDateTime(request.expiresAt!)}',
                      textAlign: TextAlign.right,
                    ),
                ],
                TextButton.icon(
                  onPressed: _authorizationLoading || _processing
                      ? null
                      : () => _loadAuthorization(refresh: true),
                  icon: const Icon(Icons.refresh),
                  label: const Text('تحديث الحالة'),
                ),
                if (known && !approved && request?.isPending != true)
                  FilledButton(
                    key: const ValueKey('request-authorization'),
                    onPressed: _processing || _blocked
                        ? null
                        : _requestAuthorization,
                    child: const Text('طلب موافقة على الصرف'),
                  ),
              ],
            ),
          ),
        ),
        if (approved) _action(TransferOperationType.payout),
      ],
    );
  }

  Widget _action(TransferOperationType type) {
    if (_cashboxId == null) {
      return Text(
        'لا يوجد لديك صندوق نشط بعملة ${_transfer.currencyCode}.',
        textAlign: TextAlign.center,
        style: TextStyle(color: context.colors.danger),
      );
    }
    final payout = type == TransferOperationType.payout;
    final last4 = _transfer.beneficiaryDocumentLast4;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_transfer.cashboxIds.length > 1)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: DropdownButtonFormField<int>(
              initialValue: _cashboxId,
              decoration: const InputDecoration(
                labelText: 'الصندوق',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final id in _transfer.cashboxIds)
                  DropdownMenuItem(value: id, child: Text('صندوق رقم $id')),
              ],
              onChanged: _processing || _blocked
                  ? null
                  : (value) => setState(() => _cashboxId = value),
            ),
          ),
        if (payout)
          CheckboxListTile(
            key: const ValueKey('identity-checked'),
            value: _identityChecked,
            contentPadding: EdgeInsets.zero,
            title: Text(
              last4 == null
                  ? 'تحققت من وثيقة المستفيد وطابقت اسمه'
                  : 'تحققت من وثيقة المستفيد (تنتهي بـ $last4) وطابقت اسمه',
              textAlign: TextAlign.right,
            ),
            onChanged: _processing
                ? null
                : (value) => setState(() => _identityChecked = value == true),
          ),
        SizedBox(
          height: 52,
          child: ElevatedButton(
            key: ValueKey(payout ? 'payout-button' : 'collect-button'),
            onPressed: _processing || _blocked || (payout && !_identityChecked)
                ? null
                : () => _run(type),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.gold,
              foregroundColor: AppColors.onGold,
            ),
            child: _processing
                ? const SizedBox(
                    width: 22,
                    height: 22,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : Text(
                    payout
                        ? 'صرف ${_transfer.amount} ${_transfer.currencyCode}'
                        : 'تحصيل ${_transfer.total} ${_transfer.currencyCode}',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final completed = _completed;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text(
          'تفاصيل الحوالة',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            tooltip: 'طباعة',
            onPressed: _notIssued ? null : _print,
            icon: const Icon(Icons.print_outlined),
          ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            PendingTransfersCard(
              service: _service,
              filter: (operation) =>
                  operation.type != TransferOperationType.create &&
                  operation.reference == '${_transfer.transactionId}',
              onSettled: _settled,
              onChanged: (operations) => setState(
                () => _blocked = operations == null || operations.isNotEmpty,
              ),
            ),
            if (completed != null)
              Card(
                color: context.colors.successSurface,
                margin: const EdgeInsets.only(bottom: 16),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Text(
                    '${completed.type == TransferOperationType.payout ? 'أكد الخادم صرف الحوالة.' : 'أكد الخادم تحصيل الحوالة.'}\n'
                    'رقم القيد: ${completed.journalEntryId}',
                    textAlign: TextAlign.right,
                    style: TextStyle(
                      color: context.colors.brandGreen,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ),
            Card(
              color: context.colors.surface,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    Text(
                      'رقم الحوالة',
                      style: TextStyle(color: context.colors.muted),
                    ),
                    SelectableText(
                      _transfer.reference,
                      textAlign: TextAlign.center,
                      textDirection: TextDirection.ltr,
                      style: const TextStyle(fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    Chip(label: Text(_transfer.statusLabel)),
                    if (widget.qrToken != null &&
                        !_transfer.isPaid &&
                        !_notIssued)
                      _qr(),
                    const SizedBox(height: 10),
                    _line('المرسل', _transfer.senderName ?? '-'),
                    _line('الفرع المرسل', _transfer.sendingBranchName),
                    _line('المستفيد', _transfer.beneficiaryName ?? '-'),
                    _line('هاتف المستفيد', _transfer.beneficiaryPhone ?? '-'),
                    _line('مدينة المستفيد', _transfer.beneficiaryCity ?? '-'),
                    _line('فرع الاستلام', _transfer.receivingBranchName ?? '-'),
                    _line(
                      'المبلغ',
                      '${_transfer.amount} ${_transfer.currencyCode}',
                    ),
                    _line(
                      'العمولة',
                      '${_transfer.fee} ${_transfer.currencyCode}',
                    ),
                    _line(
                      'الإجمالي',
                      '${_transfer.total} ${_transfer.currencyCode}',
                    ),
                    _line('تاريخ الإصدار', _time(_transfer.createdAt)),
                    if (_transfer.paidAt != null)
                      _line('تاريخ الصرف', _time(_transfer.paidAt!)),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 14),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
              ),
            if (_transfer.awaitsApproval)
              _awaitsApproval()
            else if (_canCollect)
              _action(TransferOperationType.collect)
            else if (_needsAuthorization)
              _payoutElsewhere()
            else if (_canPayout)
              _action(TransferOperationType.payout),
          ],
        ),
      ),
    );
  }
}
