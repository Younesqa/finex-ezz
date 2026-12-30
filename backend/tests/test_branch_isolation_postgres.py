"""PostgreSQL tests: accounts are read and changed only within their branch.

Over HTTP, for every route that names an account, and with SQL as the login of the API.
"""

import base64
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.core.permissions import PERMISSION_FIELDS
from app.schemas.user import UserUpdate
from tests.test_attendance_api_postgres import world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    hold_both,
    overtake,
    second_manager,
    sqlstates,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import account, attacker, users  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import (
    DECISION_OR_LOCK,
    approval,
    change,
    codes,
    user,
)

IMAGE = base64.b64encode(b"\xff\xd8\xff\xe0another-image").decode()

# Every change of an account over HTTP: method, path after the account, body.
FIELDS = {
    "full_name_ar": "اسم آخر", "full_name_en": "Another Name", "identity_number": "987650123",
    "id_image_base64": IMAGE, "phone": "0599000111", "address": "Hebron", "branch_id": None,
    "role": "manager", "username": "another-name",
}
CHANGES = {
    **{field: ("PATCH", "", {field: value}) for field, value in FIELDS.items()},
    "role down": ("PATCH", "", {"role": "employee"}),
    "disable": ("PATCH", "/status", {"is_active": False}),
    "enable": ("PATCH", "/status", {"is_active": True}),
    **{field: ("PATCH", "/permissions", {field: True})
       for field in PERMISSION_FIELDS.values()},
    "revoke": ("PATCH", "/permissions", {"can_issue_transfers": False}),
    "wage": ("PATCH", "/hourly-wage", {"hourly_wage_ils": "99.00"}),
    "reset": ("POST", "/reset-password", None),
}
READS = ("", "/id-image", "/branch-history", "/wage-history", "/audit-log")


@pytest.fixture
def sides(world, tmp_path, monkeypatch):  # noqa: F811
    """Branches A and B, each with a manager, a delegate and a complete employee."""
    monkeypatch.setattr(settings, "EMPLOYEE_ID_IMAGE_STORAGE_DIR", tmp_path)

    def side(manager):
        delegate = world.new_employee(manager.branch_id)
        world.owner("UPDATE users SET can_manage_users = true WHERE user_id = :u",
                    u=delegate.user_id)
        created = users(world, manager, "POST", body=account(
            manager.branch_id, hourly_wage_ils="20.00"))
        assert created.status_code == 201, created.text
        employee = SimpleNamespace(user_id=created.json()["user_id"],
                                   branch_id=manager.branch_id)
        world.headers(employee)
        world.owner("""INSERT INTO password_reset_requests (user_id, branch_id, expires_at)
                       VALUES (:u, :b, now() + interval '1 hour')""",
                    u=employee.user_id, b=employee.branch_id)
        for actor in (manager, delegate):
            world.headers(actor)
        return SimpleNamespace(manager=manager, delegate=delegate, employee=employee,
                               branch_id=manager.branch_id)

    def snapshot():
        """All accounts and every record that a change of an account can write."""
        with world.engine.connect() as conn:
            rows = {table: conn.execute(text(
                f"SELECT string_agg(t::text, '|' ORDER BY t::text) FROM {table} t")).scalar()
                for table in ("users", "user_audit_events", "auth_audit_events",
                              "user_branch_history", "user_wage_history", "auth_sessions",
                              "password_reset_requests")}
        return rows | {"files": sorted((f.name, f.read_bytes()) for f in tmp_path.iterdir())}

    return SimpleNamespace(a=side(world.manager), b=side(world.other_manager),
                           snapshot=snapshot)


def attack(world, actor, target, name):  # noqa: F811
    method, path, body = CHANGES[name]
    if name == "branch_id":
        body = {"branch_id": actor.branch_id}
    return users(world, actor, method, f"/{target.user_id}{path}", body)


def test_every_route_of_accounts_is_covered(world):  # noqa: F811
    """A new route or field must be added here, and so be tested."""
    routes = {(method.upper(), path.removeprefix("/api/users"))
              for path, methods in world.http.app.openapi()["paths"].items()
              if path.startswith("/api/users") for method in methods}
    tested = {(m, "/{user_id}" + path) for m, path, _ in CHANGES.values()}
    tested |= {("GET", "/{user_id}" + path) for path in READS}
    assert routes == tested | {("GET", ""), ("POST", ""), ("POST", "/extract-document")}
    assert set(UserUpdate.model_fields) == set(FIELDS)


