"""PostgreSQL tests of attacks on pay: forged managers, audit events, wages and accounts.

The first part writes SQL as the login of the API (FINEX_TEST_APP_DB_URL), like an attacker
who has only its database password. The rest goes through HTTP with real access tokens.
"""

import base64
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import db_actor
from app.core.db_actor import act_as
from tests.test_attendance_api_postgres import (  # noqa: F401
    HOUR,
    START,
    assert_refused,
    world,
)
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    approvals,
    hold_both,
    overtake,
    promote,
    second_manager,
    sqlstates,
)
from tests.test_attendance_corrections_postgres import END, correct, corrections
from tests.test_attendance_postgres import fingerprint, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import change

REASON = "خطأ في الاعتماد الأول"
REVIEW = """SELECT finex_api_review_attendance_hours(:a, CAST(:h AS numeric), :r,
                CAST(:seen AS timestamptz), NULL)"""
CORRECT = "SELECT finex_api_correct_attendance(:a, NULL, :o, 'Forgot to scan', NULL)"
EVENT = """INSERT INTO user_audit_events
               (event_type, actor_user_id, target_user_id, branch_id, changes, created_at)
           VALUES (:k, :m, :u, :b, '{}', '2001-01-01')"""
WAGE = """INSERT INTO user_wage_history (user_id, new_wage_ils, effective_at, changed_by_user_id)
          VALUES (:u, :w, :t, :m)"""


@pytest.fixture
def attacker(world, app_engine):  # noqa: F811
    """SQL in one transaction as the API's login, optionally with a real actor proof."""
    with app_engine.connect() as conn:
        role = conn.execute(text(
            """SELECT rolsuper, pg_has_role(session_user, 'finex_app', 'MEMBER')
               FROM pg_roles WHERE rolname = session_user""")).one()
    if tuple(role) != (False, True):
        pytest.fail("FINEX_TEST_APP_DB_URL must name the restricted login of the API")

    def run(*statements, actor=None):
        with world.Session() as db:
            if actor:
                act_as(db, actor.user_id)
            for sql, params in statements:
                result = db.execute(text(sql), params)
            value = result.scalar() if result.returns_rows else None
            db.commit()
            return value

    def refused(state, *statements, actor=None):
        with pytest.raises(DBAPIError) as error:
            run(*statements, actor=actor)
        assert error.value.orig.sqlstate == state, error.value

    run.refused = refused
    return run


def modifications(world, record):  # noqa: F811
    return world.audit(record, "attendance_hours_modified")


def pay(world, record):  # noqa: F811
    row = world.row(record)
    return row.approved_hours, row.hourly_rate, row.pay_amount


# SQL as the API's login


def test_sql_cannot_approve_in_the_name_of_a_manager(world, attacker):  # noqa: F811
    record, m = world.session(world.employee), world.manager.user_id
    before = world.row(record)
    direct = """UPDATE attendance_records SET approved_hours = :h, approved_by_user_id = :m,
                    approved_at = now() WHERE attendance_id = :a"""
    for hours in (8, 99, -1):
        attacker.refused("42501", (direct, {"h": hours, "m": m, "a": record}))
    # Not even in the transaction of a real manager.
    attacker.refused("42501", (direct, {"h": 8, "m": m, "a": record}), actor=world.manager)
    for column, value in (("approved_at", "'2001-01-01'"), ("hourly_rate", "999"),
                          ("pay_amount", "999"), ("checked_in_at", "'2001-01-01'")):
        attacker.refused("42501", (
            f"UPDATE attendance_records SET {column} = {value} WHERE attendance_id = :a",
            {"a": record}), actor=world.manager)
    review = (REVIEW, {"a": record, "h": "8", "r": None, "seen": None})
    attacker.refused("42501", review)
    attacker.refused("42501", (CORRECT, {"a": record, "o": END - HOUR}))
    assert world.row(record) == before
    assert approvals(world, record) == corrections(world, record) == []


