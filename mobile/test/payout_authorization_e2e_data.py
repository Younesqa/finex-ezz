"""Test data for payout_authorization_e2e_test.dart, and the check of its effects.

    python payout_authorization_e2e_data.py seed           prints --dart-define options
    python payout_authorization_e2e_data.py expire ID      ends an approval, as a day would
    python payout_authorization_e2e_data.py verify TAG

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
# (account, branch, role, granted permission)
USERS = (
    ("issuer", "send", "employee", "can_issue_transfers"),
    ("boss", "recv", "manager", None),
    ("cashier", "recv", "employee", "can_payout_transfers"),
    ("clerk", "third", "employee", "can_payout_transfers"),
    ("thirdboss", "third", "manager", None),
    ("nobody", "third", "employee", None),
    ("stranger", "other", "manager", None),
    ("mover", "third", "employee", None),
)


def connect():
    engine = create_engine(os.environ["FINEX_TEST_DB_URL"])
    if "test" not in (engine.url.database or "").lower():
        raise SystemExit("Refusing to run on a non-test database")
    return engine.begin()


def seed():
    tag, password = uuid4().hex[:8], hash_password(PASSWORD)
    with connect() as db:
        def one(sql, **params):
            return db.execute(text(sql), params).scalar_one()

        branches = {
            name: one("""INSERT INTO branches (branch_name, location, phone)
                         VALUES (:n, 'x', '0') RETURNING branch_id""", n=f"{name}-{tag}")
            for name in ("send", "recv", "third", "other")
        }
        for name, branch, role, grant in USERS:
            column, value = (f", {grant}", ", true") if grant else ("", "")
            user = one(f"""INSERT INTO users
                               (branch_id, full_name, username, password_hash, role{column})
                           VALUES (:b, :n, :n, :p, :r{value}) RETURNING user_id""",
                       b=branches[branch], n=f"{name}-{tag}", p=password, r=role)
            if name == "mover":    # only somebody with an empty cashbox can be moved
                continue
            one("""UPDATE cashboxes c SET balance = 1000 FROM currencies cur
                   WHERE c.user_id = :u AND cur.currency_id = c.currency_id
                     AND cur.currency_code = 'USD' RETURNING c.cashbox_id""", u=user)
        customer = one("""INSERT INTO customers (full_name_ar, document_type, document_number,
                                                 customer_status, branch_id)
                          VALUES (:n, 'passport', :d, 'regular', :b) RETURNING customer_id""",
                       n=f"secret-sender-{tag}", d=tag, b=branches["send"])
        beneficiary = one("""INSERT INTO beneficiaries (customer_id, full_name_ar)
                             VALUES (:c, :n) RETURNING beneficiary_id""",
                          c=customer, n=f"secret-beneficiary-{tag}")
    defines = {"TAG": tag, "PASSWORD": PASSWORD, "RECV": branches["recv"],
               "CUSTOMER": customer, "BENEFICIARY": beneficiary}
    print(" ".join(f"--dart-define=E2E_{name}={value}" for name, value in defines.items()))


def expire(authorization):
    with connect() as db:
        db.execute(text("SET LOCAL session_replication_role = replica"))
        changed = db.execute(text(
            """UPDATE payout_authorizations SET
                   decided_at = x.t - interval '24 hours', expires_at = x.t
               FROM (SELECT clock_timestamp() AS t) x
               WHERE authorization_id = :a AND status = 'approved'"""), {"a": authorization})
        assert changed.rowcount == 1


def verify(tag):
    """Two of the three transfers were paid at the third branch, each exactly once."""
    with connect() as db:
        paid = db.execute(text(
            """SELECT t.transaction_id, d.payout_status, pb.branch_name,
                      (SELECT count(*) FROM journal_entries e WHERE e.entry_number =
                           'FINEX-TRANSFER-PAYOUT-' || t.transaction_id),
                      (SELECT count(*) FROM cashbox_transactions c
                       WHERE c.transaction_id = t.transaction_id
                         AND c.transaction_type = 'withdrawal'),
                      (SELECT string_agg(a.status, ',' ORDER BY a.authorization_id)
                       FROM payout_authorizations a WHERE a.transaction_id = t.transaction_id)
               FROM transactions t JOIN transfer_details d USING (transaction_id)
               JOIN branches b ON b.branch_id = d.sending_branch_id
               LEFT JOIN branches pb ON pb.branch_id = d.payout_branch_id
               WHERE b.branch_name = :n ORDER BY 1"""), {"n": f"send-{tag}"}).all()
        assert [tuple(row)[1:] for row in paid] == [
            ("paid", f"third-{tag}", 1, 1, "rejected,used"),
            ("paid", f"third-{tag}", 1, 1, "expired,used"),
            ("pending", None, 0, 0, "pending"),
        ], paid
        balance = db.execute(text(
            """SELECT c.balance FROM cashboxes c JOIN users u USING (user_id)
               JOIN currencies cur USING (currency_id)
               WHERE u.username = :n AND cur.currency_code = 'USD'"""),
            {"n": f"clerk-{tag}"}).scalar_one()
        assert balance == 800, balance
        assert db.execute(text(
            """SELECT count(*) FROM (SELECT 1 FROM journal_entry_lines GROUP BY entry_id
               HAVING sum(debit_usd) <> sum(credit_usd)) x""")).scalar_one() == 0
    print("VERIFIED: 2 payouts at the third branch, each once; the third transfer unpaid; "
          f"cashbox {balance}; every entry balanced")


if __name__ == "__main__":
    {"seed": seed, "expire": expire, "verify": verify}[sys.argv[1]](*sys.argv[2:])