def test_nobody_changes_accounts_of_another_branch(world, sides):  # noqa: F811
    for own, other in ((sides.a, sides.b), (sides.b, sides.a)):
        before = sides.snapshot()
        for actor in (own.manager, own.delegate):
            for target in (other.employee, other.manager, other.delegate):
                for name in CHANGES:
                    refused = attack(world, actor, target, name)
                    assert refused.status_code == 403, (name, refused.text)
                # Neither query nor body decides the branch.
                forged = world.http.patch(
                    f"/api/users/{target.user_id}", params={"branch_id": other.branch_id},
                    json={"branch_id": other.branch_id, "address": "x"},
                    headers=world.headers(actor))
                assert forged.status_code == 403, forged.text
        assert sides.snapshot() == before


def test_nobody_reads_accounts_of_another_branch(world, sides):  # noqa: F811
    for own, other in ((sides.a, sides.b), (sides.b, sides.a)):
        for actor in (own.manager, own.delegate):
            for path in READS:
                refused = users(world, actor, "GET", f"/{other.employee.user_id}{path}")
                assert refused.status_code == 403, (path, refused.text)
            assert users(world, actor, "GET",
                         f"?branch_id={other.branch_id}").status_code == 403
            name = user(world, other.employee, "username")
            assert users(world, actor, "GET", f"?search={name}").json() == []
            listed = users(world, actor, "GET", "?limit=100").json()
            assert {u["branch_id"] for u in listed} == {own.branch_id}
            assert {own.manager.user_id, own.employee.user_id} <= {
                u["user_id"] for u in listed}


def test_own_branch_is_managed_as_before(world, sides):  # noqa: F811
    a = sides.a
    for path in READS:
        seen = users(world, a.manager, "GET", f"/{a.employee.user_id}{path}")
        assert seen.status_code == 200, (path, seen.text)
        # A delegate still sees neither wages nor ID images.
        assert users(world, a.delegate, "GET", f"/{a.employee.user_id}{path}").status_code == (
            403 if path in ("/id-image", "/wage-history") else 200)
    for name in CHANGES:
        if name in ("branch_id", "role", "role down"):
            continue
        body = CHANGES[name][2]
        done = attack(world, a.manager, a.employee, name)
        assert done.status_code == 200, (name, done.text)
        for field, value in (body or {}).items():
            if field in done.json():
                assert str(done.json()[field]) == str(value)
    for name in ("address", "phone", "username"):
        if name == "username":
            world.owner("UPDATE users SET username = 'x' || user_id WHERE user_id = :u",
                        u=a.employee.user_id)
        assert attack(world, a.delegate, a.employee, name).status_code == 200
    assert attack(world, a.manager, a.manager, "address").status_code == 200
    # The app sends the present branch with every edit.
    assert users(world, a.manager, "PATCH", f"/{a.employee.user_id}",
                 {"branch_id": a.branch_id, "phone": "0599000222"}).status_code == 200
    # An employee who was moved belongs to the other branch.
    rights = {f: False for f in PERMISSION_FIELDS.values() if f.startswith("can_manage")}
    assert users(world, a.manager, "PATCH", f"/{a.employee.user_id}/permissions",
                 rights).status_code == 200
    moved = change(world, a.manager, a.employee, "move")
    assert moved.status_code == 200, moved.text
    assert attack(world, a.manager, a.employee, "address").status_code == 403
    assert attack(world, sides.b.manager, a.employee, "address").status_code == 200


def test_employees_keep_their_self_service(world, sides):  # noqa: F811
    who = sides.a.employee
    me = world.http.get("/auth/me", headers=world.headers(who))
    assert me.status_code == 200 and me.json()["user_id"] == who.user_id
    world.owner("UPDATE users SET must_change_password = false WHERE user_id = :u",
                u=who.user_id)
    assert users(world, who, "GET", f"/{who.user_id}/id-image").status_code == 200
    before = sides.snapshot()
    for target in (who, sides.a.manager, sides.b.employee):
        for name in CHANGES:
            assert attack(world, who, target, name).status_code == 403
    assert users(world, who, "GET", f"/{sides.b.employee.user_id}/id-image").status_code == 403
    assert sides.snapshot() == before


