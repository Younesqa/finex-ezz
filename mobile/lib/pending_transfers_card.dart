import 'dart:async';

import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/transfer_service.dart';

/// Lists operations whose result is unknown and retries them with their own key.
class PendingTransfersCard extends StatefulWidget {
  const PendingTransfersCard({
    super.key,
    required this.service,
    required this.filter,
    required this.onSettled,
    this.onChanged,
  });

  final TransferService service;
  final bool Function(PendingOperation operation) filter;

  /// Called with the result once the backend confirms an operation.
  final void Function(TransferOutcome outcome) onSettled;

  /// Reports the listed operations, or null when they could not be read.
  final void Function(List<PendingOperation>? operations)? onChanged;

  @override
  State<PendingTransfersCard> createState() => _PendingTransfersCardState();
}

class _PendingTransfersCardState extends State<PendingTransfersCard> {
  List<PendingOperation> _operations = [];
  bool _unreadable = false;
  bool _busy = false;
  String? _message;

  @override
  void initState() {
    super.initState();
    PendingOperationStore.revision.addListener(_reload);
    _reload();
  }

  @override
  void dispose() {
    PendingOperationStore.revision.removeListener(_reload);
    super.dispose();
  }

  Future<void> _reload() async {
    List<PendingOperation>? operations;
    try {
      operations = (await widget.service.pending())
          .where(widget.filter)
          .toList();
    } catch (_) {
      operations = null;
    }
    if (!mounted) return;
    setState(() {
      _unreadable = operations == null;
      _operations = operations ?? [];
    });
    widget.onChanged?.call(operations);
  }

  Future<void> _retry(PendingOperation operation) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final outcome = await widget.service.retry(operation);
      if (mounted) widget.onSettled(outcome);
    } on TransferException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _dismiss(PendingOperation operation) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('إغلاق العملية', textAlign: TextAlign.right),
        content: const Text(
          'أغلقها فقط بعد مراجعة أرشيف الحوالات والتأكد من نتيجتها. '
          'إن كررت العملية وهي منفذة فسيتكرر أثرها المالي.',
          textAlign: TextAlign.right,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('راجعتها، أغلق العملية'),
          ),
        ],
      ),
    );
    if (confirmed == true) await widget.service.dismissRefused(operation);
  }

  @override
  Widget build(BuildContext context) {
    if (!_unreadable && _operations.isEmpty && _message == null) {
      return const SizedBox.shrink();
    }
    return Card(
      color: context.colors.notice,
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_unreadable)
              const Text(
                'تعذرت قراءة العمليات المعلّقة من التخزين الآمن. '
                'لا يمكن تنفيذ عمليات مالية قبل حل المشكلة.',
                textAlign: TextAlign.right,
              ),
            for (final operation in _operations) ...[
              Text(
                operation.keyRefused
                    ? 'عملية رفض الخادم مفتاحها'
                    : 'عملية غير مؤكدة النتيجة',
                textAlign: TextAlign.right,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 4),
              Text(operation.summary, textAlign: TextAlign.right),
              const SizedBox(height: 4),
              Text(
                operation.keyRefused ? 'راجع أرشيف الحوالات لمعرفة نتيجتها.' : 'إعادة المحاولة آمنة: تستخدم المفتاح نفسه ولا تكرر العملية.',
                textAlign: TextAlign.right,
                style: TextStyle(fontSize: 12, color: context.colors.muted),
              ),
              const SizedBox(height: 8),
              if (operation.keyRefused)
                OutlinedButton(
                  onPressed: () => _dismiss(operation),
                  child: const Text('إغلاق بعد المراجعة'),
                )
              else
                ElevatedButton.icon(
                  key: ValueKey('retry-${operation.key}'),
                  onPressed: _busy ? null : () => _retry(operation),
                  icon: _busy
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.refresh),
                  label: Text(_busy ? 'جارٍ التحقق...' : 'إعادة المحاولة'),
                ),
              const SizedBox(height: 8),
            ],
            if (_message != null)
              Text(
                _message!,
                textAlign: TextAlign.right,
                style: TextStyle(color: context.colors.danger),
              ),
          ],
        ),
      ),
    );
  }
}
