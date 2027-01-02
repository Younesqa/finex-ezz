import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/transfer_service.dart';
import 'session_context.dart';
import 'transfer_store.dart';

/// How many transfers the signed-in user issued today; for a manager, the whole
/// branch. The server counts them, so that signing out changes nothing.
class TodayTransfersCard extends StatefulWidget {
  const TodayTransfersCard({super.key, this.service});

  final TransferService? service;

  @override
  State<TodayTransfersCard> createState() => _TodayTransfersCardState();
}

class _TodayTransfersCardState extends State<TodayTransfersCard> {
  late final TransferService _service = widget.service ?? TransferService();
  late final AppLifecycleListener _lifecycle;

  /// Null until the server answered, and after a failure.
  int? _count;
  bool _failed = false, _onTop = false;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    issuedTransfers.addListener(_onIssued);
    // A new day may have begun meanwhile.
    _lifecycle = AppLifecycleListener(onResume: _load);
  }

  /// Also runs when another screen covers this one or is closed again.
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final onTop = ModalRoute.isCurrentOf(context) ?? true;
    if (onTop && !_onTop) _load();
    _onTop = onTop;
  }

  @override
  void dispose() {
    issuedTransfers.removeListener(_onIssued);
    _lifecycle.dispose();
    super.dispose();
  }

  void _onIssued() {
    // It is emptied when the user signs out.
    if (issuedTransfers.value.isNotEmpty) _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    int? count;
    try {
      count = await _service.issuedToday();
    } catch (_) {
      // No count is shown rather than an old one.
    }
    if (!mounted || request != _request) return;
    setState(() {
      _count = count;
      _failed = count == null;
    });
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Material(
        color: context.colors.blueFill,
        borderRadius: BorderRadius.circular(12),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: _load,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 17),
            child: Row(
              children: [
                Text(
                  _count?.toString() ?? (_failed ? '—' : '…'),
                  key: const ValueKey('today-transfers'),
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 30,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const Expanded(
                  child: Text(
                    'إجمالي الحوالات اليوم',
                    textAlign: TextAlign.right,
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 17,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                const Icon(Icons.swap_horiz, color: Colors.white),
              ],
            ),
          ),
        ),
      ),
      const SizedBox(height: 8),
      Text(
        _failed
            ? 'تعذر تحميل العدد. اضغط لإعادة المحاولة.'
            : FinExSession.isManager
            ? 'حوالات كل موظفي فرعك اليوم، من دون المرفوضة والملغاة.'
            : 'الحوالات التي أصدرتها اليوم، من دون المرفوضة والملغاة.',
        textAlign: TextAlign.right,
        style: TextStyle(fontSize: 11, color: context.colors.muted),
      ),
    ],
  );
}
