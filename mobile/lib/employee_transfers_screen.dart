import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'hebron_time.dart';
import 'services/api_errors.dart';
import 'services/branch_service.dart';
import 'services/employee_transfer_service.dart';
import 'services/user_service.dart';
import 'session_context.dart';

/// Requests to move employees between branches. A manager of the receiving
/// branch decides; the sending branch may cancel while nobody has.
class EmployeeTransfersScreen extends StatefulWidget {
  const EmployeeTransfersScreen({
    super.key,
    this.service,
    this.userService,
    this.branchService,
    this.incoming = true,
  });

  final EmployeeTransferService? service;
  final UserService? userService;
  final BranchService? branchService;

  /// Starts with what waits for the own branch, rather than what it asked.
  final bool incoming;

  @override
  State<EmployeeTransfersScreen> createState() =>
      _EmployeeTransfersScreenState();
}

class _EmployeeTransfersScreenState extends State<EmployeeTransfersScreen> {
  late final EmployeeTransferService _service =
      widget.service ?? EmployeeTransferService();
  late bool _incoming = widget.incoming;
  late String? _status = widget.incoming ? 'pending' : null;

  List<EmployeeTransfer> _requests = [];
  int _skip = 0;
  bool _hasMore = false;
  bool _loading = false;
  bool _busy = false;
  String? _error;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    if (FinExSession.isManager) _load();
  }

  bool _shown(EmployeeTransfer item) => item.isIncoming == _incoming;

  Future<void> _load({bool more = false}) async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _requests = [];
        _skip = 0;
        _hasMore = false;
      }
    });
    try {
      // The backend lists both directions together, so a page may hold nothing
      // of the chosen one.
      bool found;
      do {
        final page = await _service.list(status: _status, skip: _skip);
        if (!mounted || generation != _generation) return;
        final known = {for (final item in _requests) item.id};
        final added = page.where((item) => !known.contains(item.id)).toList();
        found = added.any(_shown);
        _requests = [..._requests, ...added];
        _skip += page.length;
        _hasMore = page.length == EmployeeTransferService.pageSize;
      } while (_hasMore && !found);
    } catch (error) {
      if (mounted && generation == _generation) _error = errorMessage(error);
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
      }
    }
  }

  Future<void> _act(
    EmployeeTransfer item,
    String title,
    String question,
    Future<EmployeeTransfer> Function(int id) action,
  ) async {
    if (_busy) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title, textDirection: TextDirection.rtl),
        content: Text(question, textDirection: TextDirection.rtl),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('رجوع'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('تأكيد'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busy = true);
    String message;
    try {
      final done = await action(item.id);
      message = 'طلب نقل ${done.employeeName}: ${done.statusLabel}';
    } catch (error) {
      message = errorMessage(error);
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    setState(() => _busy = false);
    // Also after a refusal: somebody else may have decided it.
    await _load();
  }

  /// Asks for a move: chooses the employee here, the branch in the dialog.
  Future<void> _request() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      final employees = await _ownEmployees();
      await BranchDirectory.refresh(
        force: true,
        service: widget.branchService,
      );
      if (!mounted) return;
      final employee = await showDialog<EmployeeRecord>(
        context: context,
        builder: (_) => _EmployeeChoice(employees: employees),
      );
      if (employee == null || !mounted) return;
      final sent = await requestEmployeeTransfer(
        context,
        employee: employee,
        service: _service,
      );
      if (sent == null || !mounted) return;
      showTransferSent(context, sent);
      _incoming = false;
      _status = 'pending';
      // Not awaited: the list has its own progress and errors.
      _load();
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(errorMessage(error))));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// The active employees of the own branch, without its managers.
  Future<List<EmployeeRecord>> _ownEmployees() async {
    const pageSize = 100;
    final service = widget.userService ?? UserService();
    final found = <EmployeeRecord>[];
    for (var skip = 0; ; skip += pageSize) {
      final page = await service.getUsers(skip: skip, limit: pageSize);
      found.addAll(
        page.where(
          (user) =>
              user.role != 'manager' &&
              user.active &&
              FinExSession.branchId == '${user.branchId}',
        ),
      );
      if (page.length < pageSize) return found;
    }
  }

  Widget _card(EmployeeTransfer item) => Card(
    key: ValueKey('employee-transfer-${item.id}'),
    margin: const EdgeInsets.only(bottom: 10),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            '#${item.id} • ${item.statusLabel}',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: switch (item.status) {
                'pending' => context.colors.warning,
                'approved' => context.colors.success,
                _ => context.colors.danger,
              },
            ),
          ),
          const SizedBox(height: 6),
          Text('الموظف: ${item.employeeName}'),
          Text('من فرع ${item.fromBranchName} إلى فرع ${item.toBranchName}'),
          Text('السبب: ${item.reason}'),
          Text(
            'مقدم الطلب: ${item.requestedBy} — '
            '${formatHebronDateTime(item.createdAt)}',
          ),
          if (item.decidedBy != null && item.decidedAt != null)
            Text(
              'القرار: ${item.decidedBy} — '
              '${formatHebronDateTime(item.decidedAt!)}',
            ),
          if (item.isPending)
            Wrap(
              spacing: 8,
              children: item.isIncoming
                  ? [
                      FilledButton(
                        onPressed: _busy
                            ? null
                            : () => _act(
                                item,
                                'الموافقة على النقل',
                                'سينتقل ${item.employeeName} إلى فرعك الآن.',
                                _service.approve,
                              ),
                        child: const Text('موافقة'),
                      ),
                      OutlinedButton(
                        onPressed: _busy
                            ? null
                            : () => _act(
                                item,
                                'رفض النقل',
                                'سيبقى ${item.employeeName} في فرع '
                                    '${item.fromBranchName}.',
                                _service.reject,
                              ),
                        child: const Text('رفض'),
                      ),
                    ]
                  : [
                      OutlinedButton(
                        onPressed: _busy
                            ? null
                            : () => _act(
                                item,
                                'إلغاء طلب النقل',
                                'سيبقى ${item.employeeName} في فرعك.',
                                _service.cancel,
                              ),
                        child: const Text('إلغاء الطلب'),
                      ),
                    ],
            ),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final appBar = AppBar(
      title: const Text('طلبات نقل الموظفين'),
      centerTitle: true,
      backgroundColor: context.colors.bar,
      foregroundColor: Colors.white,
      actions: [
        if (FinExSession.isManager)
          IconButton(
            tooltip: 'تحديث',
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
      ],
    );
    if (!FinExSession.isManager) {
      return Scaffold(
        appBar: appBar,
        body: const Center(child: Text('طلبات النقل مخصصة لمديري الفروع.')),
      );
    }
    final shown = _requests.where(_shown).toList();
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: appBar,
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(14),
            children: [
              ElevatedButton.icon(
                onPressed: _busy ? null : _request,
                icon: const Icon(Icons.transfer_within_a_station),
                label: const Text('طلب نقل موظف'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.gold,
                  foregroundColor: AppColors.onGold,
                  minimumSize: const Size.fromHeight(50),
                ),
              ),
              const SizedBox(height: 12),
              SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: true, label: Text('واردة إلى فرعي')),
                  ButtonSegment(value: false, label: Text('طلبات فرعي')),
                ],
                selected: {_incoming},
                onSelectionChanged: (value) {
                  _incoming = value.single;
                  _load();
                },
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String?>(
                // Shows a status that was not chosen here, too.
                key: ValueKey(_status),
                initialValue: _status,
                decoration: const InputDecoration(
                  labelText: 'حالة الطلب',
                  border: OutlineInputBorder(),
                ),
                items: [
                  const DropdownMenuItem(child: Text('جميع الحالات')),
                  for (final entry in EmployeeTransfer.statusLabels.entries)
                    DropdownMenuItem(
                      value: entry.key,
                      child: Text(entry.value),
                    ),
                ],
                onChanged: (value) {
                  _status = value;
                  _load();
                },
              ),
              const SizedBox(height: 14),
              if (_error != null)
                ListTile(
                  title: Text(_error!),
                  trailing: IconButton(
                    tooltip: 'إعادة المحاولة',
                    onPressed: _load,
                    icon: const Icon(Icons.refresh),
                  ),
                )
              else if (!_loading && shown.isEmpty)
                const Padding(
                  padding: EdgeInsets.all(20),
                  child: Text('لا توجد طلبات.', textAlign: TextAlign.center),
                ),
              for (final item in shown) _card(item),
              if (_loading)
                const Center(child: CircularProgressIndicator())
              else if (_hasMore)
                TextButton(
                  onPressed: () => _load(more: true),
                  child: const Text('تحميل المزيد'),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

void showTransferSent(BuildContext context, EmployeeTransfer sent) =>
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          'أُرسل طلب النقل #${sent.id} إلى مدير فرع ${sent.toBranchName}.',
          textDirection: TextDirection.rtl,
        ),
      ),
    );