def test_proof_cannot_be_forged_or_reused(world, attacker, monkeypatch):  # noqa: F811
    record, m = world.session(world.employee), world.manager.user_id
    review = (REVIEW, {"a": record, "h": "8", "r": None, "seen": None})
    use = "SELECT set_config('finex.actor', :p, true)"
    with world.Session() as db:
        act_as(db, m)
        real = db.scalar(text("SELECT current_setting('finex.actor')"))
        assert db.scalar(text("SELECT finex_verified_actor()")) == m
        db.rollback()
        assert db.scalar(text("SELECT finex_verified_actor()")) is None
    for proof in (real, str(m), f"{m}:{'0' * 64}", f"{m}:", "", "x",
                  real.replace(str(m), str(world.employee.user_id), 1)):
        attacker.refused("42501", (use, {"p": proof}), review)
    # A real proof of someone else does not become the manager's.
    for person in (world.employee, world.colleague, world.other_manager):
        attacker.refused("42501", review, actor=person)
    # Nor can the login see or replace the key.
    for sql in ("SELECT * FROM finex_private.actor_key",
                "UPDATE finex_private.actor_key SET inner_pad = outer_pad",
                "DELETE FROM finex_private.actor_key",
                "CREATE TABLE finex_private.x (y int)"):
        attacker.refused("42501", (sql, {}))
    for sql in ("SET session_replication_role = replica",
                "ALTER TABLE users DISABLE TRIGGER USER",
                "DROP FUNCTION finex_verified_actor()",
                "SET ROLE postgres"):
        attacker.refused("42501", (sql, {}))
    # A temporary table does not stand in for a real one.
    attacker.refused("42501", ("CREATE TEMP TABLE users AS SELECT * FROM public.users", {}),
                     (f"UPDATE pg_temp.users SET role = 'manager' WHERE user_id = "
                      f"{world.colleague.user_id}", {}), review, actor=world.colleague)

    # An API with another SECRET_KEY is refused as a whole, with a clear answer.
    monkeypatch.setattr(db_actor.settings, "SECRET_KEY", "another-key-" * 4)
    with world.Session() as db, pytest.raises(db_actor.ActorProofRefused):
        act_as(db, m)
    monkeypatch.undo()


def test_wrong_key_answers_503(world, monkeypatch):  # noqa: F811
    record = world.session(world.employee)
    monkeypatch.setattr(db_actor, "_key", lambda: b"x" * 32)
    assert_refused(world.approve_http(record, world.manager), 503)
    assert world.row(record).approved_hours is None


def test_sql_cannot_forge_or_change_audit_events(world, attacker):  # noqa: F811
    who = {"m": world.manager.user_id, "u": world.employee.user_id,
           "b": world.manager.branch_id}
    def count():
        return world.scalar("SELECT count(*) FROM user_audit_events")
    before = count()
    for kind in ("attendance_hours_approved", "attendance_hours_modified",
                 "attendance_time_corrected", "user_password_reset"):
        attacker.refused("42501", (EVENT, who | {"k": kind}))
        attacker.refused("42501", (EVENT, who | {"k": kind}), actor=world.other_manager)
        attacker.refused("42501", (EVENT, who | {"k": kind, "m": None}))
    # The review events are not even written in the transaction of the named manager.
    for kind in ("attendance_hours_approved", "attendance_hours_modified",
                 "attendance_time_corrected"):
        attacker.refused("42501", (EVENT, who | {"k": kind}), actor=world.manager)
    for sql in ("UPDATE user_audit_events SET changes = '{}'",
                "DELETE FROM user_audit_events", "TRUNCATE user_audit_events",
                "UPDATE auth_audit_events SET event_type = 'x'",
                "DELETE FROM auth_audit_events"):
        attacker.refused("42501", (sql, {}), actor=world.manager)
    attacker.refused("42501", (
        "INSERT INTO auth_audit_events (event_type, actor_user_id) VALUES ('x', :m)",
        {"m": who["m"]}))
    attacker.refused("42501", (
        """INSERT INTO user_branch_history (user_id, new_branch_id, changed_by_user_id)
           VALUES (:u, :b, :m)""", who))
    assert count() == before
    # The time of an event is the database's.
    attacker((EVENT, who | {"k": "user_updated"}), actor=world.manager)
    assert world.scalar("""SELECT max(created_at) > now() - interval '1 minute'
                           FROM user_audit_events WHERE target_user_id = :u""", u=who["u"])


