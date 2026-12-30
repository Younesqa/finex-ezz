"""PostgreSQL tests of transfer requests between branches and of demoted managers.

Over HTTP, and with SQL as the login of the API.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.permissions import EMPLOYEE_PERMISSIONS, PERMISSION_FIELDS
from app.services.employee_service import MANAGER_PERMISSION_FIELDS
from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    hold_both,
    overtake,
    second_manager,
    sqlstates,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import attacker, users  # noqa: F401
from tests.test_branch_isolation_postgres import READS, sides  # noqa: F401
from tests.test_session_security_postgres import (  # noqa: F401
    active,
    managers_left,
    me,
    refresh,
    signed_in,
)
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import (
    DECISION_OR_LOCK,
    change,
    codes,
    decide,
    request_move,
    user,
)

PATH = "/api/employee-transfers"


def ask(world, sides):  # noqa: F811
    asked = request_move(world, sides.a.manager, sides.a.employee)
    assert asked.status_code == 201, asked.text
    return asked.json()["request_id"]


def stored(world, request):  # noqa: F811
    with world.engine.connect() as conn:
        return conn.execute(text("SELECT * FROM employee_transfer_requests"
                                 " WHERE request_id = :r"), {"r": request}).one()


def account_row(world, who):  # noqa: F811
    return world.scalar("SELECT to_jsonb(u) FROM users u WHERE user_id = :u", u=who.user_id)


def listed(world, actor, **params):  # noqa: F811
    response = world.http.get(PATH, headers=world.headers(actor), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def events(world, who):  # noqa: F811
    with world.engine.connect() as conn:
        return conn.execute(text(
            """SELECT event_type, actor_user_id, branch_id, changes FROM user_audit_events
               WHERE target_user_id = :u AND event_type LIKE 'employee_transfer%'
               ORDER BY event_id"""), {"u": who.user_id}).all()


# Requests and decisions


def test_approved_request_moves_the_employee(world, sides):  # noqa: F811
    a, b, who = sides.a, sides.b, sides.a.employee
    before = account_row(world, who)
    asked = request_move(world, a.manager, who)
    assert asked.status_code == 201, asked.text
    request = asked.json()["request_id"]
    assert (asked.json()["status"], asked.json()["requested_by_user_id"]) == (
        "pending", a.manager.user_id)
    assert account_row(world, who) == before

    done = decide(world, b.manager, request)
    assert done.status_code == 200 and done.json()["status"] == "approved", done.text
    # The branch, and nothing else of the account.
    assert account_row(world, who) == before | {"branch_id": b.branch_id}
    row = stored(world, request)
    assert (row.user_id, row.from_branch_id, row.to_branch_id, row.requested_by_user_id,
            row.decided_by_user_id, row.status, row.reason) == (
        who.user_id, a.branch_id, b.branch_id, a.manager.user_id, b.manager.user_id,
        "approved", "حاجة العمل في الفرع الآخر")
    assert row.created_at < row.decided_at
    assert world.scalar("""SELECT array_agg(ARRAY[old_branch_id, new_branch_id,
                                                  changed_by_user_id] ORDER BY history_id)
                           FROM user_branch_history WHERE user_id = :u""", u=who.user_id) == [
        [None, a.branch_id, a.manager.user_id], [a.branch_id, b.branch_id, b.manager.user_id]]
    first, last = events(world, who)
    assert first[:3] == ("employee_transfer_requested", a.manager.user_id, a.branch_id)
    assert last[:3] == ("employee_transfer_approved", b.manager.user_id, b.branch_id)
    assert last.changes == {
        "request_id": request, "reason": row.reason, "decision": "approved",
        "requested_by_user_id": a.manager.user_id,
        "branch_id": {"old": a.branch_id, "new": b.branch_id}}
    assert world.scalar("""SELECT count(*) FROM auth_audit_events WHERE target_user_id = :u
                           AND event_type LIKE 'employee_transfer%'""", u=who.user_id) == 2
    # Now the other branch manages the account.
    assert users(world, a.manager, "GET", f"/{who.user_id}").status_code == 403
    assert users(world, b.manager, "GET", f"/{who.user_id}").status_code == 200


def test_rejected_and_cancelled_requests_change_nothing(world, sides):  # noqa: F811
    a, b, who = sides.a, sides.b, sides.a.employee
    before = account_row(world, who)
    boxes = world.scalar("SELECT count(*) FROM cashboxes WHERE user_id = :u", u=who.user_id)
    for actor, decision, status in ((b.manager, "reject", "rejected"),
                                    (a.manager, "cancel", "cancelled")):
        request = ask(world, sides)
        done = decide(world, actor, request, decision)
        assert done.status_code == 200 and done.json()["status"] == status, done.text
        assert stored(world, request).decided_by_user_id == actor.user_id
        # Final: no later decision, by whomever.
        for late, again in ((b.manager, "approve"), (b.manager, "reject"),
                            (a.manager, "cancel")):
            assert decide(world, late, request, again).status_code == 409
        assert stored(world, request).status == status
    assert account_row(world, who) == before
    assert world.scalar("SELECT count(*) FROM user_branch_history WHERE user_id = :u",
                        u=who.user_id) == 1
    assert world.scalar("SELECT count(*) FROM cashboxes WHERE user_id = :u",
                        u=who.user_id) == boxes
    assert [e.event_type.removeprefix("employee_transfer_") for e in events(world, who)] == [
        "requested", "rejected", "requested", "cancelled"]


def test_only_the_manager_of_the_employee_asks(world, sides):  # noqa: F811
    a, b = sides.a, sides.b
    before = sides.snapshot()
    for actor in (b.manager, a.delegate, a.employee, b.delegate):
        assert request_move(world, actor, a.employee).status_code == 403
    assert request_move(world, a.manager, b.employee, a.branch_id).status_code == 403
    assert world.http.post(PATH, json={}).status_code in (401, 403)
    missing = SimpleNamespace(user_id=2**31 - 1)
    assert request_move(world, a.manager, missing).status_code == 404
    for body in ({"reason": "    "}, {"reason": None}, {"reason": "x" * 501},
                 {"from_branch_id": b.branch_id}, {"requested_by_user_id": 1}):
        response = world.http.post(PATH, headers=world.headers(a.manager), json={
            "user_id": a.employee.user_id, "to_branch_id": b.branch_id,
            "reason": "a good reason"} | body)
        assert response.status_code == 422, body
    # Not a manager, oneself, an own branch, a missing or a closed one.
    assert request_move(world, a.manager, a.manager).status_code == 409
    assert request_move(world, a.manager, second_manager(world)).status_code == 409
    for branch in (a.branch_id, 2**31 - 1):
        assert request_move(world, a.manager, a.employee, branch).status_code == 409
    closed = world.owner("""INSERT INTO branches (branch_name, location, phone, is_active)
                            VALUES (:n, 'x', '0', false) RETURNING branch_id""",
                         n=uuid4().hex[:10])
    assert request_move(world, a.manager, a.employee, closed).status_code == 409
    after = sides.snapshot()
    for table in ("user_audit_events", "auth_audit_events", "user_branch_history"):
        assert before[table] == after[table]
    ask(world, sides)
    assert request_move(world, a.manager, a.employee).status_code == 409    # one at a time


def test_only_the_receiving_manager_decides(world, sides):  # noqa: F811
    a, b = sides.a, sides.b
    third = world.owner("""INSERT INTO branches (branch_name, location, phone)
                           VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    unrelated = world.new_employee(third)
    world.owner("UPDATE users SET role = 'manager' WHERE user_id = :u", u=unrelated.user_id)
    request, before = ask(world, sides), account_row(world, a.employee)
    for actor in (a.manager, second_manager(world), unrelated, a.employee, a.delegate,
                  b.employee, b.delegate):
        for decision in ("approve", "reject"):
            assert decide(world, actor, request, decision).status_code == 403
    for actor in (b.manager, unrelated, a.employee, a.delegate):
        assert decide(world, actor, request, "cancel").status_code == 403
    assert decide(world, b.manager, 2**31 - 1).status_code == 404
    # The one who asked does not decide, even as manager of the receiving branch.
    world.owner("UPDATE cashboxes SET balance = 0 WHERE user_id = :u", u=a.manager.user_id)
    world.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=b.branch_id, u=a.manager.user_id)
    assert decide(world, a.manager, request).status_code == 403
    assert stored(world, request).status == "pending"
    assert account_row(world, a.employee) == before


