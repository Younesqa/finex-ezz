import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show MaxLengthEnforcement;

import 'app_theme.dart';
import 'attendance_display_devices_screen.dart';
import 'hebron_time.dart';
import 'closing_time_card.dart';
import 'services/attendance_service.dart';
import 'session_context.dart';

/// The branch manager's view of attendance, and the approval of its hours.
///
/// The server decides the branch from the session; nothing here selects one.
class AttendanceScreen extends StatefulWidget {
  const AttendanceScreen({super.key, this.attendanceService});

  final AttendanceService? attendanceService;

  @override
  State<AttendanceScreen> createState() => _AttendanceScreenState();
}

class _AttendanceScreenState extends State<AttendanceScreen> {
  static const _pollInterval = Duration(seconds: 15);

  late final AttendanceService _service =
      widget.attendanceService ?? AttendanceService();

  /// The chosen period; null follows the current month up to today.
  DateTimeRange? _period;

  /// Null until the period was read.
  List<AttendanceRecord>? _records;
  ({int id, String name})? _employee;
  String? _error;
  bool _loading = false;
  final Set<int> _approving = {};

  /// The request in progress. There is never a second one beside it.
  Future<void>? _running;

  /// The answer in progress is outdated; ask once more before showing it.
  bool _outdated = false;

  /// No automatic requests after the server refused access.
  bool _accessLost = false;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    if (FinExSession.isManager) _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  DateTime get _from {
    final today = hebronToday();
    return _period?.start ?? DateTime(today.year, today.month);
  }

  DateTime get _to => _period?.end ?? hebronToday();

  /// Joins the request in progress. With [fresh] its answer is not enough,
  /// because the period or a record changed since it was sent.
  Future<void> _load({bool quiet = false, bool fresh = false}) {
    if (!quiet) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    if (_running != null && fresh) _outdated = true;
    return _running ??= _request();
  }

  Future<void> _request() async {
    _poll?.cancel();
    List<AttendanceRecord>? records;
    AttendanceException? failure;
    do {
      _outdated = false;
      failure = null;
      try {
        records = await _service.getAttendance(from: _from, to: _to);
      } on AttendanceException catch (error) {
        failure = error;
      }
      if (!mounted) return;
    } while (_outdated);
    _running = null;
    setState(() {
      _loading = false;
      _error = failure?.message;
      _accessLost =
          failure?.kind == AttendanceErrorKind.session ||
          failure?.kind == AttendanceErrorKind.forbidden;
      if (failure == null) {
        _records = records;
      } else if (_accessLost) {
        _records = null;
      }
    });
    _schedulePoll();
  }

  /// Counts from the last answer. A list of several pages waits longer, so that
  /// the number of requests does not grow with it.
  void _schedulePoll() {
    _poll?.cancel();
    if (_accessLost) return;
    final pages = (_records?.length ?? 0) ~/ AttendanceService.pageSize + 1;
    _poll = Timer(_pollInterval * pages, () {
      if (_running != null || _accessLost) return;
      if (_visible && _approving.isEmpty) {
        _load(quiet: true);
      } else {
        _schedulePoll();
      }
    });
  }

  /// Not behind another screen or dialog, and the app is in the foreground.
  bool get _visible {
    final app = WidgetsBinding.instance.lifecycleState;
    return (ModalRoute.of(context)?.isCurrent ?? true) &&
        (app == null || app == AppLifecycleState.resumed);
  }