def test_sql_cannot_set_or_backdate_a_wage(world, attacker):  # noqa: F811
    u, m = world.employee.user_id, world.manager.user_id
    now = world.scalar("SELECT clock_timestamp()")
    wage = {"u": u, "w": 999, "t": now, "m": m}
    attacker.refused("42501", (WAGE, wage))
    for actor in (world.employee, world.colleague, world.other_manager):
        attacker.refused("42501", (WAGE, wage), actor=actor)
        attacker.refused("42501", (WAGE, wage | {"m": actor.user_id}), actor=actor)
    for days in (-30, 30):
        attacker.refused("FX409", (WAGE, wage | {"t": now + timedelta(days=days)}),
                         actor=world.manager)
    attacker.refused("42501", (WAGE, wage | {"u": m}), actor=world.manager)
    attacker.refused("42501", ("UPDATE users SET hourly_wage_ils = 999 WHERE user_id = :u",
                               {"u": u}))
    assert world.scalar("SELECT max(new_wage_ils) FROM user_wage_history WHERE user_id = :u",
                        u=u) == Decimal("20.00")


def test_sql_cannot_take_over_accounts(world, attacker):  # noqa: F811
    u, m, other = (world.employee.user_id, world.manager.user_id,
                   world.other_manager.user_id)
    def account(user_id):
        return world.scalar("SELECT to_jsonb(u) FROM users u WHERE user_id = :u", u=user_id)
    before = [account(user_id) for user_id in (u, m, other)]
    def update(change, user_id):
        return f"UPDATE users SET {change} WHERE user_id = :u", {"u": user_id}
    for change_ in ("role = 'manager'", "password_hash = 'known'", "is_active = false",
                    "can_manage_users = true", "must_change_password = true",
                    f"branch_id = {world.other_manager.branch_id}"):
        attacker.refused("42501", update(change_, u))
        attacker.refused("42501", update(change_, u), actor=world.employee)
    reset = "password_hash = 'known', must_change_password = true"
    attacker.refused("42501", update(reset, other), actor=world.manager)
    attacker.refused("42501", update(reset, m), actor=world.manager)
    attacker.refused("42501", update("password_hash = 'known'", u), actor=world.manager)
    attacker.refused("42501", (
        """INSERT INTO users (branch_id, full_name, username, password_hash, role)
           VALUES (:b, 'x', :n, 'known', 'manager')""",
        {"b": world.manager.branch_id, "n": uuid4().hex}))
    attacker.refused("42501", (
        """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                              created_by_user_id)
           VALUES (:b, 'x', :n, 'known', 'manager', :m)""",
        {"b": world.other_manager.branch_id, "n": uuid4().hex, "m": m}), actor=world.manager)
    assert [account(user_id) for user_id in (u, m, other)] == before


def test_scan_cannot_record_hours_that_do_not_match_its_times(world, attacker):  # noqa: F811
    world.scan(world.employee)
    record = world.scalar("SELECT max(attendance_id) FROM attendance_records"
                          " WHERE user_id = :u", u=world.employee.user_id)
    for hours in (99, None, "'NaN'"):
        with pytest.raises(DBAPIError):
            attacker((f"""UPDATE attendance_records SET checked_out_at = checked_in_at
                              + interval '1 hour', actual_hours = {hours or 'NULL'}
                          WHERE attendance_id = :a""", {"a": record}))
    assert world.row(record).status == "open"


