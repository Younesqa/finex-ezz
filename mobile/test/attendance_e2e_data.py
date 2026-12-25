"""Test data for attendance_e2e_test.dart, and the check of its effects.

    python attendance_e2e_data.py seed      prints --dart-define options
    python attendance_e2e_data.py verify TAG

Run from the backend directory. FINEX_TEST_DB_URL must name a migrated database
whose name contains "test".
"""

import os
import sys
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import create_engine, text

sys.path.insert(0, ".")

from app.core.security import hash_password  # noqa: E402

PASSWORD = "E2e-Passw0rd!1"
BULK = 450
REASON = "خطأ في إدخال الساعات"  # both as in the test
FORM_REASON = "راجعت سجل الدوام"


def connect():
    engine = create_engine(os.environ["FINEX_TEST_DB_URL"])
    if "test" not in (engine.url.database or "").lower():
        raise SystemExit("Refusing to run on a non-test database")
    return engine.begin()


def seed():
    tag, password = uuid4().hex[:8], hash_password(PASSWORD)
    ids = {}
    with connect() as db:
        def one(sql, **params):
            return db.execute(text(sql), params).scalar_one()

        def branch(name):
            return one("INSERT INTO branches (branch_name, location, phone)"
                       " VALUES (:n, 'x', '0') RETURNING branch_id", n=f"{name}-{tag}")

        def user(name, branch_id, role="employee", wage=None):
            user_id = one(
                """INSERT INTO users (branch_id, full_name, username, password_hash, role)
                   VALUES (:b, :n, :n, :p, :r) RETURNING user_id""",
                b=branch_id, n=f"{name}-{tag}", p=password, r=role)
            if wage is not None:
                one("""INSERT INTO user_wage_history (user_id, new_wage_ils, effective_at)
                       VALUES (:u, :w, now() - interval '1 year') RETURNING history_id""",
                    u=user_id, w=wage)
            return user_id

        def session(user_id, branch_id, start, hours=None):
            record = one(
                f"""INSERT INTO attendance_records (user_id, branch_id, checked_in_at)
                    VALUES (:u, :b, {start}) RETURNING attendance_id""",
                u=user_id, b=branch_id)
            if hours is not None:
                db.execute(text(
                    """UPDATE attendance_records SET actual_hours = CAST(:h AS numeric),
                       checked_out_at = checked_in_at + CAST(:h AS numeric) * interval '1 hour'
                       WHERE attendance_id = :a"""), {"a": record, "h": hours})
            return record

        month = ("(date_trunc('month', now() AT TIME ZONE 'Asia/Hebron')"
                 " AT TIME ZONE 'Asia/Hebron')")
        north, south = branch("north"), branch("south")
        user("manager", north, "manager")
        user("deputy", north, "manager")
        user("other", south, "manager")
        worker = user("worker", north, wage="20.00")
        # A raise after the session must not change what the session pays.
        one("""INSERT INTO user_wage_history (user_id, old_wage_ils, new_wage_ils, effective_at)
               VALUES (:u, 20, 35, now()) RETURNING history_id""", u=worker)
        ids["RECORD"] = session(worker, north, f"{month} + interval '30 minutes'", "8.00")
        ids["SECOND"] = session(worker, north, f"{month} + interval '9 hours'", "6.00")
        ids["NO_WAGE"] = session(user("nowage", north), north, month, "5.00")
        ids["ZERO_WAGE"] = session(user("zero", north, wage="0.00"), north, month, "5.00")
        ids["OPEN"] = session(user("present", north, wage="20.00"), north,
                              "now() - interval '1 hour'")
        # Hebron already left summer time (UTC+2), Israel had not.
        ids["REVIEW"] = session(user("forgot", north, wage="20.00"), north,
                                "timestamptz '2026-10-24 08:00Z'")
        # Someone who became a manager keeps the sessions of before.
        promoted = user("promoted", north, wage="20.00")
        ids["OWN"] = session(promoted, north, month, "4.00")
        db.execute(text("UPDATE users SET role = 'manager' WHERE user_id = :u"), {"u": promoted})
        ids["FOREIGN"] = session(user("southern", south, wage="20.00"), south, month, "8.00")
        bulk = user("bulk", north, wage="20.00")
        for minute in range(BULK):
            session(bulk, north, f"{month} + interval '{minute} minutes'", "1.00")
        ids |= {"SOUTH": south, "BULK": BULK, "TAG": tag, "PASSWORD": PASSWORD}
    print(" ".join(f"--dart-define=E2E_{name}={value}" for name, value in ids.items()))


