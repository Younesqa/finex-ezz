"""PostgreSQL tests of user management that meets itself, attendance, transfers and
sign-ins: no deadlock, and the second request is judged by what the first one left.

The overlap is forced by the fixtures of test_attendance_concurrency_postgres.py, whose
[sqlstates] fails every test in which PostgreSQL reports a deadlock.
"""

import re
from uuid import uuid4

import pytest

from app.core.security import hash_password
from tests.test_attendance_api_postgres import HOUR, START, run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    hold_both,
    overtake,
    promote,
    second_manager,
    sqlstates,
)
from tests.test_attendance_corrections_postgres import END, correct
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

PASSWORD = "Known-Password-1!"


# Decisions about transfer requests lock inside a function.
DECISION_OR_LOCK = re.compile(
    r"finex_api_(decide|cancel)_employee|FROM users\s.*FOR (NO KEY )?UPDATE", re.DOTALL)


def request_move(world, actor, target, branch=None):  # noqa: F811
    return world.http.post("/api/employee-transfers", headers=world.headers(actor), json={
        "user_id": target.user_id, "reason": "حاجة العمل في الفرع الآخر",
        "to_branch_id": branch or world.other_manager.branch_id})


def decide(world, actor, request, decision="approve"):  # noqa: F811
    return world.http.post(f"/api/employee-transfers/{request}/{decision}",
                           headers=world.headers(actor))


def approval(world, actor, target):  # noqa: F811
    """[actor] asks now. The result approves as the manager of the other branch."""
    asked = request_move(world, actor, target)
    assert asked.status_code == 201, asked.text
    world.headers(world.other_manager)
    return lambda: decide(world, world.other_manager, asked.json()["request_id"])


def change(world, actor, target, operation):  # noqa: F811
    if operation == "move":
        asked = request_move(world, actor, target)
        return asked if asked.status_code != 201 else decide(
            world, world.other_manager, asked.json()["request_id"])
    path, method, body = {
        "address": ("", "PATCH", {"address": "Hebron"}),
        "username": ("", "PATCH", {"username": f"new-{uuid4().hex[:10]}"}),
        "demote": ("", "PATCH", {"role": "employee"}),
        "disable": ("/status", "PATCH", {"is_active": False}),
        "permissions": ("/permissions", "PATCH", {"can_view_customers": True}),
        "wage": ("/hourly-wage", "PATCH", {"hourly_wage_ils": "31.00"}),
        "reset": ("/reset-password", "POST", None),
    }[operation]
    return world.http.request(method, f"/api/users/{target.user_id}{path}", json=body,
                              headers=world.headers(actor))


def codes(results):
    assert all(r.status_code != 500 for r in results), [r.text for r in results]
    return [r.status_code for r in results]


def user(world, who, column):  # noqa: F811
    return world.scalar(f"SELECT {column} FROM users WHERE user_id = :u", u=who.user_id)


def audits(world, who):  # noqa: F811
    return world.scalar("SELECT count(*) FROM user_audit_events WHERE target_user_id = :u",
                        u=who.user_id)


@pytest.fixture
def managers(world):  # noqa: F811
    return second_manager(world), second_manager(world)


@pytest.mark.parametrize("first, second", [
    ("address", "address"), ("username", "username"), ("wage", "wage"),
    ("address", "username"), ("wage", "address"),
])
def test_managers_edit_each_other(world, hold_both, managers, first, second):  # noqa: F811
    a, b = managers
    assert codes(hold_both(lambda: change(world, a, b, first),
                           lambda: change(world, b, a, second))) == [200, 200]
    assert (audits(world, a), audits(world, b)) == (1, 1)


@pytest.mark.parametrize("operation, column, untouched", [
    ("disable", "is_active", True),
    ("demote", "role", "manager"),
    ("reset", "must_change_password", False),
])
def test_only_one_of_two_managers_removes_the_other(
    world, hold_both, managers, operation, column, untouched  # noqa: F811
):
    """The loser is no longer a signed-in manager when its turn comes."""
    a, b = managers
    results = hold_both(lambda: change(world, a, b, operation),
                        lambda: change(world, b, a, operation))
    assert sorted(codes(results)) == [200, 403]
    assert [user(world, m, column) for m in managers].count(untouched) == 1
    assert audits(world, a) + audits(world, b) == 1


def test_managers_do_not_step_down(world, managers):  # noqa: F811
    for manager in managers:
        assert change(world, manager, manager, "demote").status_code == 403
        assert user(world, manager, "role") == "manager" and audits(world, manager) == 0


@pytest.mark.parametrize("edit_first", [False, True])
@pytest.mark.parametrize("operation", [
    "address", "username", "wage", "permissions", "move", "disable", "reset"])
def test_edit_meets_a_scan_of_the_employee(
    world, overtake, operation, edit_first  # noqa: F811
):
    who, code = world.employee, world.code()
    world.headers(who)
    calls = [lambda: world.scan(who, code),
             approval(world, world.manager, who) if operation == "move" else
             lambda: change(world, world.manager, who, operation)]
    if edit_first:
        edited, scanned = overtake(*calls[::-1], after=DECISION_OR_LOCK)
    else:
        scanned, edited = overtake(*calls)
    refused = edit_first and operation == "disable"
    assert codes([edited, scanned]) == [200, 403 if refused else 200]
    assert world.events(who) == (not refused)
    assert audits(world, who) == (2 if operation == "move" else 1)
    if not refused:
        moved = edit_first and operation == "move"
        branch = (world.other_manager if moved else world.manager).branch_id
        assert scanned.json()["attendance"]["branch_id"] == branch