def test_database_checks_hours_wage_and_reason_itself(world, attacker):  # noqa: F811
    """A manager's own transaction, but without the checks of the service."""
    record = world.session(world.employee)
    def review(hours, reason=None, seen=None, a=record):
        return REVIEW, {"a": a, "h": hours, "r": reason, "seen": seen}
    for hours in ("8.01", "-0.01", "NaN", None):
        with pytest.raises(DBAPIError):
            attacker(review(hours), actor=world.manager)
    attacker(review("8"), actor=world.manager)
    seen = world.row(record).approved_at
    for reason in (None, "", "  a b  ", " \n\t "):
        attacker.refused("42501", review("7", reason, seen), actor=world.manager)
    attacker.refused("FX409", review("8.01", REASON, seen), actor=world.manager)
    attacker.refused("FX409", review("7", REASON), actor=world.manager)
    attacker.refused("FX409", review("7", REASON, seen - HOUR), actor=world.manager)
    assert pay(world, record) == (8, 20, 160) and modifications(world, record) == []
    # Even the owner of the table cannot skip the audit event.
    with pytest.raises(DBAPIError, match="need their audit event"):
        world.owner("UPDATE attendance_records SET approved_hours = 1 WHERE attendance_id = :a",
                    a=record)

    free = world.new_employee(world.manager.branch_id)
    world.wage(free.user_id, "0.00", START - HOUR)
    unpaid = world.session(free)
    attacker.refused("FX409", review("8", a=unpaid), actor=world.manager)
    assert approvals(world, unpaid) == []


# Zero wage


def test_zero_wage_is_never_approved(world):  # noqa: F811
    free = world.new_employee(world.manager.branch_id)
    world.wage(free.user_id, "0.00", START - HOUR)
    record = world.session(free)
    for hours in ("8.00", "0.00"):
        assert_refused(world.approve_http(record, world.manager, hours), 409, "أكبر من صفر")
    # A wage that starts after the check-in, also the current one, does not count.
    assert change(world, world.manager, free, "wage").status_code == 200
    assert_refused(world.approve_http(record, world.manager), 409, "أكبر من صفر")
    assert pay(world, record) == (None,) * 3 and approvals(world, record) == []


def test_wage_at_check_in_counts_even_if_the_current_wage_is_zero(world):  # noqa: F811
    record = world.session(world.employee)
    zero = world.http.patch(f"/api/users/{world.employee.user_id}/hourly-wage",
                            json={"hourly_wage_ils": "0"}, headers=world.headers(world.manager))
    assert zero.status_code == 200, zero.text
    assert world.approve_http(record, world.manager).json()["earned_ils"] == "160.00"


# Change of approved hours


def test_change_needs_a_reason_and_is_audited(world, engine):  # noqa: F811
    record, other = world.session(world.employee), second_manager(world)
    first = world.approve_http(record, world.manager).json()
    seen = {"expected_approved_at": first["approved_at"]}
    approved = world.row(record)
    with engine.connect() as conn:
        financial = fingerprint(conn)
    history = "SELECT array_agg(h::text ORDER BY history_id) FROM user_wage_history h" \
              " WHERE user_id = :u"
    wages = world.scalar(history, u=world.employee.user_id)

    assert_refused(world.approve_http(record, other, "7.00"), 409, "سبب")
    assert_refused(world.approve_http(record, other, "7.00", **seen), 409, "سبب")
    assert_refused(world.approve_http(record, other, "7.00", reason=REASON), 409, "حدّث")
    for reason in ("", "    ", "a b c", "12345", "x" * 501):
        assert world.approve_http(record, other, "7.00", reason=reason,
                                  **seen).status_code == 422
    assert_refused(world.modify(record, other, "8.01"), 409, "تتجاوز")
    assert_refused(world.modify(record, other, "8.00"), 409, "مطابقة")
    assert world.row(record) == approved and modifications(world, record) == []

    changed = world.approve_http(record, other, "6.25", reason=f"  {REASON} ", **seen)
    assert changed.status_code == 200, changed.text
    assert (changed.json()["approved_hours"], changed.json()["earned_ils"]) == ("6.25", "125.00")
    assert pay(world, record) == (Decimal("6.25"), 20, 125)
    assert world.row(record).approved_by_user_id == other.user_id
    (entry,) = modifications(world, record)
    assert (entry.actor_user_id, entry.target_user_id, entry.branch_id) == (
        other.user_id, world.employee.user_id, world.manager.branch_id)
    assert entry.created_at and entry.ip_address
    assert entry.changes == {
        "attendance_id": record,
        "approved_hours": {"old": "8.00", "new": "6.25"},
        "pay_amount": {"old": "160.00", "new": "125.00"},
        "hourly_rate": "20.00",
        "reason": REASON,
        "previous_manager_id": world.manager.user_id,
    }
    assert len(approvals(world, record)) == 1
    assert world.scalar(history, u=world.employee.user_id) == wages
    with engine.connect() as conn:
        assert fingerprint(conn) == financial


