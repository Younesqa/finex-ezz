"""PostgreSQL tests of the System Owner, protected usernames, failed sign-ins and logout-all.

The System Owner is a real login of its own, made from database/finex_system_owner.sql.
Attacks run as the login of the API (FINEX_TEST_APP_DB_URL).
"""

import re
import secrets
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app import system_owner
from app.core.security import verify_password
from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    hold_both,
    second_manager,
    sqlstates,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import account, attacker, users  # noqa: F401
from tests.test_session_security_postgres import (  # noqa: F401
    HASH,
    PASSWORD,
    active,
    digest,
    managers_left,
    me,
    refresh,
    role_of,
    signed_in,
)
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import change

SCRIPT = Path(__file__).resolve().parents[2] / "database" / "finex_system_owner.sql"
REASON = "Forgot the password, identity checked in person"
RECOVER = "SELECT finex_owner_recover_manager(:u, :n, :r, :h)"
APPOINT = "SELECT finex_owner_appoint_first_manager(:u, :n, :b, :r, :h)"


@pytest.fixture(scope="module")
def owner_url(engine):  # noqa: F811
    """A System Owner, provisioned like the comments of the script say."""
    name, password = f"so_test_{uuid4().hex[:10]}", secrets.token_urlsafe(16)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for _ in range(2):      # the script can be run again
            conn.connection.driver_connection.execute(SCRIPT.read_text(encoding="utf-8"))
        conn.execute(text(f"CREATE ROLE {name} LOGIN PASSWORD '{password}' CONNECTION LIMIT 5"
                          " IN ROLE finex_system_owner"))
    yield engine.url.set(username=name, password=password)
    with engine.begin() as conn:
        conn.execute(text(f"DROP ROLE {name}"))


@pytest.fixture
def owner(world, owner_url):  # noqa: F811
    login = create_engine(owner_url, poolclass=NullPool)

    def run(sql, **params):
        with login.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def refused(state, sql, **params):
        with pytest.raises(DBAPIError) as error:
            run(sql, **params)
        assert error.value.orig.sqlstate == state, error.value

    def username(who):
        return world.scalar("SELECT username FROM users WHERE user_id = :u", u=who.user_id)

    def events(who):
        with world.engine_owner.connect() as conn:
            return conn.execute(text(
                """SELECT * FROM finex_private.system_owner_events
                   WHERE target_user_id = :u ORDER BY event_id"""), {"u": who.user_id}).all()

    def recover(who, **changes):
        return {"u": who.user_id, "n": username(who), "r": REASON, "h": HASH} | changes

    return SimpleNamespace(
        run=run, refused=refused, username=username, events=events, args=recover,
        name=owner_url.username, url=owner_url)


@pytest.fixture(autouse=True)
def owner_engine(world, engine):  # noqa: F811
    world.engine_owner = engine


