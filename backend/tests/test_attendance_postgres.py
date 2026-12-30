"""PostgreSQL tests of the attendance and pay rules that the database enforces.

Uses the databases and fixtures of test_transfer_idempotency_postgres.py. Statements
run as finex_app, the role of the API account, unless a test says otherwise. Wages,
approvals and corrections are written as the owner, to test the rules of the trigger; what
the API account itself can do is tested in test_attendance_security_postgres.py.
The migration test works on a temporary copy of the test database.
"""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.models.user import User
from app.services import attendance_service
from app.services.attendance_qr_service import current_code
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    TEST_DB_URL,
    app_engine,
    engine,
    env,
    pytestmark,
)

BACKEND = Path(__file__).resolve().parents[1]
PREVIOUS, REVISION = "c5e1f8a2d394", "d8f4b6a1c357"
START = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
FINANCIAL_TABLES = (
    "accounts", "accounting_valuation_rates", "cashboxes", "cashbox_transactions",
    "cashbox_journal_links", "journal_entries", "journal_entry_lines", "transactions",
    "transaction_items", "transfer_details", "expenses", "customer_currency_balances",
    "customer_ledger_entries", "customer_vouchers", "exchange_rates",
)


def fingerprint(conn):
    return {
        table: tuple(conn.execute(text(
            f"SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), ''))"
            f" FROM public.{table} t")).one())
        for table in FINANCIAL_TABLES
    }