def test_only_managers_of_the_branch_change_hours(world):  # noqa: F811
    record = world.session(world.employee)
    assert world.approve_http(record, world.manager).status_code == 200
    before = world.row(record)
    assert_refused(world.modify(record, world.other_manager, "7.00"), 404)
    assert_refused(world.modify(record, world.employee, "7.00"), 403)
    promote(world, world.employee)
    assert_refused(world.modify(record, world.employee, "7.00"), 403, "سجل حضورك")
    forged = world.approve_http(record, world.manager, "7.00", reason=REASON,
                                approved_by_user_id=world.other_manager.user_id)
    assert forged.status_code == 422
    assert world.row(record) == before


def test_frozen_wage_survives_later_wages(world):  # noqa: F811
    record = world.session(world.employee)
    assert world.approve_http(record, world.manager).status_code == 200
    assert change(world, world.manager, world.employee, "wage").status_code == 200
    world.wage(world.employee.user_id, "99.00", START - HOUR)  # as the owner
    assert world.modify(record, world.manager, "4.00").json()["earned_ils"] == "80.00"


# Impersonation and privilege escalation


def account(branch_id, role="employee", **extra):
    return {
        "full_name_ar": "موظف جديد", "identity_number": str(uuid4().int)[:9],
        "phone": "0599123456", "address": "Hebron", "branch_id": branch_id, "role": role,
        "username": f"new-{uuid4().hex[:8]}", "initial_password": "Employee-Initial-1!",
        "hourly_wage_ils": "0",
        "id_image_base64": base64.b64encode(b"\xff\xd8\xff\xe0image").decode(), **extra}


def users(world, actor, method, path="", body=None):  # noqa: F811
    return world.http.request(method, f"/api/users{path}", json=body,
                              headers=world.headers(actor))


def test_manager_cannot_reset_passwords_of_another_branch(world):  # noqa: F811
    foreign = world.new_employee(world.other_manager.branch_id)
    for target in (world.other_manager, foreign):
        refused = change(world, world.manager, target, "reset")
        assert refused.status_code == 403 and "temporary_password" not in refused.text
        assert world.scalar("SELECT password_hash FROM users WHERE user_id = :u",
                            u=target.user_id) == "x"
        assert world.scalar("SELECT count(*) FROM user_audit_events WHERE target_user_id = :u",
                            u=target.user_id) == 0
    for target in (second_manager(world), world.employee):
        assert change(world, world.manager, target, "reset").status_code == 200


def test_reset_account_can_change_its_password(world):  # noqa: F811
    """The protection of accounts leaves the forced change of the own password alone."""
    who = world.employee
    temporary = change(world, world.manager, who, "reset").json()["temporary_password"]
    name = world.scalar("SELECT username FROM users WHERE user_id = :u", u=who.user_id)

    def login(password):
        return world.http.post("/auth/login", json={"username": name, "password": password})

    signed_in = login(temporary)
    assert signed_in.status_code == 200, signed_in.text
    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    for current, status in (("wrong-password", 400), (temporary, 200)):
        response = world.http.post("/auth/change-password", headers=headers, json={
            "current_password": current, "new_password": "My-Own-Password-1!"})
        assert response.status_code == status, response.text
    assert login("My-Own-Password-1!").status_code == 200