@pytest.mark.parametrize("edit_first", [False, True])
@pytest.mark.parametrize("review", ["correct", "approve"])
@pytest.mark.parametrize("operation", ["username", "wage", "disable"])
def test_edit_meets_a_review_of_the_employee(
    world, overtake, operation, review, edit_first  # noqa: F811
):
    who, other = world.employee, second_manager(world)
    record = world.session(who)
    calls = [
        lambda: (correct(world, record, world.manager, end=END - HOUR)
                 if review == "correct" else world.approve_http(record, world.manager)),
        lambda: change(world, other, who, operation),
    ]
    assert codes(overtake(*(calls[::-1] if edit_first else calls))) == [200, 200]
    assert audits(world, who) == 2
    if review == "approve":     # the wage in force at check-in, not the new one
        assert str(world.row(record).pay_amount) == "160.00"


@pytest.mark.parametrize("operation", ["address", "username", "wage", "disable"])
def test_edit_meets_a_transfer_of_the_employee(world, hold_both, operation):  # noqa: F811
    """A transfer locks its branches and then refers to the employee; an edit has locked
    the employee and then refers to the branch."""
    who = world.employee
    world.owner("UPDATE users SET can_issue_transfers = true WHERE user_id = :u",
                u=who.user_id)
    transfer = {**world.headers(who), "Idempotency-Key": str(uuid4())}
    results = hold_both(
        lambda: world.http.post("/transfers", json=world.payload, headers=transfer),
        lambda: change(world, world.manager, who, operation))
    transferred, edited = codes(results)
    # Who is disabled before the transfer reads the account issues none.
    refused = operation == "disable" and transferred == 403
    assert edited == 200 and (refused or transferred == 201), results[0].text
    assert world.transfer_count() == (not refused)
    assert audits(world, who) == 1


# Both statements lock the cashboxes of the employee.
CASHBOX_LOCKED = re.compile(r"finex_api_(collect_transfer|decide_employee)")


@pytest.mark.parametrize("attempt", range(3))
@pytest.mark.parametrize("forced", [False, True])
def test_move_meets_a_collection_of_the_employee(
    world, hold_both, forced, attempt  # noqa: F811
):
    """The collection fills the cashbox that the move needs empty: one of them happens,
    whole, and without a deadlock."""
    who = world.employee
    world.owner("UPDATE users SET can_issue_transfers = true WHERE user_id = :u",
                u=who.user_id)
    box = world.scalar("""SELECT cashbox_id FROM cashboxes WHERE user_id = :u AND is_active
                          AND currency_id = :c""", u=who.user_id,
                       c=world.payload["currency_id"])

    def post(path, body):
        return world.http.post(path, json=body, headers={
            **world.headers(who), "Idempotency-Key": str(uuid4())})

    issued = post("/transfers", world.payload)
    assert issued.status_code == 201, issued.text
    path = f"/transfers/{issued.json()['transfer']['transaction_id']}/collect"
    before = user(world, who, "branch_id")
    calls = [lambda: post(path, {"cashbox_id": box}),
             approval(world, world.manager, who)]
    collected, moved = (hold_both(*calls, after=CASHBOX_LOCKED) if forced
                        else run_together(calls))
    codes([collected, moved])
    now = user(world, who, "branch_id")
    balance = world.scalar("SELECT balance FROM cashboxes WHERE cashbox_id = :b", b=box)
    if moved.status_code == 200:
        # Refused as someone else's request, or because the old cashbox is closed.
        assert collected.status_code in (400, 403, 409), collected.text
        assert balance == 0 and now == world.other_manager.branch_id
    else:
        assert (collected.status_code, moved.status_code) == (200, 409), collected.text
        assert balance > 0 and now == before
    assert audits(world, who) == 1 + (moved.status_code == 200)


def test_rename_meets_a_move_out_of_the_branch(world, overtake):  # noqa: F811
    """The rename waits for the move and is judged by the branch that it left."""
    who, other = world.employee, second_manager(world)
    name = user(world, who, "username")
    world.headers(other)
    moved, renamed = overtake(approval(world, world.manager, who),
                              lambda: change(world, other, who, "username"),
                              after=DECISION_OR_LOCK)
    assert codes([moved, renamed]) == [200, 403]
    assert user(world, who, "username") == name and audits(world, who) == 2


@pytest.mark.parametrize("operation", ["disable", "reset", "address"])
def test_edit_meets_a_refresh_of_the_session(world, hold_both, operation):  # noqa: F811
    who = world.employee
    world.owner("UPDATE users SET password_hash = :h WHERE user_id = :u",
                h=hash_password(PASSWORD), u=who.user_id)
    name = user(world, who, "username")
    signed_in = world.http.post("/auth/login", json={"username": name, "password": PASSWORD})
    assert signed_in.status_code == 200, signed_in.text

    def refresh(token):
        return world.http.post("/auth/refresh", json={"refresh_token": token})

    world.headers(world.manager)
    refreshed, edited = hold_both(
        lambda: refresh(signed_in.json()["refresh_token"]),
        lambda: change(world, world.manager, who, operation))
    assert edited.status_code == 200, edited.text
    if operation == "address":
        assert refreshed.status_code == 200, refreshed.text
        return
    # Whoever came first, no session or token survives.
    assert refreshed.status_code in (200, 401), refreshed.text
    if refreshed.status_code == 200:
        assert refresh(refreshed.json()["refresh_token"]).status_code == 401
    for table in ("auth_sessions", "auth_refresh_tokens"):
        assert world.scalar(f"SELECT count(*) FROM {table}"
                            " WHERE user_id = :u AND revoked_at IS NULL", u=who.user_id) == 0
