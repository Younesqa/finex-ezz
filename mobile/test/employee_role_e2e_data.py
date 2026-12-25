"""Accounts for employee_role_e2e_test.dart: prints its --dart-define options.

Run from the backend directory. FINEX_TEST_DB_URL must name a migrated database
whose name contains "test".
"""

import os
import sys
from uuid import uuid4

from sqlalchemy import create_engine, text

sys.path.insert(0, ".")

from app.core.security import hash_password  # noqa: E402

PASSWORD = "E2e-Passw0rd!1"
KEPT = ("can_issue_transfers",)  # and not can_payout_transfers
PERMISSIONS = (
    "can_manage_branches", "can_manage_users", "can_manage_system_settings",
    "can_manage_exchange_rates", "can_trade_currency", "can_issue_transfers",
    "can_payout_transfers", "can_view_financial_reports", "can_manage_cashboxes",
    "can_view_customer_documents", "can_view_customers", "can_manage_customers",
)

engine = create_engine(os.environ["FINEX_TEST_DB_URL"])
if "test" not in (engine.url.database or "").lower():
    raise SystemExit("Refusing to run on a non-test database")
tag, password = uuid4().hex[:8], hash_password(PASSWORD)
with engine.begin() as db:
    branch = db.execute(text(
        "INSERT INTO branches (branch_name, location, phone)"
        " VALUES (:n, 'x', '0') RETURNING branch_id"), {"n": f"role-{tag}"}).scalar_one()
    for number, (name, role) in enumerate(
        [("boss", "manager"), ("target", "manager"), ("worker", "employee")]
    ):
        stored = {
            p: role == "manager" and p != "can_payout_transfers" or p in KEPT
            for p in PERMISSIONS
        }
        db.execute(text(
            f"""INSERT INTO users (branch_id, full_name, username, password_hash, role,
                    identity_number, phone, address, {', '.join(stored)})
                VALUES (:b, 'موظف تجريبي', :n, :p, :r, :i, :ph, 'الخليل',
                    {', '.join(':' + p for p in stored)})"""),
            {"b": branch, "n": f"{name}-{tag}", "p": password, "r": role,
             "i": f"{int(tag, 16) % 10**8:08d}{number}", "ph": "0590000001", **stored})
print(f"--dart-define=E2E_TAG={tag} --dart-define=E2E_PASSWORD={PASSWORD}")