def test_reset_requests_stay_in_the_branch(world, sides):  # noqa: F811
    a, b = sides.a, sides.b

    def reset(manager, who):
        request = world.scalar("SELECT request_id FROM password_reset_requests"
                               " WHERE user_id = :u", u=who.user_id)
        return world.http.post(f"/auth/password-reset-requests/{request}/reset",
                               headers=world.headers(manager))

    def listed(manager):
        rows = world.http.get("/auth/password-reset-requests",
                              headers=world.headers(manager)).json()
        return {r["username"] for r in rows}

    assert user(world, b.employee, "username") in listed(b.manager) - listed(a.manager)
    before = sides.snapshot()
    refused = reset(a.manager, b.employee)
    assert refused.status_code == 403 and "temporary_password" not in refused.text
    after = sides.snapshot()
    # The attempt is recorded for the branch of the actor; nothing else is written.
    assert {k for k in before if before[k] != after[k]} == {"auth_audit_events"}
    assert world.scalar("""SELECT event_type || ':' || branch_id FROM auth_audit_events
                           ORDER BY event_id DESC LIMIT 1""") == (
        f"password_reset_denied:{a.branch_id}")
    # An employee who moved after asking belongs to the new branch.
    assert change(world, a.manager, a.employee, "move").status_code == 200
    stored = user(world, a.employee, "password_hash")
    assert reset(a.manager, a.employee).status_code == 403
    assert user(world, a.employee, "password_hash") == stored
    assert reset(b.manager, b.employee).status_code == 200


# Opening and moving accounts


