import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/pending_operation_store.dart';

/// A payment whose result this device does not know. Null [operation]: the
/// stored ones cannot be read, so nothing may be sent.
class UnconfirmedPaymentCard extends StatelessWidget {
  const UnconfirmedPaymentCard({
    super.key,
    required this.operation,
    required this.onRetry,
    required this.onDismiss,
  });

  final PendingOperation? operation;
  final void Function(PendingOperation operation)? onRetry;
  final void Function(PendingOperation operation) onDismiss;

  @override
  Widget build(BuildContext context) {
    final operation = this.operation, onRetry = this.onRetry;
    return Card(
      color: context.colors.notice,
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (operation == null)
              const Text(
                'تعذرت قراءة العمليات المعلّقة من التخزين الآمن. '
                'لا يمكن الدفع قبل حل المشكلة.',
              )
            else ...[
              Text(
                operation.keyRefused
                    ? 'عملية رفض الخادم مفتاحها'
                    : 'عملية غير مؤكدة النتيجة',
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              Text(operation.summary),
              const SizedBox(height: 8),
              if (operation.keyRefused)
                OutlinedButton(
                  onPressed: () => onDismiss(operation),
                  child: const Text('راجعت قائمة السندات، أغلق العملية'),
                )
              else
                ElevatedButton.icon(
                  onPressed: onRetry == null ? null : () => onRetry(operation),
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة (لا تكرر الدفع)'),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
