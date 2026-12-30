import 'package:flutter/material.dart';

/// Asks for the reason of a payout request or decision. Null means cancelled;
/// an empty text is possible only when the reason is not [required].
Future<String?> askPayoutReason(
  BuildContext context, {
  required String title,
  required String message,
  required String confirmLabel,
  bool required = true,
}) => showDialog<String>(
  context: context,
  builder: (_) => _ReasonDialog(title, message, confirmLabel, required),
);

class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog(
    this.title,
    this.message,
    this.confirmLabel,
    this.required,
  );

  final String title, message, confirmLabel;
  final bool required;

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final _reason = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  void _confirm() {
    final reason = _reason.text.trim();
    // The backend's limits, counted as it counts.
    final length = reason.runes.length;
    if (length > 500 || length < 5 && (widget.required || length > 0)) {
      setState(() => _error = 'اكتب سبباً من 5 إلى 500 حرف');
      return;
    }
    Navigator.pop(context, reason);
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: AlertDialog(
      title: Text(widget.title),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(widget.message),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('payout-reason'),
              controller: _reason,
              maxLength: 500,
              maxLines: 3,
              minLines: 1,
              decoration: InputDecoration(
                labelText: widget.required ? 'السبب' : 'السبب (اختياري)',
                errorText: _error,
                border: const OutlineInputBorder(),
              ),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('رجوع'),
        ),
        FilledButton(
          key: const ValueKey('payout-reason-confirm'),
          onPressed: _confirm,
          child: Text(widget.confirmLabel),
        ),
      ],
    ),
  );
}