def test_employee_reset_request_is_completed_only_in_the_branch(world):  # noqa: F811
    name = world.scalar("SELECT username FROM users WHERE user_id = :u",
                        u=world.employee.user_id)
    asked = world.http.post("/auth/password-reset-requests", json={"username": name})
    assert asked.status_code < 300, asked.text
    request = world.scalar("SELECT request_id FROM password_reset_requests WHERE user_id = :u",
                           u=world.employee.user_id)
    path = f"/auth/password-reset-requests/{request}/reset"
    def complete(manager):
        return world.http.post(path, headers=world.headers(manager))
    assert complete(world.other_manager).status_code == 403
    done = complete(world.manager)
    assert done.status_code == 200 and done.json()["temporary_password"]


def test_manager_cannot_place_a_manager_in_another_branch(world):  # noqa: F811
    a, b = world.manager, world.other_manager
    foreign = world.new_employee(b.branch_id)
    assert users(world, a, "POST", body=account(b.branch_id, "manager")).status_code == 403
    assert users(world, a, "PATCH", f"/{foreign.user_id}",
                 {"role": "manager"}).status_code == 403
    # Nor by detour: open in the own branch, promote, move.
    created = users(world, a, "POST", body=account(a.branch_id, "manager"))
    assert created.status_code == 201, created.text
    assert users(world, a, "PATCH", f"/{created.json()['user_id']}",
                 {"branch_id": b.branch_id}).status_code == 403
    # Nor by waking up an old manager.
    old = second_manager(world)
    world.owner("UPDATE users SET branch_id = :b, is_active = false WHERE user_id = :u",
                b=b.branch_id, u=old.user_id)
    assert users(world, a, "PATCH", f"/{old.user_id}/status",
                 {"is_active": True}).status_code == 403
    assert users(world, b, "PATCH", f"/{foreign.user_id}",
                 {"role": "manager"}).status_code == 200