def test_accounts_are_opened_in_the_own_branch_or_a_new_one(world, sides):  # noqa: F811
    a, b = sides.a, sides.b
    before = sides.snapshot()
    for actor in (a.manager, a.delegate):
        assert users(world, actor, "POST", body=account(b.branch_id)).status_code == 403
    assert sides.snapshot() == before
    new = world.owner("""INSERT INTO branches (branch_name, location, phone)
                         VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    assert users(world, a.manager, "POST",
                 body=account(new, can_manage_users=True)).status_code == 403
    first = users(world, a.manager, "POST", body=account(new))
    assert first.status_code == 201, first.text
    # Opened, but from then on an account of the other branch.
    assert users(world, a.manager, "PATCH", f"/{first.json()['user_id']}",
                 {"address": "x"}).status_code == 403


def test_no_account_brings_user_management_into_another_branch(world, sides):  # noqa: F811
    """Else A resets the password of a delegate, moves them to B and manages B's accounts."""
    a, b = sides.a, sides.b
    before = sides.snapshot()
    assert change(world, a.manager, a.delegate, "move").status_code == 409
    assert sides.snapshot() == before
    assert users(world, a.manager, "PATCH", f"/{a.delegate.user_id}/permissions",
                 {"can_manage_users": False}).status_code == 200
    assert change(world, a.manager, a.delegate, "move").status_code == 200
    assert attack(world, a.delegate, b.employee, "address").status_code == 403
    assert users(world, b.manager, "PATCH", f"/{a.delegate.user_id}/permissions",
                 {"can_manage_users": True}).status_code == 200


# SQL as the API's login


def test_sql_changes_no_column_of_another_branch(world, sides, attacker):  # noqa: F811
    a, b = sides.a, sides.b
    with world.engine.connect() as conn:
        columns = conn.execute(text(
            """SELECT column_name, data_type FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'users'""")).all()
    colleague = world.new_employee(b.branch_id)     # of the branch, but no user admin
    before = sides.snapshot()
    assert len(columns) >= 27
    for name, kind in columns:
        value = {"boolean": f"NOT {name}", "integer": f"coalesce({name}, 0) + 1",
                 "numeric": f"coalesce({name}, 0) + 1"}.get(
            kind, f"{name} - interval '1 day'" if kind.startswith("timestamp") else "'manager'")
        if name == "role":
            value = "CASE role WHEN 'manager' THEN 'employee' ELSE 'manager' END"
        for actor in (a.manager, a.delegate, None, colleague, SimpleNamespace(user_id=0)):
            for target in (b.employee, b.manager):
                # PostgreSQL itself never changes the identity column.
                attacker.refused("428C9" if name == "user_id" else "42501", (
                    f"UPDATE users SET {name} = {value} WHERE user_id = {target.user_id}", {}),
                    actor=actor)
    assert sides.snapshot() == before
    # With the proof of the own branch, the same kind of statement works.
    attacker((f"UPDATE users SET address = 'x' WHERE user_id = {b.employee.user_id}", {}),
             actor=b.manager)
    assert user(world, b.employee, "address") == "x"


def test_sql_opens_and_moves_no_accounts_across_branches(world, sides, attacker):  # noqa: F811
    a, b = sides.a, sides.b
    insert = """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                   created_by_user_id, can_manage_users)
                VALUES (:b, 'x', :n, 'x', 'employee', :c, :m)"""
    new = world.owner("""INSERT INTO branches (branch_name, location, phone)
                         VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    for branch, admin in ((b.branch_id, False), (b.branch_id, True), (new, True)):
        attacker.refused("42501", (insert, {
            "b": branch, "n": uuid4().hex, "c": a.manager.user_id, "m": admin}), actor=a.manager)
    attacker.refused("42501", (
        f"UPDATE users SET branch_id = {b.branch_id} WHERE user_id = {a.delegate.user_id}", {}),
        actor=a.manager)
    # Pulling in first, or oneself over, does not help either.
    for who, to in ((b.employee, a), (a.manager, b)):
        attacker.refused("42501", (
            f"UPDATE users SET branch_id = {to.branch_id} WHERE user_id = {who.user_id}", {}),
            actor=a.manager)
    attacker((insert, {"b": new, "n": uuid4().hex, "c": a.manager.user_id, "m": False}),
             actor=a.manager)


def test_sql_writes_no_records_about_accounts_of_another_branch(  # noqa: F811
    world, sides, attacker
):
    a, b = sides.a, sides.b
    history = """INSERT INTO user_branch_history
                     (user_id, old_branch_id, new_branch_id, effective_at, changed_by_user_id)
                 VALUES (:u, :o, :n, now(), :a)"""
    wage = """INSERT INTO user_wage_history
                  (user_id, old_wage_ils, new_wage_ils, effective_at, changed_by_user_id)
              VALUES (:u, 20, 0, now(), :a)"""
    events = [f"""INSERT INTO {table} (event_type, actor_user_id, target_user_id, branch_id{more})
                  VALUES (:k, :a, :u, :n{value})"""
              for table, more, value in (("user_audit_events", ", changes", ", '{}'"),
                                         ("auth_audit_events", "", ""))]
    before = sides.snapshot()
    values = {"u": b.employee.user_id, "a": a.manager.user_id, "n": a.branch_id}
    for old in (None, b.branch_id):
        attacker.refused("42501", (history, values | {"o": old}), actor=a.manager)
    attacker.refused("42501", (wage, {"u": values["u"], "a": values["a"]}), actor=a.manager)
    for sql in events:
        for kind in ("user_updated", "user_created", "user_password_reset"):
            attacker.refused("42501", (sql, values | {"k": kind}), actor=a.manager)
    assert sides.snapshot() == before


# Concurrency; the fixture [sqlstates] fails every test with a deadlock


@pytest.mark.parametrize("name", [
    "address", "id_image_base64", "disable", "can_manage_users", "wage", "reset", "role"])
def test_change_that_waits_for_a_move_is_refused(world, sides, overtake, name):  # noqa: F811
    who, other = sides.a.employee, second_manager(world)
    world.headers(other)
    moved, late = overtake(approval(world, sides.a.manager, who),
                           lambda: attack(world, other, who, name), after=DECISION_OR_LOCK)
    assert codes([moved, late]) == [200, 403]
    assert world.scalar("""SELECT string_agg(event_type, ',' ORDER BY event_id)
                           FROM user_audit_events WHERE target_user_id = :u""",
                        u=who.user_id) == (
        "user_created,employee_transfer_requested,employee_transfer_approved")
    assert (user(world, who, "branch_id"), user(world, who, "is_active"),
            user(world, who, "can_manage_users")) == (sides.b.branch_id, True, False)


def test_move_that_waits_for_a_grant_is_refused(world, sides, overtake):  # noqa: F811
    who, other = sides.a.employee, second_manager(world)
    world.headers(other)
    granted, moved = overtake(lambda: attack(world, other, who, "can_manage_users"),
                              approval(world, sides.a.manager, who))
    assert codes([granted, moved]) == [200, 409]
    assert user(world, who, "branch_id") == sides.a.branch_id


@pytest.mark.parametrize("name", ["address", "disable", "role down", "reset"])
def test_managers_of_two_branches_attack_each_other(world, sides, hold_both, name):  # noqa: F811
    a, b = sides.a, sides.b
    before = sides.snapshot()
    results = hold_both(lambda: attack(world, a.manager, b.manager, name),
                        lambda: attack(world, b.manager, a.manager, name))
    assert codes(results) == [403, 403]
    results = hold_both(lambda: attack(world, a.manager, b.employee, name),
                        lambda: attack(world, b.manager, b.employee, "address"))
    assert codes(results) == [403, 200]
    assert user(world, b.employee, "address") == "Hebron"
    after = sides.snapshot()
    assert before["user_wage_history"] == after["user_wage_history"]