@pytest.fixture
def staff(env, engine):  # noqa: F811
    """One manager per branch (from env) and employees paid 20.00 ILS an hour."""
    def owner(sql, **params):
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def run(sql, **params):
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL ROLE finex_app"))
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def row(attendance_id):
        with engine.connect() as conn:
            return conn.execute(text(
                "SELECT * FROM attendance_records WHERE attendance_id = :a"),
                {"a": attendance_id}).one()

    def employee(branch_id):
        name = f"att-{uuid4().hex[:10]}"
        user_id = owner(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role)
               VALUES (:b, :n, :n, 'x', 'employee') RETURNING user_id""", b=branch_id, n=name)
        wage(user_id, "20.00", START - timedelta(days=30))
        return SimpleNamespace(user_id=user_id, branch_id=branch_id)

    def wage(user_id, amount, effective_at):
        owner("""INSERT INTO user_wage_history (user_id, new_wage_ils, effective_at)
                 VALUES (:u, :w, :e)""", u=user_id, w=Decimal(amount), e=effective_at)

    def check_in(who, at=START, branch_id=None):
        return run("""INSERT INTO attendance_records (user_id, branch_id, checked_in_at)
                      VALUES (:u, :b, :t) RETURNING attendance_id""",
                   u=who.user_id, b=branch_id or who.branch_id, t=at)

    def check_out(attendance_id, hours="8.00"):
        run("""UPDATE attendance_records SET actual_hours = CAST(:h AS numeric),
                   checked_out_at = checked_in_at + CAST(:h AS numeric) * interval '1 hour'
               WHERE attendance_id = :a""", a=attendance_id, h=hours)

    def write_event_and(kind, actor_id, record, changes, sql, **params):
        with engine.begin() as conn:
            conn.execute(text(
                """INSERT INTO user_audit_events
                       (event_type, actor_user_id, target_user_id, branch_id, changes)
                   VALUES (:k, :m, :u, :b, CAST(:c AS jsonb))"""),
                {"k": kind, "m": actor_id, "u": record.user_id, "b": record.branch_id,
                 "c": json.dumps({"attendance_id": record.attendance_id} | changes)})
            conn.execute(text(sql), params | {"a": record.attendance_id})

    def approve(attendance_id, manager, hours="8.00"):
        record = row(attendance_id)
        old = record.approved_hours
        write_event_and(
            "attendance_hours_approved" if old is None else "attendance_hours_modified",
            manager.user_id, record,
            {"approved_hours": {"old": old and str(old), "new": hours},
             "reason": "Checked again"},
            """UPDATE attendance_records SET approved_hours = :h,
                   approved_by_user_id = :m, approved_at = clock_timestamp()
               WHERE attendance_id = :a""", m=manager.user_id, h=Decimal(hours))

    def event(attendance_id, who, kind="check_in", window=None, request=None, branch_id=None):
        return run(
            """INSERT INTO attendance_events (attendance_record_id, user_id, branch_id,
                   event_type, occurred_at, qr_window, client_request_id)
               VALUES (:a, :u, :b, :k, :t, :w, :r) RETURNING event_id""",
            a=attendance_id, u=who.user_id, b=branch_id or who.branch_id, k=kind, t=START,
            w=window or uuid4().int % 10**15 + 1, r=request or uuid4())

    def correct(attendance_id, manager, start=None, end=None, hours=None, **event):
        """A correction with its audit event; [event] replaces parts of the audit event."""
        record = row(attendance_id)
        start, end = start or record.checked_in_at, end or record.checked_out_at
        if hours is None:
            hours = round(Decimal(str((end - start).total_seconds())) / 3600, 2)
        changes = {
            "attendance_id": attendance_id,
            "checked_in_at": {"old": record.checked_in_at.isoformat(),
                              "new": start.isoformat()},
            "checked_out_at": {"old": record.checked_out_at and
                               record.checked_out_at.isoformat(),
                               "new": end.isoformat()},
            "reason": "Forgot to scan",
        } | event.pop("changes", {})
        values = {"k": "attendance_time_corrected", "m": manager.user_id,
                  "u": record.user_id, "b": record.branch_id} | event
        with engine.begin() as conn:
            conn.execute(text(
                """INSERT INTO user_audit_events
                       (event_type, actor_user_id, target_user_id, branch_id, changes)
                   VALUES (:k, :m, :u, :b, CAST(:c AS jsonb))"""),
                values | {"c": json.dumps(changes)})
            conn.execute(text(
                """UPDATE attendance_records
                   SET checked_in_at = :i, checked_out_at = :o, actual_hours = :h
                   WHERE attendance_id = :a"""),
                {"i": start, "o": end, "h": hours, "a": attendance_id})

    env.owner, env.run, env.row, env.wage = owner, run, row, wage
    env.correct_db = correct
    env.new_employee, env.check_in, env.check_out = employee, check_in, check_out
    env.approve, env.event = approve, event
    env.employee = employee(env.sender.branch_id)
    env.colleague = employee(env.sender.branch_id)
    env.manager, env.other_manager = env.sender, env.receiver
    return env


def refused(match, call, *args, **kwargs):
    with pytest.raises(DBAPIError, match=match):
        call(*args, **kwargs)


def test_new_session_is_open_and_pending(staff):
    record = staff.row(staff.check_in(staff.employee))
    assert (record.status, record.approval_status) == ("open", "pending")
    assert record.branch_id == staff.employee.branch_id
    assert (record.hourly_rate, record.pay_amount, record.currency_code) == (None,) * 3


def test_session_records_check_in_and_check_out_events(staff):
    session = staff.check_in(staff.employee)
    staff.event(session, staff.employee, "check_in")
    staff.check_out(session)
    staff.event(session, staff.employee, "check_out")

    assert staff.row(session).status == "closed"
    refused("uq_attendance_event_record_type",
            staff.event, session, staff.employee, "check_out")
    refused("ck_attendance_event_type", staff.event, session, staff.employee, "break")


def test_one_open_session_per_employee_even_concurrently(staff):
    barrier = Barrier(4)

    def attempt(_):
        barrier.wait(timeout=10)
        try:
            return staff.check_in(staff.employee)
        except DBAPIError as error:
            return error

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, range(4)))
    errors = [r for r in results if isinstance(r, DBAPIError)]
    assert len(errors) == 3
    assert all("uq_attendance_open_user" in str(e) for e in errors)
    staff.check_in(staff.colleague)


def test_client_request_is_recorded_once(staff):
    request = uuid4()
    staff.event(staff.check_in(staff.employee), staff.employee, request=request)
    other = staff.check_in(staff.colleague)
    refused("uq_attendance_event_client_request",
            staff.event, other, staff.colleague, request=request)


def test_qr_window_is_shared_by_employees_but_used_once_by_each(staff):
    window = uuid4().int % 10**15 + 1
    session = staff.check_in(staff.employee)
    staff.event(session, staff.employee, window=window)
    staff.event(staff.check_in(staff.colleague), staff.colleague, window=window)
    refused("uq_attendance_event_user_window",
            staff.event, session, staff.employee, "check_out", window=window)


def test_events_cannot_be_changed(staff):
    event = staff.event(staff.check_in(staff.employee), staff.employee)
    for sql in ("UPDATE attendance_events SET occurred_at = now() WHERE event_id = :e",
                "DELETE FROM attendance_events WHERE event_id = :e"):
        refused("permission denied", staff.run, sql, e=event)
        # Not even by the owner of the table.
        refused("cannot be changed or deleted", staff.owner, sql, e=event)
    refused("cannot be changed or deleted", staff.owner, "TRUNCATE attendance_events")


def test_attendance_stays_in_the_employees_branch(staff):
    foreign = staff.other_manager.branch_id
    refused("branch of an active employee",
            staff.check_in, staff.employee, branch_id=foreign)
    session = staff.check_in(staff.employee)
    refused("fk_attendance_event_record",
            staff.event, session, staff.employee, branch_id=foreign)
    refused("fk_attendance_event_record", staff.event, session, staff.colleague)

    staff.owner("UPDATE users SET is_active = false WHERE user_id = :u",
                u=staff.colleague.user_id)
    refused("branch of an active employee", staff.check_in, staff.colleague)


def test_only_a_manager_of_the_branch_approves(staff):
    session = staff.check_in(staff.employee)
    refused("closed session", staff.approve, session, staff.manager)
    staff.check_out(session)
    for actor in (staff.other_manager, staff.colleague, staff.employee):
        refused("Only another manager of the branch", staff.approve, session, actor)

    own = staff.check_in(staff.manager)
    staff.check_out(own)
    refused("Only another manager of the branch", staff.approve, own, staff.manager)

    # After a transfer the session still belongs to the branch it was worked in.
    staff.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=staff.other_manager.branch_id, u=staff.employee.user_id)
    refused("Only another manager of the branch", staff.approve, session, staff.other_manager)
    staff.approve(session, staff.manager)
    assert staff.row(session).branch_id == staff.manager.branch_id


def test_approval_freezes_wage_and_currency(staff):
    session = staff.check_in(staff.employee)
    staff.check_out(session, "8.25")
    staff.wage(staff.employee.user_id, "35.00", START + timedelta(hours=1))
    staff.approve(session, staff.manager, "8.25")

    record = staff.row(session)
    assert (record.hourly_rate, record.pay_amount, record.currency_code) == (
        Decimal("20.00"), Decimal("165.00"), "ILS")
    assert (record.approval_status, record.approved_by_user_id) == (
        "approved", staff.manager.user_id)

    # A wage registered later, even with an earlier start, never changes the approval.
    staff.wage(staff.employee.user_id, "99.00", START - timedelta(hours=1))
    assert staff.row(session) == record
    staff.approve(session, staff.manager, "8.00")
    record = staff.row(session)
    assert (record.hourly_rate, record.pay_amount) == (Decimal("20.00"), Decimal("160.00"))
    assert record.actual_hours == Decimal("8.25")

    refused("closed session", staff.owner,
            "UPDATE attendance_records SET approved_hours = NULL WHERE attendance_id = :a",
            a=session)
    for column, value in (("hourly_rate", "1"), ("pay_amount", "1"), ("currency_code", "'USD'")):
        sql = f"UPDATE attendance_records SET {column} = {value} WHERE attendance_id = :a"
        refused("permission denied", staff.run, sql, a=session)
        refused("Pay is set only", staff.owner, sql, a=session)


def test_pay_is_rounded_half_up_and_needs_a_wage(staff):
    worker = staff.new_employee(staff.manager.branch_id)
    staff.wage(worker.user_id, "20.50", START - timedelta(days=1))
    session = staff.check_in(worker)
    staff.check_out(session, "0.01")
    staff.approve(session, staff.manager, "0.01")
    assert staff.row(session).pay_amount == Decimal("0.21")  # 0.205

    early = staff.check_in(staff.employee, at=START - timedelta(days=60))
    staff.check_out(early)
    refused("no hourly wage", staff.approve, early, staff.manager)


def test_wage_history_is_append_only_and_unambiguous(staff):
    user = staff.employee.user_id
    staff.wage(user, "25.00", START)
    refused("uq_user_wage_history_effective", staff.wage, user, "30.00", START)
    refused("ck_user_wage_history_new_nonnegative", staff.wage, user, "-1", START + timedelta(1))
    refused("permission denied", staff.run,
            "UPDATE user_wage_history SET new_wage_ils = 1 WHERE user_id = :u", u=user)
    refused("permission denied", staff.run,
            "DELETE FROM user_wage_history WHERE user_id = :u", u=user)
    assert staff.scalar("SELECT array_agg(new_wage_ils ORDER BY effective_at)"
                        " FROM user_wage_history WHERE user_id = :u", u=user) == [
        Decimal("20.00"), Decimal("25.00")]


def test_session_under_review(staff):
    session = staff.check_in(staff.employee)
    staff.run("UPDATE attendance_records SET status = 'needs_review' WHERE attendance_id = :a",
              a=session)
    record = staff.row(session)
    assert (record.status, record.checked_out_at) == ("needs_review", None)
    refused("closed session", staff.approve, session, staff.manager)
    refused("cannot be reopened", staff.run,
            "UPDATE attendance_records SET status = 'open' WHERE attendance_id = :a", a=session)
    refused("must be closed", staff.run,
            "UPDATE attendance_records SET status = 'closed' WHERE attendance_id = :a", a=session)

    staff.check_in(staff.employee, at=START + timedelta(days=1))  # the next day is not blocked
    refused("needs the audit event", staff.check_out, session, "9.00")
    staff.correct_db(session, staff.manager, end=START + timedelta(hours=9))
    staff.approve(session, staff.manager, "9.00")
    assert staff.row(session).pay_amount == Decimal("180.00")


def test_recorded_times_cannot_be_rewritten(staff):
    session = staff.check_in(staff.employee)
    staff.check_out(session)
    refused("needs the audit event", staff.check_out, session, "9.00")
    refused("must equal the corrected times", staff.owner,
            """UPDATE attendance_records SET checked_in_at = checked_in_at - interval '1 hour'
               WHERE attendance_id = :a""", a=session)
    refused("cannot be changed", staff.owner,
            "UPDATE attendance_records SET branch_id = :b WHERE attendance_id = :a",
            a=session, b=staff.other_manager.branch_id)
    refused("permission denied", staff.run,
            "DELETE FROM attendance_records WHERE attendance_id = :a", a=session)
    refused("starts open", staff.run,
            """INSERT INTO attendance_records (user_id, branch_id, approved_hours)
               VALUES (:u, :b, 8)""", u=staff.colleague.user_id, b=staff.colleague.branch_id)


def test_display_device_stores_only_a_hash(staff):
    insert = """INSERT INTO attendance_display_devices
                    (branch_id, device_name, token_hash, created_by_user_id)
                VALUES (:b, 'Entrance', :h, :u) RETURNING device_id"""
    who = {"b": staff.manager.branch_id, "u": staff.manager.user_id}
    refused("ck_attendance_device_token_hash", staff.run, insert, h="plain-token", **who)
    device = staff.run(insert, h=uuid4().hex * 2, **who)
    staff.run("UPDATE attendance_display_devices SET revoked_at = now() WHERE device_id = :d",
              d=device)
    refused("permission denied", staff.run,
            "UPDATE attendance_display_devices SET branch_id = 1 WHERE device_id = :d", d=device)


def test_attendance_service_works_as_the_api_role(staff, monkeypatch):  # noqa: F811
    """The whole cycle in the service, with only the privileges of finex_app."""
    def call(function, **kwargs):
        with staff.Session() as db:
            db.connection().execute(text("SET LOCAL ROLE finex_app"))
            return function(db, **kwargs)

    def scan(at):
        monkeypatch.setattr(attendance_service, "server_now", lambda: at)
        return call(attendance_service.scan, user_id=staff.employee.user_id,
                    qr_payload=current_code(at)["qr_payload"], client_request_id=uuid4())

    session = scan(START)["attendance"]["attendance_id"]
    assert scan(START + timedelta(hours=8))["event_type"] == "check_out"
    with staff.Session() as db:
        manager = db.get(User, staff.manager.user_id)
    call(attendance_service.approve, attendance_id=session,
         approved_hours=Decimal("8.00"), actor=manager, ip_address=None)
    record = staff.row(session)
    assert (record.status, record.approval_status) == ("closed", "approved")
    assert (record.hourly_rate, record.pay_amount) == (Decimal("20.00"), Decimal("160.00"))


def test_attendance_leaves_financial_data_unchanged(staff, engine):  # noqa: F811
    with engine.connect() as conn:
        before = fingerprint(conn)
    session = staff.check_in(staff.employee)
    staff.event(session, staff.employee)
    staff.check_out(session)
    staff.event(session, staff.employee, "check_out")
    staff.approve(session, staff.manager)
    with engine.connect() as conn:
        assert fingerprint(conn) == before


def _alembic(url, *command, fails=None):
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND.parent / "alembic.ini"), *command],
        cwd=BACKEND, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)},
    )
    if fails:
        assert result.returncode != 0 and fails in result.stderr
    else:
        assert result.returncode == 0, result.stderr


def test_migration_down_and_up_keeps_existing_data(staff, engine):  # noqa: F811
    session = staff.check_in(staff.employee)
    staff.event(session, staff.employee)

    name = f"finex_migration_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT",
                          poolclass=NullPool)
    # CREATE DATABASE needs the source without connections.
    engine.dispose()
    staff.Session.kw["bind"].dispose()
    copy = create_engine(url, poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", PREVIOUS, fails="downgrade refused")

        # Later migrations may add accounts of their own, and take them back here.
        _alembic(url, "downgrade", "f4b9d2e6a815")

        # Only in the copy: drop the attendance rows, then downgrade an unused schema.
        with copy.begin() as conn:
            conn.execute(text("ALTER TABLE attendance_events DISABLE TRIGGER USER"))
            for table in ("attendance_events", "attendance_display_devices",
                          "attendance_records"):
                conn.execute(text(f"DELETE FROM {table}"))
            financial = fingerprint(conn)
            wages = conn.execute(text("SELECT * FROM user_wage_history ORDER BY 1")).all()
        _alembic(url, "downgrade", PREVIOUS)

        # Rows as the previous version wrote them: open, closed and approved.
        with copy.begin() as conn:
            for user, out, hours in ((staff.employee, None, None),
                                     (staff.colleague, START + timedelta(hours=8), None),
                                     (staff.colleague, START + timedelta(hours=9), "9.00")):
                conn.execute(text(
                    """INSERT INTO attendance_records (user_id, branch_id, checked_in_at,
                           checked_out_at, actual_hours, approved_hours)
                       VALUES (:u, :b, :i, :o, 8, :h)"""),
                    {"u": user.user_id, "b": user.branch_id, "i": START, "o": out, "h": hours})
            old = conn.execute(text("SELECT * FROM attendance_records ORDER BY 1")).all()
        _alembic(url, "upgrade", REVISION)
        with copy.connect() as conn:
            new = conn.execute(text("SELECT * FROM attendance_records ORDER BY 1")).all()
            assert [tuple(n[:len(o)]) for n, o in zip(new, old, strict=True)] == [
                tuple(o) for o in old]
            assert [(r.status, r.approval_status, r.pay_amount) for r in new] == [
                ("open", "pending", None), ("closed", "pending", None),
                ("closed", "approved", None)]
        _alembic(url, "downgrade", PREVIOUS)
        with copy.connect() as conn:
            assert conn.execute(text("SELECT * FROM attendance_records ORDER BY 1")).all() == old
            assert conn.execute(text("SELECT * FROM user_wage_history ORDER BY 1")).all() == wages
            assert fingerprint(conn) == financial
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