def test_not_even_a_branch_without_a_manager_gets_one_from_another(world):  # noqa: F811
    branch = world.owner("""INSERT INTO branches (branch_name, location, phone)
                            VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    refused = users(world, world.manager, "POST", body=account(branch, "manager"))
    assert refused.status_code == 403
    assert users(world, world.manager, "POST", body=account(branch)).status_code == 201


def test_user_admin_cannot_gain_privileges(world):  # noqa: F811
    delegate = world.new_employee(world.manager.branch_id)
    world.owner("UPDATE users SET can_manage_users = true WHERE user_id = :u",
                u=delegate.user_id)
    own = f"/{delegate.user_id}"
    for method, path, body in (
        ("PATCH", own, {"role": "manager"}),
        ("PATCH", f"{own}/permissions", {"can_manage_branches": True}),
        ("POST", f"/{world.manager.user_id}/reset-password", None),
        ("POST", f"/{world.employee.user_id}/reset-password", None),
        ("POST", "", account(delegate.branch_id, "manager")),
        ("POST", "", account(delegate.branch_id, can_view_financial_reports=True)),
    ):
        assert users(world, delegate, method, path, body).status_code == 403, (path, body)
    allowed = users(world, delegate, "POST",
                    body=account(delegate.branch_id, can_manage_users=True))
    assert allowed.status_code == 201, allowed.text


# Concurrency


@pytest.mark.parametrize("attempt", range(2))
def test_two_managers_change_the_same_approval(world, overtake, attempt):  # noqa: F811
    record, other = world.session(world.employee), second_manager(world)
    world.approve_http(record, world.manager)
    seen = world.row(record).approved_at
    calls = [lambda: world.modify(record, world.manager, "7.00", seen=seen),
             lambda: world.modify(record, other, "6.00", seen=seen)]
    saved, refused = overtake(*(calls[::-1] if attempt else calls))
    assert saved.status_code == 200, saved.text
    assert_refused(refused, 409, "مدير آخر")
    hours = Decimal("6.00") if attempt else Decimal("7.00")
    assert pay(world, record) == (hours, 20, hours * 20)
    (entry,) = modifications(world, record)
    assert entry.changes["approved_hours"] == {"old": "8.00", "new": str(hours)}


def test_two_managers_approve_the_same_session(world, overtake):  # noqa: F811
    record, other = world.session(world.employee), second_manager(world)
    saved, refused = overtake(lambda: world.approve_http(record, world.manager, "8.00"),
                              lambda: world.approve_http(record, other, "5.00"))
    assert saved.status_code == 200, saved.text
    assert_refused(refused, 409, "معتمدة")
    assert pay(world, record) == (8, 20, 160) and len(approvals(world, record)) == 1


@pytest.mark.parametrize("approval_first", [False, True])
def test_approval_meets_a_change(world, overtake, approval_first):  # noqa: F811
    """The change names an approval that is not there yet, so it never comes first."""
    record, other = world.session(world.employee), second_manager(world)
    calls = [lambda: world.approve_http(record, world.manager),
             lambda: world.modify(record, other, "7.00", seen=START)]
    results = overtake(*(calls if approval_first else calls[::-1]))
    approved, changed = results if approval_first else results[::-1]
    assert (approved.status_code, changed.status_code) == (200, 409)
    assert pay(world, record) == (8, 20, 160)
    assert (len(approvals(world, record)), modifications(world, record)) == (1, [])


@pytest.mark.parametrize("change_first", [False, True])
@pytest.mark.parametrize("review", ["approve", "modify"])
@pytest.mark.parametrize("operation", ["wage", "disable"])
def test_review_meets_a_change_of_the_employee(
    world, overtake, operation, review, change_first  # noqa: F811
):
    record, other = world.session(world.employee), second_manager(world)
    if review == "modify":
        world.approve_http(record, world.manager)
    calls = [lambda: (world.approve_http(record, world.manager, "7.00")
                      if review == "approve" else world.modify(record, world.manager, "7.00")),
             lambda: change(world, other, world.employee, operation)]
    results = overtake(*(calls[::-1] if change_first else calls))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert pay(world, record) == (7, 20, 140)
    assert len(approvals(world, record)) == 1
    assert len(modifications(world, record)) == (review == "modify")


@pytest.mark.parametrize("change_first", [False, True])
@pytest.mark.parametrize("review", ["approve", "modify", "correct"])
@pytest.mark.parametrize("operation, status", [("demote", 403), ("disable", 403)])
def test_review_meets_the_removal_of_its_manager(
    world, overtake, operation, status, review, change_first  # noqa: F811
):
    """[a] passed the sign-in check and is demoted or disabled before the lock."""
    record, a = world.session(world.employee), second_manager(world)
    if review == "modify":
        world.approve_http(record, world.manager)
    before = world.row(record)

    def remove():
        return change(world, world.manager, a, operation)

    calls = [{"approve": lambda: world.approve_http(record, a, "7.00"),
              "modify": lambda: world.modify(record, a, "7.00"),
              "correct": lambda: correct(world, record, a, end=END - HOUR)}[review], remove]
    if change_first:
        removed, reviewed = overtake(*calls[::-1])
        assert_refused(reviewed, status)
        assert world.row(record) == before
    else:
        reviewed, removed = overtake(*calls)
        assert reviewed.status_code == 200, reviewed.text
    assert removed.status_code == 200, removed.text
    events = approvals(world, record) + modifications(world, record) + corrections(world, record)
    assert sum(e.actor_user_id == a.user_id for e in events) == (not change_first)


def test_managers_who_change_each_others_hours_do_not_deadlock(world, hold_both):  # noqa: F811
    people, records = [world.employee, world.colleague], []
    for person in people:
        world.now = START
        records.append(world.session(person))
        assert world.approve_http(records[-1], world.manager).status_code == 200
    for person in people:
        promote(world, person)
    results = hold_both(lambda: world.modify(records[1], people[0], "7.00"),
                        lambda: world.modify(records[0], people[1], "6.00"))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert [pay(world, record)[2] for record in records] == [120, 140]
