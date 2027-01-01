import 'session_context.dart';

/// Entries of the dashboard's drawer, quick actions and bottom bar.
enum MenuEntry {
  settings,
  passwordResetRequests,
  auditLog,
  exchangeOperations,
  exchangeApprovals,
  exchangeRates,
  valuationRates,
  vaultCashboxes,
  customers,
  finance,
  databaseModules,
  reports,
  currencyPredictions,
  cashboxClosing,
  issueTransfer,
  payoutTransfer,
  payoutAuthorizations,
  transferRequests,
  employeeTransfers,
  transfersMenu,
  ownCashbox,
  myAttendance,
  attendanceManagement,
}

/// Whether the signed-in user is shown [entry].
///
/// This only spares users entries they cannot use. It is not a security
/// control: the server authorises every request again, and its rules are the
/// ones mirrored here (managers hold every permission within their branch,
/// as in the backend's has_permission).
bool canSeeMenuEntry(MenuEntry entry) => switch (entry) {
  // The account and theme are for everyone; the screen itself shows each
  // administrative section only with its permission.
  MenuEntry.settings => FinExSession.username != null,
  // The screen is a view of the user tables; it requires manage_users itself.
  MenuEntry.databaseModules => FinExSession.hasPermission('manage_users'),
  // /auth/password-reset-requests and /auth/audit-log: require_manager.
  MenuEntry.passwordResetRequests => FinExSession.isManager,
  MenuEntry.auditLog => FinExSession.isManager,
  // Buying and selling currency: the server gives every employee trade_currency.
  MenuEntry.exchangeOperations => FinExSession.username != null,
  // POST /exchanges/{id}/decision: only a manager approves or rejects.
  MenuEntry.exchangeApprovals => FinExSession.isManager,
  // The server gives every employee the customer permissions of a manager,
  // within the own branch.
  MenuEntry.customers => FinExSession.username != null,
  // POST /api/expenses: every employee pays from the own cashbox.
  MenuEntry.finance => FinExSession.username != null,
  // Every report opens a details screen that requires view_financial_reports.
  MenuEntry.reports => FinExSession.hasPermission('view_financial_reports'),
  MenuEntry.issueTransfer => FinExSession.hasPermission('issue_transfers'),
  MenuEntry.payoutTransfer => FinExSession.hasPermission('payout_transfers'),
  // /api/payout-authorizations: payout_transfers. The server shows employees the
  // requests of their branch only, and lets only managers decide.
  MenuEntry.payoutAuthorizations => FinExSession.hasPermission(
    'payout_transfers',
  ),
  // /transfers/approvals: issue_transfers. Employees see their own requests;
  // only managers decide.
  MenuEntry.transferRequests => FinExSession.hasPermission('issue_transfers'),
  // /api/employee-transfers: require_manager.
  MenuEntry.employeeTransfers => FinExSession.isManager,
  // /attendance/scan and /attendance/status: require_employee.
  MenuEntry.myAttendance => FinExSession.username != null &&
      !FinExSession.isManager,
  // GET /attendance and its approval: require_manager.
  MenuEntry.attendanceManagement => FinExSession.isManager,
  // Open to every signed-in user: reading rates (GET for any session), the
  // user's own cashbox, statement and closing, and the transfers menu, which
  // shows each transfer action enabled only with its permission.
  MenuEntry.exchangeRates ||
  MenuEntry.valuationRates ||
  MenuEntry.vaultCashboxes ||
  MenuEntry.currencyPredictions ||
  MenuEntry.cashboxClosing ||
  MenuEntry.transfersMenu ||
  MenuEntry.ownCashbox => true,
};
