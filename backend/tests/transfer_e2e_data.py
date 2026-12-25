"""Test data for mobile/test/transfer_e2e_test.dart, and the check of its effects.

    python tests/transfer_e2e_data.py seed      prints --dart-define options
    python tests/transfer_e2e_data.py verify TAG

FINEX_TEST_DB_URL must name a migrated database whose name contains "test".
"""

import os
import sys
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import create_engine, text

sys.path.insert(0, ".")

from app.core.security import hash_password  # noqa: E402

PASSWORD = "E2e-Passw0rd!1"
OPENING_BALANCE = Decimal("1000.00")
SENDER_GRANTS = (
    "can_issue_transfers",
    "can_view_customers",
    "can_manage_customers",
    "can_view_customer_documents",
)


def connect():
    engine = create_engine(os.environ["FINEX_TEST_DB_URL"])
    if "test" not in (engine.url.database or "").lower():
        raise SystemExit("Refusing to run on a non-test database")
    return engine.begin()


def seed():
    tag = uuid4().hex[:8]
    with connect() as db:
        # Every branch here is new, so it has no valuation rate of its own.
        def one(sql, **params):
            return db.execute(text(sql), params).scalar_one()

        for side, grants in (("send", SENDER_GRANTS), ("recv", ("can_payout_transfers",))):
            branch = one(
                "INSERT INTO branches (branch_name, location, phone) VALUES (:n, 'x', '0') RETURNING branch_id",
                n=f"{side}-{tag}",
            )
            columns = ", ".join(grants)
            values = ", ".join("true" for _ in grants)
            user = one(
                f"""INSERT INTO users (branch_id, full_name, username, password_hash, role, {columns})
                    VALUES (:b, :n, :n, :p, 'employee', {values}) RETURNING user_id""",
                b=branch, n=f"{side}-{tag}", p=hash_password(PASSWORD),
            )
            one(
                """UPDATE cashboxes c SET balance = :o FROM currencies cur
                   WHERE c.user_id = :u AND cur.currency_id = c.currency_id
                     AND cur.currency_code = 'USD' RETURNING c.cashbox_id""",
                u=user, o=OPENING_BALANCE,
            )
            if side == "send":
                one(
                    """INSERT INTO customers
                         (full_name_ar, city, document_type, document_number, customer_status, branch_id)
                       VALUES (:n, 'Hebron', 'passport', :d, 'regular', :b) RETURNING customer_id""",
                    n=f"cust-{tag}", d=tag, b=branch,
                )
        branch = one(
            "INSERT INTO branches (branch_name, location, phone) VALUES (:n, 'x', '0') RETURNING branch_id",
            n=f"mgr-{tag}",
        )
        one(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                  can_manage_exchange_rates)
               VALUES (:b, :n, :n, :p, 'manager', true) RETURNING user_id""",
            b=branch, n=f"mgr-{tag}", p=hash_password(PASSWORD),
        )
        # Of the manager's own branch: customers of other branches are out of reach.
        customer = one(
            """INSERT INTO customers
                 (full_name_ar, city, document_type, document_number, customer_status, branch_id)
               VALUES (:n, 'Hebron', 'passport', :d, 'regular', :b) RETURNING customer_id""",
            n=f"mgr-cust-{tag}", d=f"m{tag}", b=branch,
        )
        beneficiary = one(
            """INSERT INTO beneficiaries (customer_id, full_name_ar)
               VALUES (:c, 'ILS test') RETURNING beneficiary_id""", c=customer)
    defines = {"TAG": tag, "PASSWORD": PASSWORD, "BRANCH": branch, "CUSTOMER": customer,
               "BENEFICIARY": beneficiary}
    print(" ".join(f"--dart-define=E2E_{name}={value}" for name, value in defines.items()))


def verify(tag):
    """One transfer of 100.00 + 2.50, collected once and paid out once."""
    with connect() as db:
        rows = db.execute(
            text("""
                SELECT t.transaction_id, t.transaction_status, d.payout_status,
                       d.sending_branch_id, d.receiving_branch_id, d.payout_branch_id
                FROM transactions t
                JOIN transfer_details d USING (transaction_id)
                JOIN branches b ON b.branch_id = d.sending_branch_id
                WHERE b.branch_name = :n
            """), {"n": f"send-{tag}"},
        ).mappings().all()
        assert len(rows) == 1, f"expected one transfer, found {len(rows)}"
        transfer = rows[0]
        assert transfer["transaction_status"] == "completed"
        assert transfer["payout_status"] == "paid"
        assert transfer["payout_branch_id"] == transfer["receiving_branch_id"]
        params = {"t": transfer["transaction_id"]}

        entries = db.execute(
            text("""
                SELECT e.entry_number, e.entry_status, sum(l.debit) AS debit,
                       sum(l.credit) AS credit, sum(l.debit_usd) AS debit_usd,
                       sum(l.credit_usd) AS credit_usd, count(DISTINCT k.link_id) AS links
                FROM journal_entries e
                JOIN journal_entry_lines l USING (entry_id)
                LEFT JOIN cashbox_journal_links k ON k.journal_entry_id = e.entry_id
                WHERE e.transaction_id = :t
                GROUP BY e.entry_id ORDER BY e.entry_id
            """), params,
        ).mappings().all()
        assert [e["entry_number"] for e in entries] == [
            f"FINEX-TRANSFER-COLLECT-{params['t']}", f"FINEX-TRANSFER-PAYOUT-{params['t']}",
        ]
        for entry, amount in zip(entries, (Decimal("102.50"), Decimal("100.00"))):
            assert entry["entry_status"] == "posted"
            assert entry["debit"] == entry["credit"] == amount
            assert entry["debit_usd"] == entry["credit_usd"]
            assert entry["links"] == 1

        movements = db.execute(
            text("""
                SELECT transaction_type, amount, balance_before, balance_after
                FROM cashbox_transactions WHERE transaction_id = :t
                ORDER BY cashbox_transaction_id
            """), params,
        ).all()
        after_collect = OPENING_BALANCE + Decimal("102.50")
        after_payout = OPENING_BALANCE - Decimal("100.00")
        assert [tuple(m) for m in movements] == [
            ("deposit", Decimal("102.50"), OPENING_BALANCE, after_collect),
            ("withdrawal", Decimal("100.00"), OPENING_BALANCE, after_payout),
        ]
        balances = {side: balance for side, balance in db.execute(
            text("""
                SELECT split_part(b.branch_name, '-', 1), c.balance
                FROM cashboxes c
                JOIN branches b USING (branch_id)
                JOIN currencies cur USING (currency_id)
                WHERE b.branch_name IN (:s, :r) AND cur.currency_code = 'USD'
            """), {"s": f"send-{tag}", "r": f"recv-{tag}"},
        )}
        assert balances == {"send": after_collect, "recv": after_payout}

        records = db.execute(
            text("""
                SELECT operation_type FROM idempotency_records
                WHERE resource_id = :t ORDER BY created_at
            """), params,
        ).scalars().all()
        assert records == ["create_transfer", "collect_transfer", "payout_transfer"]
    print(f"VERIFIED transfer {params['t']}: 1 transfer, 2 balanced posted entries, "
          f"2 cash movements, balances {balances['send']} / {balances['recv']}")


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else verify(sys.argv[2])