  Future<void> _pickPeriod() async {
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2020),
      lastDate: hebronToday(),
      initialDateRange: DateTimeRange(start: _from, end: _to),
    );
    if (picked == null || !mounted) return;
    setState(() {
      _period = picked;
      _records = null;
    });
    await _load(fresh: true);
  }

  /// Approves the hours of [record], or changes them if they are approved.
  Future<void> _approve(AttendanceRecord record) async {
    final answer = await showDialog<_Approval>(
      context: context,
      builder: (_) => _ApprovalDialog(record: record),
    );
    if (answer == null || !mounted) return;
    final (:hours, :reason) = answer;

    setState(() => _approving.add(record.id));
    AttendanceException? failure;
    try {
      final approved = reason == null
          ? await _service.approve(record.id, hours)
          : await _service.changeApproval(
              record.id,
              hours,
              reason: reason,
              seenApprovedAt: record.approvedAt!,
            );
      if (!mounted) return;
      setState(() {
        _records = [
          for (final item in _records ?? const <AttendanceRecord>[])
            item.id == approved.id ? approved : item,
        ];
      });
    } on AttendanceException catch (error) {
      failure = error;
    }
    if (!mounted) return;
    if (failure?.kind == AttendanceErrorKind.session) {
      setState(() {
        _approving.remove(record.id);
        _records = null;
        _accessLost = true;
        _error = failure!.message;
      });
      return;
    }

    // Whatever the answer was, the server knows the current state.
    await _load(quiet: true, fresh: true);
    if (!mounted) return;
    setState(() => _approving.remove(record.id));
    if (failure == null) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          SnackBar(
            content: Text(
              reason == null
                  ? 'تم اعتماد ساعات ${record.employeeName}.'
                  : 'تم تعديل ساعات ${record.employeeName} المعتمدة.',
            ),
          ),
        );
    } else {
      await _showFailure(failure, change: reason != null);
    }
  }

  Future<void> _showFailure(
    AttendanceException failure, {
    required bool change,
  }) {
    final unconfirmed = failure.kind == AttendanceErrorKind.unconfirmed;
    final hint = unconfirmed
        ? 'ربما وصل ${change ? 'التعديل' : 'الاعتماد'} إلى الخادم. '
              'راجع حالة السجل قبل إعادة المحاولة.'
        : null;
    return showDialog<void>(
      context: context,
      builder: (context) => Directionality(
        textDirection: TextDirection.rtl,
        child: AlertDialog(
          title: Text(switch ((unconfirmed, change)) {
            (true, false) => 'لم تتأكد نتيجة الاعتماد',
            (true, true) => 'لم تتأكد نتيجة التعديل',
            (false, false) => 'لم يتم اعتماد الساعات',
            (false, true) => 'لم يتم تعديل الساعات',
          }),
          content: Text([failure.message, ?hint].join('\n')),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('حسناً'),
            ),
          ],
        ),
      ),
    );
  }

  void _openDisplayDevices() {
    Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) =>
            AttendanceDisplayDevicesScreen(attendanceService: _service),
      ),
    );
  }

  Widget _recordCard(AttendanceRecord record) {
    final (label, explanation, color, icon) = switch (record.status) {
      AttendanceSessionStatus.open => (
        'حاضر الآن',
        'سجّل الموظف دخوله ولم يسجّل انصرافه بعد.',
        context.colors.success,
        Icons.login,
      ),
      AttendanceSessionStatus.closed => (
        'مكتمل',
        'سجّل الموظف دخوله وانصرافه.',
        context.colors.neutral,
        Icons.task_alt,
      ),
      AttendanceSessionStatus.needsReview => (
        'يحتاج مراجعة',
        'مرّت أكثر من 16 ساعة دون تسجيل الانصراف. لا يُعد الموظف حاضراً، '
            'ولا يمكن اعتماد الساعات قبل مراجعة المدير لوقت الانصراف. '
            'هذه المراجعة غير متاحة في التطبيق حالياً.',
        context.colors.warning,
        Icons.warning_amber_rounded,
      ),
    };
    final closed = record.status == AttendanceSessionStatus.closed;
    final checkedOutAt = record.checkedOutAt;
    final approvedAt = record.approvedAt;
    final payable = record.payableIls;
    return Card(
      key: ValueKey('attendance-${record.id}'),
      color: record.status == AttendanceSessionStatus.needsReview
          ? context.colors.notice
          : null,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${record.employeeNumber} — ${record.employeeName}',
              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              children: [
                _chip(label, color, icon),
                if (closed)
                  record.isApproved
                      ? _chip('معتمد', context.colors.success, Icons.verified_outlined)
                      : _chip(
                          'بانتظار الاعتماد',
                          context.colors.warning,
                          Icons.hourglass_empty,
                        ),
              ],
            ),
            const SizedBox(height: 6),
            Text(explanation, style: TextStyle(color: context.colors.muted)),
            const SizedBox(height: 6),
            Text('الدخول: ${formatHebronDateTime(record.checkedInAt)}'),
            Text(
              'الانصراف: '
              '${checkedOutAt == null ? 'لم يُسجَّل' : formatHebronDateTime(checkedOutAt)}',
            ),
            if (closed) ...[
              Text('الساعات الفعلية: ${record.actualHours ?? 'غير متوفرة'}'),
              if (record.isApproved)
                Text('الساعات المعتمدة: ${record.approvedHours ?? '—'}'),
              if (record.isApproved && approvedAt != null)
                Text('وقت الاعتماد: ${formatHebronDateTime(approvedAt)}'),
              Text(
                'أجر الساعة: '
                '${record.hasWage ? '${record.hourlyWageIls} ILS' : 'غير محدد'}',
              ),
              Text(
                payable != null
                    ? 'المبلغ المستحق: $payable ILS'
                    : record.isApproved
                    ? 'المبلغ المستحق: غير محدد'
                    : 'يحسب الخادم المبلغ المستحق عند الاعتماد.',
              ),
            ],
            if (_canApprove(record) || _canChange(record))
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: _approving.contains(record.id)
                    ? const Padding(
                        padding: EdgeInsets.all(8),
                        child: SizedBox.square(
                          dimension: 22,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                      )
                    : record.isApproved
                    ? OutlinedButton(
                        onPressed: () => _approve(record),
                        child: const Text('تعديل الساعات المعتمدة'),
                      )
                    : FilledButton(
                        onPressed: () => _approve(record),
                        child: const Text('اعتماد الساعات'),
                      ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _chip(String label, Color color, IconData icon) => Chip(
    avatar: Icon(icon, color: color, size: 18),
    label: Text(label),
    side: BorderSide(color: color),
    visualDensity: VisualDensity.compact,
  );

  Widget _summary(List<AttendanceRecord> records) {
    int count(bool Function(AttendanceRecord) test) =>
        records.where(test).length;
    final present = count((r) => r.status == AttendanceSessionStatus.open);
    final review = count(
      (r) => r.status == AttendanceSessionStatus.needsReview,
    );
    final pending = count(_canApprove);
    return Card(
      color: context.colors.infoSurface,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Text(
          'الحاضرون الآن: $present\n'
          'بانتظار الاعتماد: $pending\n'
          'تحتاج مراجعة: $review',
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
      ),
    );
  }

  Widget _employeeFilter(Map<int, String> employees, int? selected) =>
      DropdownButtonFormField<int?>(
        initialValue: selected,
        isExpanded: true,
        decoration: const InputDecoration(
          labelText: 'الموظف',
          border: OutlineInputBorder(),
        ),
        items: [
          const DropdownMenuItem(value: null, child: Text('كل الموظفين')),
          for (final MapEntry(key: id, value: name) in employees.entries)
            DropdownMenuItem(value: id, child: Text(name)),
        ],
        onChanged: (value) => setState(
          () => _employee = value == null
              ? null
              : (id: value, name: employees[value]!),
        ),
      );

  @override
  Widget build(BuildContext context) {
    if (!FinExSession.isManager) {
      return const Scaffold(body: Center(child: Text('هذا القسم للمدير فقط')));
    }
    final records = _records;
    final employee = _employee;
    // The chosen employee stays chosen when a refresh brings no record of theirs.
    final employees = {
      if (employee != null) employee.id: employee.name,
      for (final record in records ?? const <AttendanceRecord>[])
        record.employeeId: '${record.employeeNumber} — ${record.employeeName}',
    };
    final shown = [
      for (final record in records ?? const <AttendanceRecord>[])
        if (employee == null || record.employeeId == employee.id) record,
    ];
    final branchName = FinExSession.branchName;
    return Scaffold(
      backgroundColor: context.colors.background,
      appBar: AppBar(
        title: const Text('حضور الموظفين'),
        centerTitle: true,
        backgroundColor: context.colors.bar,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
            tooltip: 'تحديث',
          ),
        ],
      ),
      body: Directionality(
        textDirection: TextDirection.rtl,
        child: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(16),
            children: [
              if (branchName != null)
                Text(
                  'الفرع: $branchName',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
              const SizedBox(height: 10),
              OutlinedButton.icon(
                onPressed: _openDisplayDevices,
                icon: const Icon(Icons.qr_code_2),
                label: const Text('أجهزة عرض رمز الحضور'),
              ),
              ClosingTimeCard(service: _service, onChanged: _load),
              const SizedBox(height: 10),
              OutlinedButton.icon(
                onPressed: _pickPeriod,
                icon: const Icon(Icons.date_range),
                label: Text('من ${formatDate(_from)} إلى ${formatDate(_to)}'),
              ),
              Text(
                'السجلات التي لم يُسجَّل انصرافها تظهر مهما كانت الفترة. '
                'الأوقات بتوقيت الخليل.',
                style: TextStyle(color: context.colors.muted, fontSize: 12),
              ),
              const SizedBox(height: 10),
              if (_loading) const LinearProgressIndicator(),
              if (_error != null)
                Card(
                  color: context.colors.dangerSurface,
                  child: ListTile(
                    leading: Icon(Icons.error_outline, color: context.colors.danger),
                    title: Text(_error!),
                    subtitle: records == null
                        ? null
                        : const Text('البيانات المعروضة من آخر تحديث ناجح.'),
                    trailing: TextButton(
                      onPressed: _load,
                      child: const Text('إعادة المحاولة'),
                    ),
                  ),
                ),
              if (records != null) ...[
                _summary(records),
                if (employees.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  _employeeFilter(employees, employee?.id),
                  const SizedBox(height: 10),
                ],
                if (shown.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(20),
                    child: Text(
                      'لا توجد سجلات دوام للفترة المختارة.',
                      textAlign: TextAlign.center,
                    ),
                  ),
                for (final record in shown) _recordCard(record),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

/// Confirmed hours. The reason is null for a first approval.
typedef _Approval = ({String hours, String? reason});

/// Asks for the hours, for a change of approved hours also for the reason, and
/// then for a confirmation.
class _ApprovalDialog extends StatefulWidget {
  const _ApprovalDialog({required this.record});

  final AttendanceRecord record;

  @override
  State<_ApprovalDialog> createState() => _ApprovalDialogState();
}

class _ApprovalDialogState extends State<_ApprovalDialog> {
  late final _change = widget.record.isApproved;
  late final _controller = TextEditingController(
    text: _change ? widget.record.approvedHours : widget.record.actualHours,
  );
  final _reason = TextEditingController();
  String? _error;
  String? _reasonError;

  /// The checked hours, while they wait for the confirmation.
  String? _hours;

  @override
  void dispose() {
    _controller.dispose();
    _reason.dispose();
    super.dispose();
  }

  void _review() {
    final hours = _latinNumber(_controller.text);
    final value = _hundredths(hours);
    final actual = _hundredths(widget.record.actualHours);
    setState(() {
      _error = value == null || actual == null
          ? 'أدخل عدد الساعات رقماً بمنزلتين عشريتين على الأكثر.'
          : value > actual
          ? 'لا يمكن أن تتجاوز الساعات المعتمدة الساعات الفعلية '
                '(${widget.record.actualHours}).'
          : _change && value == _hundredths(widget.record.approvedHours)
          ? 'الساعات المدخلة مطابقة للساعات المعتمدة حالياً.'
          : null;
      _reasonError = _change ? _reasonProblem(_reason.text) : null;
      _hours = _error == null && _reasonError == null ? hours : null;
    });
  }

  @override
  Widget build(BuildContext context) {
    final record = widget.record;
    final hours = _hours;
    return Directionality(
      textDirection: TextDirection.rtl,
      child: AlertDialog(
        scrollable: true,
        title: Text(switch ((_change, hours != null)) {
          (false, false) => 'اعتماد ساعات الدوام',
          (false, true) => 'تأكيد الاعتماد',
          (true, false) => 'تعديل الساعات المعتمدة',
          (true, true) => 'تأكيد التعديل',
        }),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('الموظف: ${record.employeeName}'),
            Text('الدخول: ${formatHebronDateTime(record.checkedInAt)}'),
            Text('الساعات الفعلية المسجلة: ${record.actualHours}'),
            if (_change) ...[
              Text('الساعات المعتمدة حالياً: ${record.approvedHours}'),
              if (record.approvedAt case final at?)
                Text('وقت الاعتماد: ${formatHebronDateTime(at)}'),
              if (record.payableIls case final payable?)
                Text('المبلغ المستحق حالياً: $payable ILS'),
            ],
            const SizedBox(height: 12),
            if (hours == null) ...[
              TextField(
                key: const ValueKey('approved-hours'),
                controller: _controller,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                decoration: InputDecoration(
                  labelText: _change
                      ? 'الساعات المعتمدة الجديدة'
                      : 'الساعات المعتمدة',
                  suffixText: 'ساعة',
                  errorText: _error,
                  errorMaxLines: 3,
                ),
              ),
              if (_change)
                TextField(
                  key: const ValueKey('change-reason'),
                  controller: _reason,
                  maxLength: _maxReason,
                  // A longer text is refused below, not cut without a word.
                  maxLengthEnforcement: MaxLengthEnforcement.none,
                  minLines: 1,
                  maxLines: 3,
                  decoration: InputDecoration(
                    labelText: 'سبب التعديل *',
                    errorText: _reasonError,
                    errorMaxLines: 3,
                  ),
                ),
            ] else ...[
              Text(
                _change
                    ? 'هل تريد تعديل الساعات المعتمدة من '
                          '${record.approvedHours} إلى $hours ساعة؟'
                    : 'هل تريد اعتماد $hours ساعة؟',
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              if (_change) ...[
                Text('السبب: ${_reason.text.trim()}'),
                Text(
                  'يعيد الخادم حساب المبلغ المستحق، ويحفظ السبب واسمك في سجل '
                  'التدقيق.',
                  style: TextStyle(color: context.colors.muted),
                ),
              ],
            ],
            if (!record.hasWage && !_change)
              Padding(
                padding: EdgeInsets.only(top: 12),
                child: Text(
                  'تنبيه: لا يوجد أجر ساعة محدد لهذا الدوام. إن قبله الخادم '
                  'فسيُثبَّت المبلغ المستحق صفراً، ولن يغيّره تحديد الأجر لاحقاً.',
                  style: TextStyle(color: context.colors.warning),
                ),
              ),
          ],
        ),
        actions: [
          if (hours == null) ...[
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('إلغاء'),
            ),
            FilledButton(onPressed: _review, child: const Text('متابعة')),
          ] else ...[
            TextButton(
              onPressed: () => setState(() => _hours = null),
              child: const Text('رجوع'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop<_Approval>(context, (
                hours: hours,
                reason: _change ? _reason.text.trim() : null,
              )),
              child: const Text('تأكيد'),
            ),
          ],
        ],
      ),
    );
  }
}

/// Only completed sessions with recorded hours that are not approved yet; the
/// server checks the session again.
bool _canApprove(AttendanceRecord record) =>
    !record.isApproved &&
    record.status == AttendanceSessionStatus.closed &&
    _hundredths(record.actualHours) != null;

/// Approved hours of a completed session. The server compares the time of the
/// approval, so that nobody overwrites the change of another manager.
bool _canChange(AttendanceRecord record) =>
    record.isApproved &&
    record.status == AttendanceSessionStatus.closed &&
    record.approvedAt != null &&
    _hundredths(record.actualHours) != null;

const _maxReason = 500;

/// The backend's rule for a reason. Null if [text] is one.
String? _reasonProblem(String text) {
  final reason = text.trim();
  if (reason.isEmpty) return 'سبب التعديل مطلوب.';
  if (reason.replaceAll(RegExp(r'\s'), '').runes.length < 5 ||
      !RegExp(r'\p{L}', unicode: true).hasMatch(reason)) {
    return 'اكتب سبباً واضحاً من 5 أحرف على الأقل، لا أرقاماً فقط.';
  }
  if (reason.runes.length > _maxReason) {
    return 'الحد الأقصى للسبب $_maxReason حرف.';
  }
  return null;
}

/// Hours in hundredths, compared exactly. Null if [hours] is not such a number.
int? _hundredths(String? hours) {
  final match = RegExp(r'^(\d{1,6})(?:\.(\d{1,2}))?$').firstMatch(hours ?? '');
  if (match == null) return null;
  return int.parse(match[1]!) * 100 +
      int.parse((match[2] ?? '').padRight(2, '0'));
}

/// Arabic keyboards type ٠-٩ and the separator ٫.
String _latinNumber(String text) => text
    .trim()
    .replaceAll('\u066B', '.')
    .replaceAllMapped(
      RegExp('[\u0660-\u0669]'),
      (match) => '${match[0]!.codeUnitAt(0) - 0x0660}',
    );