def test_pending_request_opens_no_private_data(world, sides):  # noqa: F811
    a, b, who = sides.a, sides.b, sides.a.employee
    request = ask(world, sides)
    for path in READS:
        assert users(world, b.manager, "GET", f"/{who.user_id}{path}").status_code == 403
    (seen,) = [r for r in listed(world, b.manager, status="pending")
               if r["request_id"] == request]
    assert set(seen) == {
        "request_id", "user_id", "employee_name", "from_branch_id", "from_branch_name",
        "to_branch_id", "to_branch_name", "reason", "requested_by_user_id",
        "requested_by_name", "created_at", "status", "decided_by_user_id",
        "decided_by_name", "decided_at"}
    row = account_row(world, who)
    for private in ("phone", "identity_number", "username", "address"):
        assert str(row[private]) not in str(seen)
    assert request in {r["request_id"] for r in listed(world, a.manager)}
    assert listed(world, b.manager, status="approved") == []
    for actor in (a.delegate, b.delegate, who):
        assert world.http.get(PATH, headers=world.headers(actor)).status_code == 403
    third = world.new_employee(world.owner(
        """INSERT INTO branches (branch_name, location, phone)
           VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10]))
    world.owner("UPDATE users SET role = 'manager' WHERE user_id = :u", u=third.user_id)
    assert listed(world, third) == []


@pytest.mark.parametrize("sql", [
    "UPDATE users SET branch_id = {third} WHERE user_id = {employee}",
    "UPDATE users SET is_active = false WHERE user_id = {employee}",
    "UPDATE users SET role = 'manager' WHERE user_id = {employee}",
    "UPDATE users SET can_manage_branches = true WHERE user_id = {employee}",
    "UPDATE users SET is_active = false WHERE user_id = {requester}",
    "UPDATE users SET role = 'employee' WHERE user_id = {requester}",
    "UPDATE users SET branch_id = {third} WHERE user_id = {requester}",
    "UPDATE branches SET is_active = false WHERE branch_id = {target}",
])
def test_outdated_request_is_closed_as_invalid(world, sides, sql):  # noqa: F811
    a, b, who = sides.a, sides.b, sides.a.employee
    third = world.owner("""INSERT INTO branches (branch_name, location, phone)
                           VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    request = ask(world, sides)
    world.owner("UPDATE cashboxes SET balance = 0 WHERE user_id = :u", u=a.manager.user_id)
    world.owner(sql.format(third=third, employee=who.user_id, requester=a.manager.user_id,
                           target=b.branch_id))
    before = account_row(world, who)
    refused = decide(world, b.manager, request)
    assert refused.status_code == 409 and "لم يعد الطلب صالحاً" in refused.text
    assert account_row(world, who) == before
    row = stored(world, request)
    assert (row.status, row.decided_by_user_id) == ("invalid", b.manager.user_id)
    assert decide(world, b.manager, request).status_code == 409
    assert events(world, who)[-1].event_type == "employee_transfer_invalid"


def test_receiving_manager_must_be_active(world, sides):  # noqa: F811
    b, request = sides.b, ask(world, sides)
    for sql, status in (("must_change_password = true", 403), ("role = 'employee'", 401),
                        ("is_active = false", 401)):
        world.owner(f"UPDATE users SET {sql} WHERE user_id = :u", u=b.manager.user_id)
        assert decide(world, b.manager, request).status_code in (status, 403)
    assert stored(world, request).status == "pending"


def test_leftover_request_does_not_block_the_new_branch(world, sides):  # noqa: F811
    a, b, request = sides.a, sides.b, ask(world, sides)
    world.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=b.branch_id, u=a.employee.user_id)
    assert request_move(world, b.manager, a.employee, a.branch_id).status_code == 201
    assert stored(world, request).status == "invalid"


# Concurrency; the fixture [sqlstates] fails every test with a deadlock


@pytest.mark.parametrize("attempt", range(3))
@pytest.mark.parametrize("decisions", [
    ("approve",) * 5, ("approve", "reject"), ("approve", "cancel")])
def test_a_request_is_decided_once(world, sides, decisions, attempt):  # noqa: F811
    a, b, request = sides.a, sides.b, ask(world, sides)
    results = run_together([
        lambda d=d: decide(world, a.manager if d == "cancel" else b.manager, request, d)
        for d in decisions])
    assert sorted(codes(results)) == [200] + [409] * (len(decisions) - 1)
    (won,) = [r.json()["status"] for r in results if r.status_code == 200]
    assert stored(world, request).status == won
    assert user(world, a.employee, "branch_id") == (
        b.branch_id if won == "approved" else a.branch_id)
    assert world.scalar("SELECT count(*) FROM user_branch_history WHERE user_id = :u",
                        u=a.employee.user_id) == 1 + (won == "approved")
    assert len(events(world, a.employee)) == 2


@pytest.mark.parametrize("attempt", range(3))
def test_an_employee_is_requested_once(world, sides, attempt):  # noqa: F811
    results = run_together([
        lambda: request_move(world, sides.a.manager, sides.a.employee)] * 4)
    assert sorted(codes(results)) == [201, 409, 409, 409]


@pytest.mark.parametrize("approve_first", [True, False])
@pytest.mark.parametrize("operation", ["demote", "disable"])
def test_approval_meets_the_removal_of_a_manager(  # noqa: F811
    world, sides, overtake, operation, approve_first
):
    """The manager who asked, or the one who decides, is removed at the same moment."""
    a, b = sides.a, sides.b
    remover = second_manager(world)
    world.headers(remover)
    request = ask(world, sides)
    calls = [lambda: decide(world, b.manager, request),
             lambda: change(world, remover, a.manager, operation)]
    if approve_first:
        approved, removed = overtake(*calls, after=DECISION_OR_LOCK)
    else:
        removed, approved = overtake(*calls[::-1], after=DECISION_OR_LOCK)
    assert codes([approved, removed]) == [200 if approve_first else 409, 200]
    assert stored(world, request).status == ("approved" if approve_first else "invalid")


# SQL as the API's login


def test_sql_cannot_move_or_decide(world, sides, attacker):  # noqa: F811
    a, b, who = sides.a, sides.b, sides.a.employee
    request = ask(world, sides)
    before = sides.snapshot(), stored(world, request)
    ids = {"u": who.user_id, "a": a.branch_id, "b": b.branch_id, "r": request,
           "ma": a.manager.user_id, "mb": b.manager.user_id}
    for actor in (None, a.manager, b.manager, a.delegate, SimpleNamespace(user_id=0)):
        for sql in (
            "UPDATE users SET branch_id = :b WHERE user_id = :u",
            "UPDATE users SET branch_id = :b, address = 'x' WHERE user_id = :u",
            "UPDATE employee_transfer_requests SET status = 'approved'",
            "DELETE FROM employee_transfer_requests",
            "TRUNCATE employee_transfer_requests",
            """INSERT INTO employee_transfer_requests
                   (user_id, from_branch_id, to_branch_id, reason, requested_by_user_id)
               VALUES (:u, :a, :b, 'forged', :ma)""",
            """INSERT INTO user_branch_history
                   (user_id, old_branch_id, new_branch_id, changed_by_user_id)
               VALUES (:u, :a, :b, :ma)""",
            """INSERT INTO user_audit_events
                   (event_type, actor_user_id, target_user_id, branch_id, changes)
               VALUES ('employee_transfer_approved', :mb, :u, :b, '{}')""",
            """INSERT INTO auth_audit_events
                   (event_type, actor_user_id, target_user_id, branch_id)
               VALUES ('employee_transfer_approved', :mb, :u, :b)""",
            "SELECT finex_private.close_employee_transfer(:r, 'approved', :mb, NULL)",
        ):
            attacker.refused("42501", (sql, ids), actor=actor)
        if actor is not b.manager:
            attacker.refused("42501", (
                "SELECT finex_api_decide_employee_transfer(:r, true, NULL)", ids), actor=actor)
        if actor is not a.manager:
            attacker.refused("42501", (
                "SELECT finex_api_cancel_employee_transfer(:r, NULL)", ids), actor=actor)
            attacker.refused("42501", (
                "SELECT finex_api_request_employee_transfer(:u, :b, 'forged', NULL)", ids),
                actor=actor)
    assert (sides.snapshot(), stored(world, request)) == before
    attacker.refused("FX409", (
        "SELECT finex_api_request_employee_transfer(:u, :b, NULL, NULL)", ids),
        actor=a.manager)


def test_requests_are_history_for_everyone(world, sides):  # noqa: F811
    """Not even the owner of the table rewrites them."""
    request = ask(world, sides)
    for sql in ("UPDATE employee_transfer_requests SET reason = 'other' WHERE request_id = :r",
                """UPDATE employee_transfer_requests SET status = 'rejected', to_branch_id = 1,
                   decided_by_user_id = user_id, decided_at = now() WHERE request_id = :r""",
                "DELETE FROM employee_transfer_requests WHERE request_id = :r"):
        with pytest.raises(DBAPIError, match="decided once and never deleted"):
            world.owner(sql, r=request)
    with pytest.raises(DBAPIError, match="decided once and never deleted"):
        world.owner("TRUNCATE employee_transfer_requests")
    assert decide(world, sides.b.manager, request, "reject").status_code == 200
    with pytest.raises(DBAPIError, match="decided once and never deleted"):
        world.owner("UPDATE employee_transfer_requests SET status = 'approved'"
                    " WHERE request_id = :r", r=request)


# Demotion


@pytest.fixture
def boss(world):  # noqa: F811
    """An employee with attendance, promoted to a second manager with every permission."""
    who = world.new_employee(world.manager.branch_id)
    world.session(who)
    world.owner("UPDATE users SET role = 'manager', " + ", ".join(
        f"{f} = true" for f in PERMISSION_FIELDS.values()) + " WHERE user_id = :u",
        u=who.user_id)
    return who


def permissions(world, who):  # noqa: F811
    row = account_row(world, who)
    return {f for f in PERMISSION_FIELDS.values() if row[f]}


# What the API reports for an employee: also what every employee has, stored or not.
BY_ROLE = {PERMISSION_FIELDS[p] for p in EMPLOYEE_PERMISSIONS}
MANAGER_PATHS = ("/api/users", "/auth/audit-log", "/auth/password-reset-requests", PATH,
                 "/api/attendance/display-devices")


def test_demoted_manager_starts_again_as_an_employee(world, boss, signed_in):  # noqa: F811
    sessions = [signed_in(boss), signed_in(boss, remember=True)]
    other = signed_in(world.manager)

    def opened(session):
        bearer = {"Authorization": f"Bearer {session['access_token']}"}
        return {world.http.get(path, headers=bearer).status_code for path in MANAGER_PATHS}

    assert opened(sessions[0]) == {200}
    before = account_row(world, boss)
    kept = """SELECT jsonb_build_object(
                  'attendance', (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.attendance_id)
                                 FROM attendance_records t WHERE user_id = :u),
                  'wages', (SELECT jsonb_agg(to_jsonb(t) ORDER BY history_id)
                            FROM user_wage_history t WHERE user_id = :u),
                  'branches', (SELECT jsonb_agg(to_jsonb(t) ORDER BY history_id)
                               FROM user_branch_history t WHERE user_id = :u),
                  'audit', (SELECT jsonb_agg(to_jsonb(t) ORDER BY event_id)
                            FROM user_audit_events t WHERE target_user_id = :u
                              AND NOT changes ? 'role'))"""
    history = world.scalar(kept, u=boss.user_id)
    assert history["attendance"]

    demoted = change(world, world.manager, boss, "demote")
    assert demoted.status_code == 200, demoted.text
    assert set(MANAGER_PERMISSION_FIELDS) == set(PERMISSION_FIELDS.values()) - {
        "can_issue_transfers", "can_payout_transfers"}
    assert {f for f in MANAGER_PERMISSION_FIELDS if demoted.json()[f]} == BY_ROLE
    assert account_row(world, boss) == before | {"role": "employee"} | dict.fromkeys(
        MANAGER_PERMISSION_FIELDS, False)
    assert world.scalar(kept, u=boss.user_id) == history
    changes = world.scalar("""SELECT changes FROM user_audit_events WHERE target_user_id = :u
                              ORDER BY event_id DESC LIMIT 1""", u=boss.user_id)
    assert changes == {"role": {"old": "manager", "new": "employee"},
                       "permissions": {"old": list(MANAGER_PERMISSION_FIELDS), "new": []}}

    for session in sessions:
        assert active(world, session["session_id"]) == (False, 0)
        assert opened(session) == {401}
        assert me(world, session["access_token"]).status_code == 401
        assert refresh(world, session["refresh_token"]).status_code == 401
    for table in ("auth_sessions", "auth_refresh_tokens"):
        assert world.scalar(f"SELECT count(*) FROM {table} WHERE user_id = :u"
                            " AND revoked_at IS NULL", u=boss.user_id) == 0
    assert active(world, other["session_id"]) == (True, 1)

    again = signed_in(boss)
    assert opened(again) == {403}
    profile = me(world, again["access_token"]).json()
    assert profile["role"] == "employee"
    assert {f for f in PERMISSION_FIELDS.values() if profile[f]} == BY_ROLE | {
        "can_issue_transfers", "can_payout_transfers"}


def test_demotion_keeps_its_rules(world, boss, signed_in):  # noqa: F811
    session = signed_in(boss)
    delegate = world.new_employee(world.manager.branch_id)
    world.owner("UPDATE users SET can_manage_users = true WHERE user_id = :u",
                u=delegate.user_id)
    before = account_row(world, boss)
    for actor in (world.other_manager, delegate, world.employee, boss):
        assert change(world, actor, boss, "demote").status_code == 403
    # Together with a move, or the only manager of a branch.
    assert users(world, world.manager, "PATCH", f"/{boss.user_id}", {
        "role": "employee", "branch_id": world.other_manager.branch_id}).status_code == 403
    only = world.other_manager
    assert change(world, only, only, "demote").status_code == 403
    assert managers_left(world, only.branch_id) == 1
    assert account_row(world, boss) == before
    assert active(world, session["session_id"]) == (True, 1)


def test_demoted_password_and_name_change_in_one_request(world, boss, signed_in):  # noqa: F811
    session = signed_in(boss)
    name = f"new-{uuid4().hex[:8]}"
    assert users(world, world.manager, "PATCH", f"/{boss.user_id}", {
        "role": "employee", "username": name,
        "branch_id": world.manager.branch_id}).status_code == 200
    assert (user(world, boss, "username"), user(world, boss, "role")) == (name, "employee")
    assert active(world, session["session_id"]) == (False, 0)


def test_sql_demotion_has_the_same_effect(world, boss, signed_in, attacker):  # noqa: F811
    session = signed_in(boss)
    sql = f"""UPDATE users SET role = 'employee', can_manage_users = true,
                               can_view_customers = true WHERE user_id = {boss.user_id}"""
    for actor in (None, world.other_manager, world.employee, boss):
        attacker.refused("42501", (sql, {}), actor=actor)
    assert active(world, session["session_id"]) == (True, 1)
    attacker((sql, {}), actor=world.manager)
    assert permissions(world, boss) == {"can_issue_transfers", "can_payout_transfers"}
    assert active(world, session["session_id"]) == (False, 0)
    assert me(world, session["access_token"]).status_code == 401
    # The demoted one gets nothing back.
    for sql in ("role = 'manager'", "can_manage_users = true"):
        attacker.refused("42501", (
            f"UPDATE users SET {sql} WHERE user_id = {boss.user_id}", {}), actor=boss)
    attacker.refused("42501", (
        f"UPDATE auth_sessions SET revoked_at = NULL WHERE user_id = {boss.user_id}", {}),
        actor=boss)


@pytest.mark.parametrize("attempt", range(3))
def test_no_session_survives_a_demotion(world, boss, signed_in, attempt):  # noqa: F811
    session = signed_in(boss)
    refreshed, demoted = run_together([
        lambda: refresh(world, session["refresh_token"]),
        lambda: change(world, world.manager, boss, "demote")])
    assert demoted.status_code == 200 and refreshed.status_code in (200, 401)
    if refreshed.status_code == 200:
        assert me(world, refreshed.json()["access_token"]).status_code == 401
        assert refresh(world, refreshed.json()["refresh_token"]).status_code == 401
    assert active(world, session["session_id"]) == (False, 0)