class _EmployeeChoice extends StatelessWidget {
  const _EmployeeChoice({required this.employees});

  final List<EmployeeRecord> employees;

  /// The backend refuses to move whoever manages something.
  static bool _manages(EmployeeRecord employee) => employee.permissions.entries
      .any((entry) => entry.key.startsWith('can_manage_') && entry.value);

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: AlertDialog(
      title: const Text('اختر الموظف'),
      content: SizedBox(
        width: 420,
        child: employees.isEmpty
            ? const Text(
                'لا يوجد في فرعك موظف نشط يمكن نقله. لا يُنقل المديرون، '
                'وموظفو الفروع الأخرى يطلب نقلهم مدير فرعهم.',
              )
            : ListView(
                shrinkWrap: true,
                children: [
                  for (final employee in employees)
                    ListTile(
                      enabled: !_manages(employee),
                      title: Text(
                        '${employee.employeeNumber} — '
                        '${employee.fullNameArabic}',
                      ),
                      subtitle: Text(
                        _manages(employee)
                            ? 'أزل صلاحيات الإدارة عنه قبل طلب نقله.'
                            : employee.username,
                      ),
                      onTap: () => Navigator.pop(context, employee),
                    ),
                ],
              ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('إغلاق'),
        ),
      ],
    ),
  );
}

