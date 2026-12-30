import 'transfer_store.dart';

/// FinEx session context. Only the backend may populate verified branch/cashbox.
/// Never infer branch or cashbox from the typed username.
class FinExSession {
  static String? username;
  static String? branchId;
  static String? branchName;
  static String? cashboxId;
  static String? cashboxName;
  static bool isManager = false;
  static Map<String, bool> permissions = {};
  static bool get hasVerifiedBranch => branchId != null && branchId!.isNotEmpty;
  static bool get hasActiveCashbox =>
      hasVerifiedBranch && cashboxId != null && cashboxId!.isNotEmpty;
  static bool hasPermission(String permission) =>
      isManager || permissions[permission] == true;

  static void setVerifiedSession({
    required String user,
    required String branch,
    required String branchLabel,
    String? cashbox,
    String? cashboxLabel,
    bool manager = false,
    Map<String, bool> grants = const {},
  }) {
    username = user;
    branchId = branch;
    branchName = branchLabel;
    cashboxId = cashbox;
    cashboxName = cashboxLabel;
    isManager = manager;
    permissions = Map<String, bool>.from(grants);
  }

  static void clear() {
    username = null;
    branchId = null;
    branchName = null;
    cashboxId = null;
    cashboxName = null;
    isManager = false;
    permissions = {};
    if (issuedTransfers.value.isNotEmpty) issuedTransfers.value = [];
  }
}
