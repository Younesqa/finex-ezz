import 'package:flutter/material.dart';

import 'app_theme.dart';
import 'services/api_errors.dart';
import 'services/branch_service.dart';
import 'services/user_service.dart';

class _Entry {
  const _Entry(this.name, this.details, {required this.active});

  final String name;
  final List<String> details;
  final bool active;
}

/// Names and contact data, for reading only. They are added and changed in the
/// settings; identity numbers and wages are shown there alone.
class DirectoryReportScreen extends StatefulWidget {
  /// The employees of the manager's own branch.
  const DirectoryReportScreen.employees({super.key, this.userService})
    : ofEmployees = true,
      branchService = null;

  /// Every branch of the company.
  const DirectoryReportScreen.branches({super.key, this.branchService})
    : ofEmployees = false,
      userService = null;

  final bool ofEmployees;
  final UserService? userService;
  final BranchService? branchService;

  @override
  State<DirectoryReportScreen> createState() => _DirectoryReportScreenState();
}

class _DirectoryReportScreenState extends State<DirectoryReportScreen> {
  static const _pageSize = 100;

  List<_Entry>? _entries;
  String? _error;
  String _search = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<List<_Entry>> _employees() async {
    final service = widget.userService ?? UserService();
    final employees = <EmployeeRecord>[];
    while (true) {
      final page = await service.getUsers(
        skip: employees.length,
        limit: _pageSize,
      );
      employees.addAll(page);
      if (page.length < _pageSize) break;
    }
    return [
      for (final employee in employees)
        _Entry(employee.fullNameArabic, [
          'رقم الموظف: ${employee.employeeNumber}',
          'الدور: ${employee.role == 'manager' ? 'مدير' : 'موظف'}',
          'الهاتف: ${_or(employee.phone)}',
        ], active: employee.active),
    ];
  }

  Future<List<_Entry>> _branches() async {
    final service = widget.branchService ?? BranchService();
    return [
      for (final branch in await service.getBranches())
        _Entry(branch.name, [
          'العنوان: ${_or(branch.location)}',
          'الهاتف: ${_or(branch.phone)}',
          if ((branch.email ?? '').trim().isNotEmpty)
            'البريد الإلكتروني: ${branch.email}',
        ], active: branch.active),
    ];
  }

  static String _or(String? value) =>
      value == null || value.trim().isEmpty ? 'غير مسجل' : value;

  Future<void> _load() async {
    List<_Entry>? entries;
    String? failure;
    try {
      entries = await (widget.ofEmployees ? _employees() : _branches());
    } on Exception catch (error) {
      failure = errorMessage(error);
    }
    if (!mounted) return;
    setState(() {
      _entries = entries;
      _error = failure;
    });
  }

  Widget _card(_Entry entry) => Card(
    color: context.colors.surface,
    child: ListTile(
      leading: Icon(
        widget.ofEmployees ? Icons.person_outline : Icons.store_outlined,
        color: context.colors.ink,
      ),
      title: Text(
        entry.name,
        style: const TextStyle(fontWeight: FontWeight.bold),
      ),
      subtitle: Text(entry.details.join('\n')),
      trailing: Text(
        entry.active ? 'نشط' : 'غير نشط',
        style: TextStyle(
          color: entry.active ? context.colors.success : context.colors.danger,
        ),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final entries = _entries;
    final search = _search.trim().toLowerCase();
    final shown = [
      for (final entry in entries ?? const <_Entry>[])
        if ([entry.name, ...entry.details]
            .join('\n')
            .toLowerCase()
            .contains(search))
          entry,
    ];
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: context.colors.background,
        appBar: AppBar(
          title: Text(
            widget.ofEmployees ? 'أسماء الموظفين' : 'عناوين المراكز والفروع',
          ),
          centerTitle: true,
          backgroundColor: context.colors.bar,
          foregroundColor: Colors.white,
        ),
        body: RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (_error != null) ...[
                Text(
                  _error!,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: context.colors.danger),
                ),
                TextButton.icon(
                  onPressed: _load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('إعادة المحاولة'),
                ),
              ] else if (entries == null)
                const LinearProgressIndicator()
              else ...[
                TextField(
                  onChanged: (value) => setState(() => _search = value),
                  decoration: const InputDecoration(
                    labelText: 'بحث',
                    prefixIcon: Icon(Icons.search),
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                Text('العدد: ${shown.length}'),
                const SizedBox(height: 4),
                if (shown.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(28),
                    child: Text('لا توجد نتائج.', textAlign: TextAlign.center),
                  ),
                for (final entry in shown) _card(entry),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