/// Asks for the branch and the reason and sends the request. Returns it, or
/// null if the manager changed their mind.
Future<EmployeeTransfer?> requestEmployeeTransfer(
  BuildContext context, {
  required EmployeeRecord employee,
  required EmployeeTransferService service,
}) => showDialog<EmployeeTransfer>(
  context: context,
  builder: (_) => _RequestDialog(employee: employee, service: service),
);

class _RequestDialog extends StatefulWidget {
  const _RequestDialog({required this.employee, required this.service});

  final EmployeeRecord employee;
  final EmployeeTransferService service;

  @override
  State<_RequestDialog> createState() => _RequestDialogState();
}

class _RequestDialogState extends State<_RequestDialog> {
  final _reason = TextEditingController();
  int? _branchId;
  bool _sending = false;
  String? _error;
  Map<String, String> _fields = const {};

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final reason = _reason.text.trim();
    final branch = _branchId;
    // The backend's limits, counted as it counts.
    final length = reason.runes.length;
    setState(() {
      _error = null;
      _fields = {
        if (branch == null) 'to_branch_id': 'اختر الفرع المستقبل.',
        if (length < 5 || length > 500)
          'reason': 'اكتب سبباً من 5 إلى 500 حرف.',
      };
    });
    if (_fields.isNotEmpty || _sending) return;
    setState(() => _sending = true);
    try {
      final sent = await widget.service.request(
        employeeId: widget.employee.id,
        toBranchId: branch!,
        reason: reason,
      );
      if (mounted) Navigator.pop(context, sent);
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _sending = false;
        _fields = refusedFields(error);
        _error = _fields.isEmpty ? errorMessage(error) : null;
      });
    }
  }

  @override
  Widget build(BuildContext context) => Directionality(
    textDirection: TextDirection.rtl,
    child: AlertDialog(
      title: Text('طلب نقل ${widget.employee.fullNameArabic}'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text('ينتقل الموظف بعد موافقة مدير الفرع المستقبل.'),
            const SizedBox(height: 12),
            // The list may still be loading when the dialog opens.
            ValueListenableBuilder<List<BranchRecord>>(
              valueListenable: BranchDirectory.records,
              builder: (context, branches, _) => DropdownButtonFormField<int>(
                key: const ValueKey('transfer-branch'),
                initialValue: _branchId,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: 'الفرع المستقبل',
                  errorText: _fields['to_branch_id'],
                  border: const OutlineInputBorder(),
                ),
                items: [
                  for (final branch in branches)
                    if (branch.active && branch.id != widget.employee.branchId)
                      DropdownMenuItem(
                        value: branch.id,
                        child: Text(branch.name),
                      ),
                ],
                onChanged: _sending ? null : (value) => _branchId = value,
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('transfer-reason'),
              controller: _reason,
              maxLength: 500,
              minLines: 1,
              maxLines: 3,
              decoration: InputDecoration(
                labelText: 'السبب',
                errorText: _fields['reason'],
                border: const OutlineInputBorder(),
              ),
            ),
            if (_error != null)
              Text(_error!, style: TextStyle(color: context.colors.danger)),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _sending ? null : () => Navigator.pop(context),
          child: const Text('رجوع'),
        ),
        FilledButton(
          key: const ValueKey('transfer-send'),
          onPressed: _sending ? null : _send,
          child: const Text('إرسال الطلب'),
        ),
      ],
    ),
  );
}