@pytest.fixture
def vacant(world):  # noqa: F811
    """A branch without a manager, with two employees that another manager opened."""
    branch = world.owner("""INSERT INTO branches (branch_name, location, phone)
                            VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex[:10])
    people = []
    for _ in range(2):
        created = users(world, world.manager, "POST", body=account(branch))
        assert created.status_code == 201, created.text
        people.append(SimpleNamespace(user_id=created.json()["user_id"], branch_id=branch))
    return SimpleNamespace(branch_id=branch, first=people[0], second=people[1])


def login(world, name, password):  # noqa: F811
    return world.http.post("/auth/login", json={"username": name, "password": password})


# What the System Owner can do


def test_owner_has_two_functions_and_nothing_else(world, owner):  # noqa: F811
    assert owner.run("""SELECT count(*) FROM pg_class c JOIN pg_namespace n
                          ON n.oid = c.relnamespace
                        WHERE nspname IN ('public', 'finex_private') AND relkind IN ('r', 'v', 'm', 'p')
                          AND (has_table_privilege(c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')
                               OR has_any_column_privilege(c.oid, 'SELECT, INSERT, UPDATE'))""") == 0
    assert owner.run("""SELECT array_agg(proname::text ORDER BY proname) FROM pg_proc p
                        JOIN pg_namespace n ON n.oid = p.pronamespace
                        WHERE nspname IN ('public', 'finex_private')
                          AND has_function_privilege(p.oid, 'EXECUTE')""") == [
        "finex_owner_appoint_first_manager", "finex_owner_recover_manager"]
    for sql in ("SELECT * FROM users", "SELECT * FROM finex_private.actor_key",
                "SELECT * FROM finex_private.system_owner_events",
                "UPDATE users SET role = 'manager'", "SET ROLE finex_app", "SET ROLE postgres",
                "CREATE TABLE public.x (y int)", "CREATE ROLE x",
                "SELECT finex_private.finish_owner_action('x', NULL, 'x')"):
        owner.refused("42501", sql)


def test_only_a_system_owner_is_accepted(world, owner, attacker):  # noqa: F811
    recover = owner.args(world.manager)
    appoint = recover | {"b": world.manager.branch_id}
    before = role_of(world, world.manager)
    for actor in (None, world.manager, world.other_manager):
        attacker.refused("42501", (RECOVER, recover), actor=actor)
        attacker.refused("42501", (APPOINT, appoint), actor=actor)
        attacker.refused("42501", ("SET ROLE finex_system_owner", {}), actor=actor)
        attacker.refused("42501", (
            """INSERT INTO finex_private.system_owner_events
                   (action, system_owner, target_user_id, branch_id, reason)
               VALUES ('manager_recovered', 'x', :u, :b, 'xxxxx')""", appoint), actor=actor)
    # Neither a superuser, who has no personal name, nor a login that is also the API.
    with pytest.raises(DBAPIError, match="Only a System Owner"):
        world.owner(RECOVER, **recover)
    world.owner(f"GRANT finex_app TO {owner.name}")
    try:
        owner.refused("42501", RECOVER, **recover)
    finally:
        world.owner(f"REVOKE finex_app FROM {owner.name}")
    # No role of the application leads there, and no address of the API either.
    assert role_of(world, world.manager) == before and owner.events(world.manager) == []
    assert users(world, world.manager, "PATCH", f"/{world.employee.user_id}",
                 {"role": "system_owner"}).status_code == 422
    with pytest.raises(DBAPIError, match="users_role_check"):
        world.owner("UPDATE users SET role = 'system_owner' WHERE user_id = :u",
                    u=world.employee.user_id)
    assert not [path for path in world.http.app.openapi()["paths"]
                if re.search("system.?owner|recover|appoint", path)]


# Recovery


def run_command(owner, action, who, *extra, reason=REASON, typed=None, password=None):
    shown, name = [], owner.username(who)
    answers = iter([reason, name if typed is None else typed])
    code = system_owner.main(
        [action, "--host", owner.url.host, "--port", str(owner.url.port),
         "--database", owner.url.database, "--login", owner.name,
         "--user-id", str(who.user_id), "--username", name, *extra],
        ask=lambda _: next(answers),
        ask_secret=lambda _: password or owner.url.password, show=shown.append)
    return code, "\n".join(shown)


def test_only_manager_is_recovered(world, owner, signed_in):  # noqa: F811
    who = world.manager
    assert managers_left(world, who.branch_id) == 1
    old = [signed_in(who), signed_in(who)]
    foreign = signed_in(world.other_manager)
    before = role_of(world, who)

    code, shown = run_command(owner, "recover", who)
    assert code == 0, shown
    temporary = shown.rsplit(" ", 1)[1]
    stored = world.scalar("SELECT password_hash FROM users WHERE user_id = :u", u=who.user_id)
    assert verify_password(temporary, stored)
    assert role_of(world, who) == (before[0], "true", before[2], "true")

    for session in old:
        assert active(world, session["session_id"]) == (False, 0)
        assert me(world, session["access_token"]).status_code == 401
        assert refresh(world, session["refresh_token"]).status_code == 401
    assert active(world, foreign["session_id"]) == (True, 1)
    name = owner.username(who)
    assert login(world, name, PASSWORD).status_code == 401
    again = login(world, name, temporary)
    assert again.status_code == 200 and again.json()["user"]["must_change_password"]
    bearer = {"Authorization": f"Bearer {again.json()['access_token']}"}
    assert world.http.get("/api/users", headers=bearer).status_code == 403
    assert world.http.post("/auth/change-password", headers=bearer, json={
        "current_password": temporary, "new_password": "My-Own-Password-1!"}).status_code == 200
    assert world.http.get("/api/users", headers=bearer).status_code == 200

    (event,) = owner.events(who)
    assert (event.action, event.system_owner, event.branch_id, event.reason) == (
        "manager_recovered", owner.name, who.branch_id, REASON)
    assert event.created_at and event.client_address
    # The secret and its hash are in no record of the database but the account.
    for table in ("finex_private.system_owner_events", "user_audit_events",
                  "auth_audit_events"):
        dump = world.scalar(f"SELECT string_agg(t::text, ' ') FROM {table} t") or ""
        assert temporary not in dump and stored not in dump and "argon2" not in dump


def test_recovery_refuses_wrong_accounts_reasons_and_passwords(world, owner):  # noqa: F811
    who, before = world.manager, role_of(world, world.manager)
    args = owner.args(who)
    for wrong in (
        {"r": None}, {"r": ""}, {"r": "   \n\t "}, {"r": " a b "}, {"r": "x" * 501},
        {"n": owner.username(world.other_manager)}, {"n": None}, {"u": 2**31 - 1}, {"u": None},
        {"h": None}, {"h": ""}, {"h": "plain-password"}, {"h": "$2b$12$abcdefghijk"},
    ):
        owner.refused("FX409", RECOVER, **args | wrong)
    owner.refused("FX409", RECOVER, **owner.args(world.employee))     # not a manager
    world.owner("UPDATE users SET is_active = false WHERE user_id = :u",
                u=world.other_manager.user_id)
    owner.refused("FX409", RECOVER, **owner.args(world.other_manager))
    assert role_of(world, who) == before and owner.events(who) == []


def test_command_changes_nothing_when_it_fails(world, owner):  # noqa: F811
    who = world.manager
    before = world.scalar("SELECT password_hash FROM users WHERE user_id = :u", u=who.user_id)
    for options in ({"typed": "someone-else"}, {"reason": " "}, {"password": "wrong"}):
        code, shown = run_command(owner, "recover", who, **options)
        assert code == 1 and "Nothing was changed" in shown
        assert owner.url.password not in shown and "argon2" not in shown
        assert "Temporary password" not in shown
    assert world.scalar("SELECT password_hash FROM users WHERE user_id = :u",
                        u=who.user_id) == before


def test_owner_events_are_immutable(world, owner):  # noqa: F811
    owner.run(RECOVER, **owner.args(world.manager))
    for sql in ("UPDATE finex_private.system_owner_events SET reason = 'other'",
                "DELETE FROM finex_private.system_owner_events",
                "TRUNCATE finex_private.system_owner_events"):
        with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
            world.owner(sql)
        owner.refused("42501", sql)


@pytest.mark.parametrize("attempt", range(3))
def test_recovery_meets_a_refresh(world, owner, signed_in, attempt):  # noqa: F811
    session, args = signed_in(world.manager), owner.args(world.manager)
    refreshed, _ = run_together([lambda: refresh(world, session["refresh_token"]),
                                 lambda: owner.run(RECOVER, **args)])
    assert refreshed.status_code in (200, 401), refreshed.text
    assert active(world, session["session_id"]) == (False, 0)
    assert len(owner.events(world.manager)) == 1


# First manager


def test_first_manager_is_appointed(world, owner, vacant, signed_in):  # noqa: F811
    who, other = vacant.first, vacant.second
    known = signed_in(who)      # whoever opened the account knows this password
    code, shown = run_command(owner, "appoint", who, "--branch-id", str(vacant.branch_id))
    assert code == 0, shown
    temporary = shown.rsplit(" ", 1)[1]
    assert role_of(world, who) == ("manager", "true", str(vacant.branch_id), "true")
    assert active(world, known["session_id"]) == (False, 0)
    name = owner.username(who)
    assert login(world, name, PASSWORD).status_code == 401
    assert login(world, name, temporary).status_code == 200
    (event,) = owner.events(who)
    assert (event.action, event.system_owner, event.branch_id, event.target_user_id,
            event.reason) == ("first_manager_appointed", owner.name, vacant.branch_id,
                              who.user_id, REASON)

    # The branch now governs itself; the System Owner cannot add or replace a manager.
    appoint = owner.args(other) | {"b": vacant.branch_id}
    owner.refused("FX409", APPOINT, **appoint)
    assert role_of(world, other)[0] == "employee" and owner.events(other) == []
    world.owner("UPDATE users SET must_change_password = false WHERE user_id = :u",
                u=who.user_id)
    assert users(world, who, "PATCH", f"/{other.user_id}", {"role": "manager"}).status_code == 200


def test_appointment_refuses_what_is_not_eligible(world, owner, vacant):  # noqa: F811
    who = vacant.first
    good = owner.args(who) | {"b": vacant.branch_id}
    owner.refused("FX409", APPOINT, **good | {"b": 2**31 - 1})
    owner.refused("FX409", APPOINT, **good | {"b": None})
    owner.refused("FX409", APPOINT, **good | {"r": "  "})
    owner.refused("FX409", APPOINT, **good | {"b": world.manager.branch_id})
    # Someone of another branch, and a manager.
    owner.refused("FX409", APPOINT, **owner.args(world.employee) | {"b": vacant.branch_id})
    owner.refused("FX409", APPOINT, **owner.args(world.manager) | {"b": vacant.branch_id})
    for table, key, value in (("users", "user_id", who.user_id),
                              ("branches", "branch_id", vacant.branch_id)):
        world.owner(f"UPDATE {table} SET is_active = false WHERE {key} = :v", v=value)
        owner.refused("FX409", APPOINT, **good)
        world.owner(f"UPDATE {table} SET is_active = true WHERE {key} = :v", v=value)
    # A manager of another branch still cannot do it.
    assert users(world, world.manager, "PATCH", f"/{who.user_id}",
                 {"role": "manager"}).status_code == 403
    assert managers_left(world, vacant.branch_id) == 0 and owner.events(who) == []
    owner.run(APPOINT, **good)


@pytest.mark.parametrize("same_person", [False, True])
@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_appointments_give_one_manager(  # noqa: F811
    world, owner, vacant, same_person, attempt
):
    people = [vacant.first, vacant.first if same_person else vacant.second]
    calls = [owner.args(who) | {"b": vacant.branch_id} for who in people]

    def appoint(args):
        try:
            owner.run(APPOINT, **args)
            return "done"
        except DBAPIError as error:
            return error.orig.sqlstate

    results = run_together([lambda args=args: appoint(args) for args in calls])
    assert sorted(results) == ["FX409", "done"]
    assert managers_left(world, vacant.branch_id) == 1
    assert sum(len(owner.events(who)) for who in {p.user_id: p for p in people}.values()) == 1


# Usernames


def test_username_of_a_manager_stays_in_the_branch(world, owner):  # noqa: F811
    a, b = world.manager, world.other_manager
    name = owner.username(b)
    refused = users(world, a, "PATCH", f"/{b.user_id}",
                    {"username": f"new-{uuid4().hex[:8]}", "address": "Hebron"})
    assert refused.status_code == 403 and owner.username(b) == name
    assert users(world, a, "PATCH", f"/{b.user_id}", {"username": name}).status_code == 403

    delegate = world.new_employee(a.branch_id)
    world.owner("UPDATE users SET can_manage_users = true WHERE user_id = :u",
                u=delegate.user_id)
    assert change(world, delegate, a, "username").status_code == 403
    for actor, target in ((a, a), (a, second_manager(world)), (a, world.employee),
                          (delegate, world.employee)):
        old = owner.username(target)
        assert change(world, actor, target, "username").status_code == 200
        entry = world.scalar(
            """SELECT changes->'username' || jsonb_build_object('actor', actor_user_id)
               FROM user_audit_events WHERE target_user_id = :u AND event_type = 'user_updated'
               ORDER BY event_id DESC LIMIT 1""", u=target.user_id)
        assert entry == {"old": old, "new": owner.username(target), "actor": actor.user_id}
    taken = users(world, a, "PATCH", f"/{world.employee.user_id}", {"username": name})
    assert taken.status_code == 409
    for invalid in ("ab", "with space", "اسم", None):
        assert users(world, a, "PATCH", f"/{world.employee.user_id}",
                     {"username": invalid}).status_code == 422


def test_nobody_is_renamed_from_another_branch(world, owner):  # noqa: F811
    a, b = world.manager, world.other_manager
    foreign = world.new_employee(b.branch_id)
    delegate = world.new_employee(a.branch_id)
    world.owner("UPDATE users SET can_manage_users = true WHERE user_id = :u",
                u=delegate.user_id)

    def stored(who):
        return world.scalar(
            """SELECT to_jsonb(u) || jsonb_build_object(
                   'audits', (SELECT count(*) FROM user_audit_events),
                   'moves', (SELECT count(*) FROM user_branch_history))
               FROM users u WHERE user_id = :u""", u=who.user_id)

    taken = owner.username(world.employee)
    for actor, target in ((a, foreign), (a, b), (b, world.employee), (b, a),
                          (delegate, foreign), (delegate, b)):
        before = stored(target)
        for body in ({"username": f"new-{uuid4().hex[:8]}"},
                     {"username": before["username"].upper()},
                     {"username": taken + "x", "address": "Hebron"},
                     {"username": f"new-{uuid4().hex[:8]}", "branch_id": actor.branch_id}):
            refused = users(world, actor, "PATCH", f"/{target.user_id}", body)
            assert refused.status_code == 403, refused.text
        assert stored(target) == before
    # 403 also for a name in use, so that the answer does not reveal it.
    assert users(world, a, "PATCH", f"/{foreign.user_id}",
                 {"username": taken}).status_code == 403
    # Also other changes with the unchanged name.
    assert users(world, a, "PATCH", f"/{foreign.user_id}", {
        "username": owner.username(foreign), "address": "Hebron"}).status_code == 403
    # The branch itself still renames.
    assert change(world, b, foreign, "username").status_code == 200


def test_nobody_is_moved_by_an_edit(world, owner):  # noqa: F811
    who, name = world.employee, owner.username(world.employee)
    refused = users(world, world.manager, "PATCH", f"/{who.user_id}", {
        "username": f"new-{uuid4().hex[:8]}", "branch_id": world.other_manager.branch_id})
    assert refused.status_code == 403 and "طلب نقل" in refused.text
    assert owner.username(who) == name
    assert role_of(world, who)[2] == str(world.manager.branch_id)


def test_sql_cannot_change_usernames(world, owner, attacker):  # noqa: F811
    foreign = world.new_employee(world.other_manager.branch_id)
    people = (world.manager, world.other_manager, world.employee, foreign)
    before = [owner.username(p) for p in people]
    for target in people:
        sql = (f"UPDATE users SET username = 'stolen' WHERE user_id = {target.user_id}", {})
        for actor in (None, world.employee, world.colleague):
            attacker.refused("42501", sql, actor=actor)
    for actor, target in ((world.manager, world.other_manager),
                          (world.other_manager, world.manager),
                          (world.manager, foreign), (world.other_manager, world.employee)):
        for also in ("", f", branch_id = {actor.branch_id}", ", address = 'x'"):
            attacker.refused("42501", (
                f"UPDATE users SET username = 'stolen'{also} WHERE user_id = {target.user_id}",
                {}), actor=actor)
    # Nor by moving someone first: in, oneself over, or one's own employee out.
    def move(who, branch):
        return f"UPDATE users SET branch_id = {branch.branch_id} WHERE user_id = {who.user_id}", {}

    def rename(who):
        return f"UPDATE users SET username = 'stolen' WHERE user_id = {who.user_id}", {}

    a, b = world.manager, world.other_manager
    attacker.refused("42501", move(foreign, a), rename(foreign), actor=a)
    attacker.refused("42501", move(a, b), rename(foreign), actor=a)
    attacker.refused("42501", move(world.employee, b), rename(world.employee), actor=a)
    assert [owner.username(p) for p in people] == before
    # Other data of the account needs the proof too.
    address = f"UPDATE users SET address = 'x' WHERE user_id = {world.employee.user_id}", {}
    attacker.refused("42501", address)
    attacker(address, actor=world.manager)


# Failed sign-ins


def test_sql_cannot_lock_anyone_out(world, owner, attacker, signed_in):  # noqa: F811
    signed_in(world.manager)
    name = owner.username(world.manager)
    fake = """INSERT INTO auth_audit_events (event_type, username_hash, ip_address)
              VALUES (:k, :h, '203.0.113.7')"""
    for kind in ("login_failed", "password_reset_requested", "password_change_failed"):
        for _ in range(6):
            attacker.refused("42501", (fake, {"k": kind, "h": digest(name.casefold())}))
    assert login(world, name, PASSWORD).status_code == 200

    # Genuine failures still count, and nobody can take them back.
    for _ in range(5):
        assert login(world, name, "Wrong-Password-1!").status_code == 401
    assert login(world, name, PASSWORD).status_code == 429
    for sql in ("DELETE FROM auth_audit_events",
                "UPDATE auth_audit_events SET created_at = '2001-01-01'",
                "UPDATE auth_audit_events SET username_hash = NULL"):
        attacker.refused("42501", (sql, {}))
    assert login(world, name, PASSWORD).status_code == 429


def test_proof_of_the_api_itself_is_nobody(world, attacker):  # noqa: F811
    """The proof for people who are not signed in opens nothing else."""
    nobody = SimpleNamespace(user_id=0)
    u = world.manager.user_id
    for sql in (f"INSERT INTO auth_sessions (user_id, expires_at) VALUES ({u}, now() + interval '1h')",
                f"UPDATE users SET role = 'manager' WHERE user_id = {world.employee.user_id}",
                f"UPDATE users SET username = 'stolen' WHERE user_id = {u}",
                f"INSERT INTO auth_audit_events (event_type, actor_user_id) VALUES ('x', {u})",
                "INSERT INTO user_audit_events (event_type, changes) VALUES ('x', '{}')"):
        attacker.refused("42501", (sql, {}), actor=nobody)


# Logout from all devices


def logout_all(world, session, **request):  # noqa: F811
    return world.http.post("/auth/logout-all", headers={
        "Authorization": f"Bearer {session['access_token']}"}, **request)


def test_logout_all_ends_only_own_sessions(world, signed_in):  # noqa: F811
    mine = [signed_in(world.employee) for _ in range(3)]
    victim = signed_in(world.colleague)
    ended = logout_all(world, mine[0], json={"user_id": world.colleague.user_id},
                       params={"user_id": world.colleague.user_id})
    assert ended.status_code == 200, ended.text
    assert ended.json() == {"message": "Logged out of all sessions", "revoked_sessions": 3}
    for session in mine:
        assert active(world, session["session_id"]) == (False, 0)
        assert me(world, session["access_token"]).status_code == 401
        assert refresh(world, session["refresh_token"]).status_code == 401
    assert active(world, victim["session_id"]) == (True, 1)
    with world.engine.connect() as conn:
        (event,) = conn.execute(text("SELECT * FROM auth_audit_events WHERE event_type ="
                                     " 'logout_all' AND target_user_id = :u"),
                                {"u": world.employee.user_id}).all()
    assert (event.actor_user_id, event.branch_id) == (
        world.employee.user_id, world.employee.branch_id)
    assert logout_all(world, mine[0]).status_code == 401
    assert world.http.post("/auth/logout-all").status_code in (401, 403)
    assert signed_in(world.employee)


REFRESH_OR_USER_LOCK = re.compile(r"FROM (users|auth_sessions)\s.*FOR (NO KEY )?UPDATE",
                                  re.DOTALL)


@pytest.mark.parametrize("refreshes", [1, 3])
@pytest.mark.parametrize("attempt", range(3))
def test_refresh_does_not_survive_logout_all(world, signed_in, refreshes, attempt):  # noqa: F811
    sessions = [signed_in(world.employee) for _ in range(refreshes + 1)]
    *refreshed, ended = run_together([
        *(lambda s=s: refresh(world, s["refresh_token"]) for s in sessions[1:]),
        lambda: logout_all(world, sessions[0])])
    assert ended.status_code == 200, ended.text
    assert {r.status_code for r in refreshed} <= {200, 401}
    for response in refreshed:
        if response.status_code == 200:
            assert me(world, response.json()["access_token"]).status_code == 401
            assert refresh(world, response.json()["refresh_token"]).status_code == 401
    assert [active(world, s["session_id"]) for s in sessions] == [(False, 0)] * len(sessions)


def test_refresh_that_holds_its_session_loses_to_logout_all(  # noqa: F811
    world, signed_in, hold_both
):
    """Forced overlap: the refresh has its session, logout-all has the user."""
    first, second = signed_in(world.employee), signed_in(world.employee)
    refreshed, ended = hold_both(lambda: refresh(world, second["refresh_token"]),
                                 lambda: logout_all(world, first), after=REFRESH_OR_USER_LOCK)
    assert (refreshed.status_code, ended.status_code) == (200, 200)
    assert me(world, refreshed.json()["access_token"]).status_code == 401
    assert refresh(world, refreshed.json()["refresh_token"]).status_code == 401
    assert active(world, second["session_id"]) == (False, 0)
