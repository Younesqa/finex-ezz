"""PostgreSQL tests of the audited correction of attendance times.

The first part goes through HTTP with real access tokens, the second one writes as
the owner, to test the rules of the trigger. Migration tests use temporary databases.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from jose import jwt
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.security import ALGORITHM, create_access_token
from app.services import attendance_service
from tests.test_attendance_api_postgres import (  # noqa: F401
    HOUR,
    MINUTE,
    START,
    assert_refused,
    run_together,
    two_branches,
    world,
)
from tests.test_attendance_postgres import (  # noqa: F401
    _alembic,
    fingerprint,
    refused,
    staff,
)
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

REVISION, PREVIOUS = "e7a9c2d5f468", "d8f4b6a1c357"
REASON = "نسي الموظف تسجيل الدوام"
END = START + 8 * HOUR


def correct(world, record, manager, start=None, end=None, reason=REASON, **extra):  # noqa: F811
    body = {"reason": reason, **extra}
    if start:
        body["checked_in_at"] = start.isoformat()
    if end:
        body["checked_out_at"] = end.isoformat()
    return world.call("PATCH", f"/{record}/correction", manager, body)


def corrections(world, record):  # noqa: F811
    return world.audit(record, "attendance_time_corrected")


def assert_consistent(world, *people):  # noqa: F811
    for who in people:
        assert world.scalar(
            """SELECT count(*) FROM attendance_records a JOIN attendance_records b
                 ON a.user_id = b.user_id AND a.attendance_id < b.attendance_id
                AND a.checked_in_at < coalesce(b.checked_out_at, 'infinity')
                AND b.checked_in_at < coalesce(a.checked_out_at, 'infinity')
               WHERE a.user_id = :u""", u=who.user_id) == 0
        assert world.scalar(
            """SELECT count(*) FROM attendance_records
               WHERE user_id = :u AND approved_hours > actual_hours""", u=who.user_id) == 0


# Through the API


@pytest.mark.parametrize("start, end, hours", [
    (START - HOUR, None, "9.00"),
    (None, END + timedelta(minutes=20), "8.33"),
    (START + HOUR, END - HOUR, "6.00"),
])
def test_closed_session_is_corrected_and_paid(world, engine, start, end, hours):  # noqa: F811
    record = world.session(world.employee)
    world.now += HOUR
    before = world.row(record)
    with engine.connect() as conn:
        financial = fingerprint(conn)
        scans = conn.execute(text("SELECT * FROM attendance_events ORDER BY 1")).all()

    fixed = correct(world, record, world.manager, start, end)
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["status"], fixed.json()["actual_hours"]) == ("closed", hours)
    after = world.row(record)
    assert (after.checked_in_at, after.checked_out_at) == (start or START, end or END)
    assert (after.user_id, after.branch_id) == (before.user_id, before.branch_id)

    (entry,) = corrections(world, record)
    assert (entry.actor_user_id, entry.target_user_id, entry.branch_id) == (
        world.manager.user_id, world.employee.user_id, world.manager.branch_id)
    assert entry.changes == {
        "attendance_id": record,
        "checked_in_at": {"old": START.isoformat(), "new": (start or START).isoformat()},
        "checked_out_at": {"old": END.isoformat(), "new": (end or END).isoformat()},
        "actual_hours": {"old": "8.00", "new": hours},
        "status": {"old": "closed", "new": "closed"},
        "reason": REASON,
    }

    above = str(Decimal(hours) + Decimal("0.01"))
    assert_refused(world.approve_http(record, world.manager, above), 409, "تتجاوز")
    paid = world.approve_http(record, world.manager, hours).json()
    assert Decimal(paid["earned_ils"]) == Decimal(hours) * 20
    with engine.connect() as conn:
        assert fingerprint(conn) == financial
        assert conn.execute(text("SELECT * FROM attendance_events ORDER BY 1")).all() == scans


def test_session_under_review_is_corrected_and_closed(world):  # noqa: F811
    record = world.scan(world.employee).json()["attendance"]["attendance_id"]
    world.now += 20 * HOUR
    assert_refused(correct(world, record, world.manager, start=START - HOUR), 409, "الانصراف")
    assert world.row(record).status == "open"  # refused as a whole
    fixed = correct(world, record, world.manager, START - HOUR, END)
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["status"], fixed.json()["actual_hours"]) == ("closed", "9.00")
    (entry,) = corrections(world, record)
    assert entry.changes["checked_out_at"] == {"old": None, "new": END.isoformat()}
    assert entry.changes["status"] == {"old": "needs_review", "new": "closed"}


def test_times_must_be_ordered_past_and_different(world):  # noqa: F811
    record = world.session(world.employee)
    before = world.row(record)
    for start, end, message in (
        (END, None, "بعد"), (END + MINUTE, None, "بعد"), (None, START, "بعد"),
        (END, START, "بعد"), (START, END, "مطابقة"),
        (None, world.now + MINUTE, "المستقبل"),
        (world.now + MINUTE, world.now + HOUR, "المستقبل"),
    ):
        assert_refused(correct(world, record, world.manager, start, end), 409, message)
    assert world.row(record) == before and corrections(world, record) == []


def test_database_clock_decides_and_the_audit_event_is_rolled_back(world):  # noqa: F811
    """The clock of the API is wrong: only the database notices the future time."""
    record = world.session(world.employee)
    before = world.row(record)
    world.now += timedelta(days=4000)
    assert_refused(correct(world, record, world.manager, end=world.now - HOUR), 409, "حدّث")
    assert world.row(record) == before and corrections(world, record) == []


def test_correction_without_a_verified_actor_is_refused(world, monkeypatch):  # noqa: F811
    record = world.session(world.employee)
    before = world.row(record)
    monkeypatch.setattr(attendance_service, "act_as", lambda *args: None)
    assert_refused(correct(world, record, world.manager, end=END - HOUR), 403)
    assert world.row(record) == before


def test_input_is_validated(world):  # noqa: F811
    record = world.session(world.employee)
    end = END - HOUR
    for reason in ("", "    ", "a b", "12345678", "x" * 501):
        assert correct(world, record, world.manager, end=end, reason=reason).status_code == 422
    path = f"/{record}/correction"
    for body in (
        {"reason": REASON}, {"checked_out_at": end.isoformat()},
        {"reason": REASON, "checked_out_at": "2026-12-20T12:00:00"},  # no time zone
        {"reason": REASON, "checked_in_at": "0001-01-01T00:00:00+14:00"},
        {"reason": REASON, "checked_out_at": "9999-12-31T23:59:59-14:00"},
    ):
        assert world.call("PATCH", path, world.manager, body).status_code == 422
    assert corrections(world, record) == []


def test_open_and_approved_sessions_are_not_corrected(world):  # noqa: F811
    record = world.scan(world.employee).json()["attendance"]["attendance_id"]
    world.now += HOUR
    assert_refused(correct(world, record, world.manager, end=world.now), 409, "مفتوحاً")
    world.now = END
    world.scan(world.employee)
    assert world.approve_http(record, world.manager).status_code == 200
    approved = world.row(record)
    for start, end in ((START - HOUR, None), (None, END - HOUR), (START - HOUR, END - HOUR)):
        assert_refused(correct(world, record, world.manager, start, end), 409, "اعتماد")
    world.wage(world.employee.user_id, "99.00", START - HOUR)
    assert world.row(record) == approved and corrections(world, record) == []


def test_wage_follows_the_corrected_check_in_until_approval(world):  # noqa: F811
    world.wage(world.employee.user_id, "30.00", START - 30 * MINUTE)
    record = world.session(world.employee)
    assert correct(world, record, world.manager, start=START - HOUR).status_code == 200
    paid = world.approve_http(record, world.manager, "9.00").json()
    assert (paid["hourly_wage_ils"], paid["earned_ils"]) == ("20.00", "180.00")


def test_overlap_with_closed_open_and_forgotten_sessions(world):  # noqa: F811
    first = world.session(world.employee)              # 0-8
    world.now += 2 * HOUR
    second = world.session(world.employee, hours=2)    # 10-12
    world.now += 2 * HOUR
    third = world.scan(world.employee).json()["attendance"]["attendance_id"]  # 14-, open
    world.now += HOUR

    def at(hours):
        return START + hours * HOUR

    for record, start, end in (
        (first, None, at(11)), (first, None, at(13)), (first, at(10), at(12)),
        (first, at(10.5), at(11)), (second, at(7), None), (second, at(-1), None),
        (second, None, at(14.5)), (first, at(12.5), at(14.5)),
    ):
        assert_refused(correct(world, record, world.manager, start, end), 409, "يتداخل")
    assert corrections(world, first) == corrections(world, second) == []
    # Touching the neighbours is not an overlap.
    assert correct(world, second, world.manager, at(8), at(14)).status_code == 200

    # Forgotten: it still counts as going on, so what follows it waits for its correction.
    world.now = at(31)
    fourth = world.session(world.employee, hours=2)    # 31-33
    assert world.row(third).status == "needs_review"
    assert_refused(correct(world, fourth, world.manager, end=at(32)), 409, "أولاً")
    assert correct(world, third, world.manager, end=at(20)).status_code == 200
    assert correct(world, fourth, world.manager, end=at(32)).status_code == 200
    # Other employees do not matter.
    other = world.new_employee(world.manager.branch_id)
    world.now = at(40)
    theirs = world.session(other, hours=1)
    assert correct(world, theirs, world.manager, start=at(1)).status_code == 200
    assert_consistent(world, world.employee, other)


def test_only_managers_of_the_branch_correct(world, two_branches):  # noqa: F811
    home, away = two_branches
    records = [world.session(side.employee) for side in two_branches]
    end = START + HOUR
    for (own, foreign), (mine, theirs) in (
        ((home, away), records), ((away, home), records[::-1]),
    ):
        before = world.row(theirs)
        assert_refused(correct(world, theirs, own.manager, end=end), 404)
        assert world.row(theirs) == before
        assert_refused(correct(world, mine, own.employee, end=end), 403)
        early = world.row(mine).checked_in_at
        assert correct(world, mine, own.manager, end=early + HOUR).status_code == 200
        world.owner("UPDATE users SET is_active = false WHERE user_id = :u",
                    u=own.manager.user_id)
        assert_refused(correct(world, mine, own.manager, end=early + 2 * HOUR), 401)
        world.owner("UPDATE users SET is_active = true WHERE user_id = :u",
                    u=own.manager.user_id)


def test_request_cannot_name_the_actor(world):  # noqa: F811
    record = world.session(world.employee)
    end = END - HOUR
    for field in ("actor_user_id", "user_id", "branch_id", "approved_by_user_id"):
        forged = correct(world, record, world.manager, end=end,
                         **{field: world.other_manager.user_id})
        assert forged.status_code == 422, field

    def patch(token, **headers):
        return world.http.patch(
            f"/api/attendance/{record}/correction?actor_user_id={world.other_manager.user_id}",
            json={"reason": REASON, "checked_out_at": end.isoformat()},
            headers={"Authorization": f"Bearer {token}", **headers})

    session = world.owner(
        """INSERT INTO auth_sessions (user_id, expires_at)
           VALUES (:u, now() + interval '1 day') RETURNING session_id""",
        u=world.employee.user_id)
    # A token that names the manager: with the employee's session, or signed elsewhere.
    borrowed = create_access_token(world.manager.user_id, "manager", 0, session)
    claims = jwt.get_unverified_claims(borrowed)
    foreign = jwt.encode(claims, "another-key-" * 4, algorithm=ALGORITHM)
    assert patch(borrowed).status_code == patch(foreign).status_code == 401
    # The employee's own token, whatever role it claims.
    own = create_access_token(world.employee.user_id, "manager", 0, session)
    assert patch(own, **{"X-User-Id": str(world.manager.user_id)}).status_code == 403
    assert corrections(world, record) == []

    assert correct(world, record, world.manager, end=end).status_code == 200
    (entry,) = corrections(world, record)
    assert entry.actor_user_id == world.manager.user_id


# Concurrency


@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_corrections_of_neighbours_never_overlap(world, attempt):  # noqa: F811
    first = world.session(world.employee)              # 0-8
    world.now += 4 * HOUR
    second = world.session(world.employee, hours=4)    # 12-16
    results = run_together([
        lambda: correct(world, first, world.manager, end=START + 11 * HOUR),
        lambda: correct(world, second, world.manager, start=START + 9 * HOUR),
        lambda: correct(world, first, world.manager, end=START + 10.5 * HOUR),
        lambda: correct(world, second, world.manager, start=START + 9.5 * HOUR),
    ])
    assert {r.status_code for r in results} == {200, 409}, [r.text for r in results]
    assert_consistent(world, world.employee)
    accepted = sum(r.status_code == 200 for r in results)
    assert len(corrections(world, first)) + len(corrections(world, second)) == accepted


@pytest.mark.parametrize("attempt", range(3))
def test_correction_races_with_approval(world, attempt):  # noqa: F811
    record = world.session(world.employee)
    fixed, approved = run_together([
        lambda: correct(world, record, world.manager, end=END - 4 * HOUR),
        lambda: world.approve_http(record, world.manager, "8.00")])
    # Whoever came first, the other one was judged by the new state.
    assert sorted((fixed.status_code, approved.status_code)) == [200, 409]
    assert_consistent(world, world.employee)


@pytest.mark.parametrize("attempt", range(3))
def test_correction_races_with_scans(world, attempt):  # noqa: F811
    record = world.session(world.employee)
    world.now += HOUR
    for kind in ("check_in", "check_out"):
        end = world.now - MINUTE * (30 if kind == "check_in" else 60)
        scan, fixed = run_together([
            lambda: world.scan(world.employee),
            lambda: correct(world, record, world.manager, end=end)])
        assert (scan.status_code, scan.json()["event_type"]) == (200, kind), scan.text
        assert fixed.status_code in (200, 409), fixed.text
        assert_consistent(world, world.employee)
        world.now += HOUR


def test_database_serializes_corrections_of_one_employee(staff, engine):  # noqa: F811
    """The second one waits for the first and then sees its times, without the API."""
    first = staff.check_in(staff.employee)
    staff.check_out(first)
    second = staff.check_in(staff.employee, at=START + 12 * HOUR)
    staff.check_out(second, "4.00")
    with ThreadPoolExecutor(1) as pool, engine.connect() as conn:
        with conn.begin():
            end = START + 11 * HOUR
            conn.execute(text(
                """INSERT INTO user_audit_events
                       (event_type, actor_user_id, target_user_id, branch_id, changes)
                   VALUES ('attendance_time_corrected', :m, :u, :b, CAST(:c AS jsonb))"""),
                {"m": staff.manager.user_id, "u": staff.employee.user_id,
                 "b": staff.manager.branch_id, "c": json.dumps({
                     "attendance_id": first, "reason": "Forgot to scan",
                     "checked_in_at": {"old": START.isoformat(), "new": START.isoformat()},
                     "checked_out_at": {"old": END.isoformat(), "new": end.isoformat()}})})
            conn.execute(text(
                """UPDATE attendance_records SET checked_out_at = :o, actual_hours = 11
                   WHERE attendance_id = :a"""), {"o": end, "a": first})
            waiting = pool.submit(staff.correct_db, second, staff.manager,
                                  START + 9 * HOUR)
            with pytest.raises(TimeoutError):
                waiting.result(timeout=1)
        with pytest.raises(DBAPIError, match="overlap another session"):
            waiting.result(timeout=10)


# The database, whatever the API does


def test_database_accepts_only_the_matching_audit_event(staff):  # noqa: F811
    record = staff.check_in(staff.employee)
    staff.check_out(record)
    before, end = staff.row(record), END - HOUR
    other = staff.check_in(staff.colleague)
    second_manager = staff.owner(
        """INSERT INTO users (branch_id, full_name, username, password_hash, role, is_active)
           VALUES (:b, :n, :n, 'x', 'manager', false) RETURNING user_id""",
        b=staff.manager.branch_id, n=f"off-{uuid4().hex[:8]}")

    def forged(**event):
        refused("needs the audit event", staff.correct_db, record, staff.manager,
                end=end, **event)
        assert staff.row(record) == before
        assert staff.scalar("SELECT count(*) FROM user_audit_events WHERE target_user_id = :u",
                            u=staff.employee.user_id) == 0

    for actor in (staff.other_manager.user_id, staff.employee.user_id,
                  staff.colleague.user_id, second_manager, None):
        forged(m=actor)
    forged(k="attendance_hours_approved")
    forged(u=staff.colleague.user_id)
    forged(b=staff.other_manager.branch_id)
    old, new = START.isoformat(), end.isoformat()
    wrong = (START + MINUTE).isoformat()
    for changes in (
        {"attendance_id": other}, {"reason": "  a b  "}, {"reason": None},
        {"checked_in_at": {"old": wrong, "new": old}}, {"checked_in_at": None},
        {"checked_out_at": {"old": END.isoformat(), "new": wrong}},
        {"checked_out_at": {"old": wrong, "new": new}}, {"checked_out_at": {"new": new}},
    ):
        forged(changes=changes)


def test_missing_old_check_out_cannot_be_left_out_of_the_event(staff):  # noqa: F811
    record = staff.check_in(staff.employee)
    staff.run("UPDATE attendance_records SET status = 'needs_review' WHERE attendance_id = :a",
              a=record)
    refused("needs the audit event", staff.correct_db, record, staff.manager, end=END,
            changes={"checked_out_at": {"new": END.isoformat()}})
    staff.correct_db(record, staff.manager, end=END)
    assert staff.row(record).status == "closed"


def test_committed_event_cannot_be_used_again(staff):  # noqa: F811
    record = staff.check_in(staff.employee)
    staff.check_out(record)
    staff.correct_db(record, staff.manager, end=END - HOUR)
    staff.correct_db(record, staff.manager, end=END)
    # The first event describes exactly this change, but belongs to another transaction.
    refused("needs the audit event", staff.check_out, record, "7.00")


def test_manager_cannot_correct_own_session_in_the_database(staff):  # noqa: F811
    record = staff.check_in(staff.manager)
    staff.check_out(record)
    refused("needs the audit event", staff.correct_db, record, staff.manager, end=END - HOUR)


def test_database_checks_times_state_and_owner(staff):  # noqa: F811
    record = staff.check_in(staff.employee)
    refused("open session cannot be corrected", staff.correct_db, record, staff.manager,
            START - HOUR, END)
    staff.check_out(record)
    later = staff.check_in(staff.employee, at=START + 12 * HOUR)
    now = staff.scalar("SELECT clock_timestamp()")

    def refuse(message, start=None, end=None, **kwargs):
        refused(message, staff.correct_db, record, staff.manager, start, end, **kwargs)

    refuse("in the future", end=now + HOUR)
    refuse("in the future", start=now + HOUR, end=now + 2 * HOUR)
    refuse("after the check-in", start=END + HOUR)
    refuse("must equal", end=END - HOUR, hours=Decimal("8.00"))
    refuse("overlap", end=START + 13 * HOUR)       # the open session is still going on
    staff.run("UPDATE attendance_records SET status = 'needs_review' WHERE attendance_id = :a",
              a=later)
    refuse("overlap", start=START + 13 * HOUR, end=START + 14 * HOUR)
    for column, value in (("user_id", staff.colleague.user_id),
                          ("branch_id", staff.other_manager.branch_id)):
        refused("employee and branch", staff.owner,
                f"UPDATE attendance_records SET {column} = :v WHERE attendance_id = :a",
                v=value, a=record)
    refused("Approved hours cannot exceed", staff.approve, record, staff.manager, "8.01")
    staff.approve(record, staff.manager)
    approved = staff.row(record)
    refuse("approved session", end=END - HOUR)
    assert staff.row(record) == approved


def test_privileges_of_the_api_account(staff):  # noqa: F811
    assert staff.scalar(
        """SELECT array_agg(column_name::text ORDER BY column_name)
           FROM information_schema.columns
           WHERE table_schema = 'public' AND table_name = 'attendance_records'
             AND has_column_privilege('finex_app', 'public.attendance_records',
                                      column_name, 'UPDATE')""") == [
        "actual_hours", "checked_out_at", "status"]
    record = staff.check_in(staff.employee)
    staff.check_out(record)
    staff.correct_db(record, staff.manager, end=END - HOUR)
    for sql in ("UPDATE user_audit_events SET changes = '{}'", "DELETE FROM user_audit_events",
                "TRUNCATE user_audit_events", "DELETE FROM attendance_records",
                "UPDATE attendance_records SET user_id = user_id",
                "UPDATE attendance_records SET hourly_rate = 1",
                "SET session_replication_role = replica"):
        refused("permission denied", staff.run, sql)
    for sql in ("ALTER TABLE attendance_records DISABLE TRIGGER USER",
                "DROP TRIGGER trg_guard_attendance_record ON attendance_records"):
        refused("must be owner", staff.run, sql)


# Migration


def _definition(conn):
    return conn.execute(text(
        """SELECT p.prosrc, p.prosecdef, p.proconfig::text, p.proacl::text, p.proowner,
                  (SELECT array_agg(attname || ':' || coalesce(attacl::text, '')
                                    ORDER BY attnum)
                   FROM pg_attribute WHERE attrelid = 'attendance_records'::regclass
                     AND attnum > 0),
                  (SELECT relacl::text FROM pg_class
                   WHERE oid = 'attendance_records'::regclass),
                  (SELECT array_agg(pg_get_triggerdef(oid)) FROM pg_trigger
                   WHERE tgrelid = 'attendance_records'::regclass AND NOT tgisinternal)
           FROM pg_proc p WHERE proname = 'guard_attendance_record'""")).one()


def test_migration_keeps_every_row(staff, engine):  # noqa: F811
    """Sessions in every state survive upgrade, downgrade and upgrade; so do corrections."""
    worker = staff.new_employee(staff.manager.branch_id)
    closed = staff.check_in(staff.employee)
    staff.check_out(closed)
    staff.correct_db(closed, staff.manager, end=END - HOUR)
    approved = staff.check_in(staff.colleague)
    staff.check_out(approved)
    staff.approve(approved, staff.manager)
    review = staff.check_in(worker)
    staff.run("UPDATE attendance_records SET status = 'needs_review' WHERE attendance_id = :a",
              a=review)
    staff.event(staff.check_in(worker, at=START + 24 * HOUR), worker)

    def content(conn):
        return [conn.execute(text(f"SELECT * FROM {table} ORDER BY 1")).all() for table in (
            "attendance_records", "attendance_events", "user_audit_events",
            "user_wage_history", "users")], fingerprint(conn)

    name = f"finex_migration_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT",
                          poolclass=NullPool)
    engine.dispose()
    staff.Session.kw["bind"].dispose()
    copy = create_engine(url, poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        with copy.connect() as conn:
            rows, new = content(conn), _definition(conn)
        _alembic(url, "downgrade", PREVIOUS)
        with copy.connect() as conn:
            assert content(conn) == rows
            old = _definition(conn)
        assert old != new
        with copy.connect() as conn, pytest.raises(DBAPIError, match="cannot be changed"):
            conn.execute(text("UPDATE attendance_records SET actual_hours = 1"
                              " WHERE attendance_id = :a"), {"a": closed})
        for command, target, definition in (("upgrade", REVISION, new),
                                            ("downgrade", PREVIOUS, old),
                                            ("upgrade", REVISION, new)):
            _alembic(url, command, target)
            with copy.connect() as conn:
                assert (content(conn), _definition(conn)) == (rows, definition)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
