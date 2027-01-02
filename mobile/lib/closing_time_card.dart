import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/attendance_service.dart';

/// Where a manager sets when the working day of the branch ends. Sessions that
/// are still open then end by themselves.
class ClosingTimeCard extends StatefulWidget {
  const ClosingTimeCard({super.key, this.service, this.onChanged});

  final AttendanceService? service;
  final VoidCallback? onChanged;

  @override
  State<ClosingTimeCard> createState() => _ClosingTimeCardState();
}

class _ClosingTimeCardState extends State<ClosingTimeCard> {
  late final AttendanceService _service = widget.service ?? AttendanceService();
  String? _closesAt;
  String? _error;
  bool _busy = true;

  @override
  void initState() {
    super.initState();
    _run(_service.getClosingTime);
  }

  /// Returns whether the server answered.
  Future<bool> _run(Future<String?> Function() request) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    String? closesAt = _closesAt, error;
    try {
      closesAt = await request();
    } on AttendanceException catch (failure) {
      error = failure.message;
    }
    if (!mounted) return false;
    setState(() {
      _busy = false;
      _closesAt = closesAt;
      _error = error;
    });
    return error == null;
  }

  Future<void> _save(String? closesAt) async {
    if (await _run(() => _service.setClosingTime(closesAt))) {
      widget.onChanged?.call();
    }
  }

  Future<void> _choose() async {
    final now = _closesAt?.split(':').map(int.parse).toList() ?? [16, 0];
    final time = await showTimePicker(
      context: context,
      helpText: 'ساعة الإغلاق',
      initialTime: TimeOfDay(hour: now[0], minute: now[1]),
    );
    if (time == null || !mounted) return;
    String two(int value) => value.toString().padLeft(2, '0');
    await _save('${two(time.hour)}:${two(time.minute)}');
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors, closesAt = _closesAt;
    return Card(
      color: colors.surface,
      child: ListTile(
        leading: Icon(Icons.timer_off_outlined, color: colors.ink),
        title: Text(
          _busy || (_error != null && closesAt == null)
              ? 'ساعة الإغلاق'
              : 'ساعة الإغلاق: ${closesAt ?? 'غير محددة'}',
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        subtitle: Text(
          _error ??
              (closesAt == null
                  ? 'حدّدها ليتوقف احتساب ساعات الدوام المفتوح عندها تلقائياً.'
                  : 'يتوقف عندها احتساب ساعات من لم يسجّل انصرافه.'),
          style: TextStyle(color: _error == null ? colors.muted : colors.danger),
        ),
        trailing: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (closesAt != null)
              IconButton(
                tooltip: 'إلغاء ساعة الإغلاق',
                onPressed: _busy ? null : () => _save(null),
                icon: const Icon(Icons.close),
              ),
            IconButton(
              tooltip: 'تحديد ساعة الإغلاق',
              onPressed: _busy ? null : _choose,
              icon: const Icon(Icons.edit_outlined),
            ),
          ],
        ),
      ),
    );
  }
}