def verify(tag):
    with connect() as db:
        record = db.execute(text(
            """SELECT a.*, w.user_id AS worker FROM attendance_records a
               JOIN users w ON w.user_id = a.user_id
               WHERE w.username = :n ORDER BY a.attendance_id LIMIT 1"""),
            {"n": f"worker-{tag}"}).mappings().one()
        assert (record["approved_hours"], record["hourly_rate"], record["pay_amount"]) == (
            Decimal("7.00"), Decimal("20.00"), Decimal("140.00")), dict(record)
        assert record["approved_hours"] <= record["actual_hours"]
        events = db.execute(text(
            """SELECT e.*, m.username AS actor FROM user_audit_events e
               JOIN users m ON m.user_id = e.actor_user_id
               WHERE event_type IN ('attendance_hours_approved', 'attendance_hours_modified')
                 AND (changes->>'attendance_id')::int = :a ORDER BY event_id"""),
            {"a": record["attendance_id"]}).mappings().all()
        # Exactly these three: a refused change leaves no event.
        changes = [(e["event_type"], e["actor"], e["changes"]) for e in events]
        manager_id, deputy_id = events[0]["actor_user_id"], events[1]["actor_user_id"]
        assert changes == [
            ("attendance_hours_approved", f"manager-{tag}", {
                "attendance_id": record["attendance_id"],
                "approved_hours": {"old": None, "new": "7.50"},
                "pay_amount": {"old": None, "new": "150.00"},
                "hourly_rate": "20.00"}),
            ("attendance_hours_modified", f"deputy-{tag}", {
                "attendance_id": record["attendance_id"],
                "approved_hours": {"old": "7.50", "new": "6.25"},
                "pay_amount": {"old": "150.00", "new": "125.00"},
                "hourly_rate": "20.00",
                "reason": REASON,
                "previous_manager_id": manager_id}),
            ("attendance_hours_modified", f"manager-{tag}", {
                "attendance_id": record["attendance_id"],
                "approved_hours": {"old": "6.25", "new": "7.00"},
                "pay_amount": {"old": "125.00", "new": "140.00"},
                "hourly_rate": "20.00",
                "reason": FORM_REASON,
                "previous_manager_id": deputy_id}),
        ], changes
        assert all((e["target_user_id"], e["branch_id"]) == (record["worker"], record["branch_id"])
                   for e in events)
        assert record["approved_by_user_id"] == manager_id != deputy_id
        now = db.execute(text("SELECT now()")).scalar_one()
        assert (record["checked_out_at"] < events[0]["created_at"] < events[1]["created_at"]
                < events[2]["created_at"]
                <= record["approved_at"] <= now)
        wages = db.execute(text(
            """SELECT old_wage_ils, new_wage_ils FROM user_wage_history
               WHERE user_id = :u ORDER BY effective_at"""), {"u": record["worker"]}).all()
        assert [tuple(w) for w in wages] == [
            (None, Decimal("20.00")), (Decimal("20.00"), Decimal("35.00"))]
        untouched = db.execute(text(
            """SELECT u.username, a.approved_hours FROM attendance_records a
               JOIN users u USING (user_id)
               WHERE u.username IN (:own, :foreign, :nowage)"""),
            {"own": f"promoted-{tag}", "foreign": f"southern-{tag}",
             "nowage": f"nowage-{tag}"}).all()
        assert len(untouched) == 3 and all(hours is None for _, hours in untouched)
        print("VERIFIED approval 7.50 -> 6.25 -> 7.00 of", record["actual_hours"], "h, pay",
              record["pay_amount"], "at", record["hourly_rate"])
        for event in events:
            print("  audit:", event["actor"], event["changes"], event["created_at"])


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else verify(sys.argv[2])
