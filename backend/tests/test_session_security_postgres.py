"""PostgreSQL tests of sessions, refresh tokens and who may remove a branch manager.

Attacks run as the login of the API (FINEX_TEST_APP_DB_URL), like someone who has only its
database password. Sign-ins go through HTTP with real passwords and tokens.
"""

import hashlib
from collections import Counter
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db_actor import act_as
from app.core.security import create_access_token, hash_password
from app.services.token_service import revoke_user_sessions
from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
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
from tests.test_user_management_concurrency_postgres import change

PASSWORD = "Known-Password-1!"
HASH = hash_password(PASSWORD)
SESSION = """INSERT INTO auth_sessions (user_id, expires_at)
             VALUES (:u, now() + interval '1 day') RETURNING session_id"""
TOKEN = """INSERT INTO auth_refresh_tokens (user_id, session_id, token_hash, expires_at)
           VALUES (:u, :s, :h, now() + interval '1 hour')"""


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def signed_in(world):  # noqa: F811
    """Sign a person in with a password; the answer of the API with its session id."""
    def login(who, remember=False):
        world.owner("UPDATE users SET password_hash = :h WHERE user_id = :u",
                    h=HASH, u=who.user_id)
        name = world.scalar("SELECT username FROM users WHERE user_id = :u", u=who.user_id)
        response = world.http.post("/auth/login", json={
            "username": name, "password": PASSWORD, "remember_me": remember})
        assert response.status_code == 200, response.text
        return response.json() | {"session_id": world.scalar(
            "SELECT session_id FROM auth_refresh_tokens WHERE token_hash = :h",
            h=digest(response.json()["refresh_token"]))}
    return login


def refresh(world, token):  # noqa: F811
    return world.http.post("/auth/refresh", json={"refresh_token": token})


def me(world, access):  # noqa: F811
    return world.http.get("/auth/me", headers={"Authorization": f"Bearer {access}"})


def stored(world, *people):  # noqa: F811
    """Every session and token of these people, as text."""
    return [world.scalar(
        f"SELECT array_agg(t::text ORDER BY 1) FROM {table} t WHERE user_id = ANY(:u)",
        u=[p.user_id for p in people]) for table in ("auth_sessions", "auth_refresh_tokens")]


def active(world, session):  # noqa: F811
    """Whether the session is valid, and how many of its tokens are."""
    return (
        world.scalar("SELECT revoked_at IS NULL FROM auth_sessions WHERE session_id = :s",
                     s=session),
        world.scalar("""SELECT count(*) FROM auth_refresh_tokens
                        WHERE session_id = :s AND revoked_at IS NULL""", s=session))


# Attacks with SQL


def test_sql_cannot_open_a_session_or_token_for_anyone(  # noqa: F811
    world, attacker, signed_in
):
    people = (world.manager, world.employee)
    real = signed_in(world.manager)
    own = signed_in(world.employee)
    before = stored(world, *people)
    for victim, session in ((world.manager, real), (world.employee, own)):
        token = {"u": victim.user_id, "s": session["session_id"], "h": digest("planted")}
        for actor in (None, world.colleague, world.other_manager,
                      world.employee if victim is world.manager else world.manager):
            attacker.refused("42501", (SESSION, {"u": victim.user_id}), actor=actor)
            attacker.refused("42501", (TOKEN, token), actor=actor)
    # A token of one's own does not enter the session of another either.
    with pytest.raises(DBAPIError):
        attacker((TOKEN, {"u": world.employee.user_id, "s": real["session_id"],
                          "h": digest("planted")}), actor=world.employee)
    assert stored(world, *people) == before


def test_sql_cannot_take_over_or_revive_sessions(world, attacker, signed_in):  # noqa: F811
    manager, employee = world.manager, world.employee
    theirs, own = signed_in(manager), signed_in(employee)
    ended = signed_in(manager)
    assert world.http.post("/auth/logout", json={
        "refresh_token": ended["refresh_token"]}).status_code == 200
    before = stored(world, manager, employee)
    s, m, e = theirs["session_id"], manager.user_id, employee.user_id
    attacks = [
        (f"UPDATE auth_sessions SET user_id = {m} WHERE session_id = {own['session_id']}"),
        (f"UPDATE auth_sessions SET user_id = {e} WHERE session_id = {s}"),
        (f"UPDATE auth_refresh_tokens SET user_id = {m} WHERE user_id = {e}"),
        (f"UPDATE auth_refresh_tokens SET session_id = {s}, user_id = {m} WHERE user_id = {e}"),
        (f"UPDATE auth_refresh_tokens SET token_hash = '{digest('x')}' WHERE session_id = {s}"),
        (f"UPDATE auth_sessions SET revoked_at = now() WHERE session_id = {s}"),
        (f"UPDATE auth_refresh_tokens SET revoked_at = now() WHERE session_id = {s}"),
        (f"UPDATE auth_sessions SET last_activity_at = now() WHERE session_id = {s}"),
        (f"UPDATE auth_sessions SET expires_at = 'infinity' WHERE session_id = {s}"),
        (f"UPDATE auth_sessions SET revoked_at = NULL WHERE session_id = {ended['session_id']}"),
        (f"""UPDATE auth_refresh_tokens SET revoked_at = NULL
             WHERE session_id = {ended['session_id']}"""),
        "DELETE FROM auth_sessions", "DELETE FROM auth_refresh_tokens",
        "TRUNCATE auth_refresh_tokens",
        "ALTER TABLE auth_sessions DISABLE TRIGGER USER",
    ]
    for sql in attacks:
        for actor in (None, employee, world.colleague, world.other_manager):
            attacker.refused("42501", (sql, {}), actor=actor)
    # Not even the user can reassign, extend or revive an own session.
    for sql in attacks[1:2] + attacks[4:5] + attacks[8:]:
        attacker.refused("42501", (sql, {}), actor=manager)
    assert stored(world, manager, employee) == before


def test_another_users_proof_is_useless(world, attacker):  # noqa: F811
    """A proof read in a transaction of the manager is worth nothing in the next one."""
    with world.Session() as db:
        act_as(db, world.manager.user_id)
        proof = db.scalar(text("SELECT current_setting('finex.actor')"))
        db.rollback()
    use = ("SELECT set_config('finex.actor', :p, true)", {"p": proof})
    attacker.refused("42501", use, (SESSION, {"u": world.manager.user_id}))
    renamed = proof.replace(str(world.manager.user_id), str(world.employee.user_id), 1)
    attacker.refused("42501", (use[0], {"p": renamed}), (SESSION, {"u": world.employee.user_id}))


def test_planted_session_does_not_sign_in(world, attacker, signed_in):  # noqa: F811
    victim, thief = world.manager, world.employee
    raw = uuid4().hex
    for actor in (None, thief):
        attacker.refused("42501", (
            f"WITH s AS ({SESSION}) SELECT session_id FROM s", {"u": victim.user_id}),
            actor=actor)
    real = signed_in(victim)["session_id"]
    attacker.refused("42501", (TOKEN, {"u": victim.user_id, "s": real, "h": digest(raw)}))
    assert refresh(world, raw).status_code == 401
    # Nor does an own session carry a token that names the manager.
    own = signed_in(thief)["session_id"]
    assert me(world, create_access_token(victim.user_id, "manager", 0, own)).status_code == 401


def test_a_manager_ends_sessions_only_with_the_account(world, attacker, signed_in):  # noqa: F811
    """Being a manager is not enough: the account must be disabled or reset as well."""
    session = signed_in(world.employee)["session_id"]
    sql = (f"UPDATE auth_sessions SET revoked_at = now() WHERE session_id = {session}", {})
    for manager in (world.manager, world.other_manager):
        attacker.refused("42501", sql, actor=manager)
    assert active(world, session) == (True, 1)
    for operation in ("reset", "disable"):
        session = signed_in(world.employee)["session_id"]
        assert change(world, world.manager, world.employee, operation).status_code == 200
        assert active(world, session) == (False, 0)
        world.owner("UPDATE users SET must_change_password = false, is_active = true"
                    " WHERE user_id = :u", u=world.employee.user_id)


# Sign-ins that must keep working


@pytest.mark.parametrize("remember, days", [(False, 1), (True, 30)])
def test_login_refresh_and_logout(world, signed_in, remember, days):  # noqa: F811
    who = world.employee
    first, other = signed_in(who, remember), signed_in(who, remember)
    assert set(first) == {"access_token", "refresh_token", "token_type", "user", "session_id"}
    assert world.scalar("""SELECT round(extract(epoch FROM expires_at - created_at) / 86400)
                           FROM auth_sessions WHERE session_id = :s""",
                        s=first["session_id"]) == days
    token = first["refresh_token"]
    for _ in range(3):
        rotated = refresh(world, token)
        assert rotated.status_code == 200, rotated.text
        assert set(rotated.json()) == {"access_token", "refresh_token", "token_type"}
        assert me(world, rotated.json()["access_token"]).json()["user_id"] == who.user_id
        assert rotated.json()["refresh_token"] != token
        token = rotated.json()["refresh_token"]
        assert active(world, first["session_id"]) == (True, 1)
    assert world.scalar("""SELECT count(DISTINCT user_id) = 1 AND count(*) = 4
                           FROM auth_refresh_tokens WHERE session_id = :s""",
                        s=first["session_id"])

    assert world.http.post("/auth/logout", json={"refresh_token": token}).status_code == 200
    assert active(world, first["session_id"]) == (False, 0)
    assert me(world, rotated.json()["access_token"]).status_code == 401
    assert refresh(world, token).status_code == 401
    assert active(world, other["session_id"]) == (True, 1)


def test_reused_token_ends_its_session_only(world, signed_in):  # noqa: F811
    stolen, other = signed_in(world.employee), signed_in(world.employee)
    assert refresh(world, stolen["refresh_token"]).status_code == 200
    assert refresh(world, stolen["refresh_token"]).status_code == 401
    assert active(world, stolen["session_id"]) == (False, 0)
    assert active(world, other["session_id"]) == (True, 1)


def test_ending_all_own_sessions(world, signed_in):  # noqa: F811
    """There is no logout-all endpoint; this is the function that one would use."""
    mine = [signed_in(world.employee) for _ in range(3)]
    foreign = signed_in(world.colleague)
    with world.Session() as db, pytest.raises(DBAPIError):
        act_as(db, world.colleague.user_id)
        revoke_user_sessions(db, world.employee.user_id)
        db.commit()
    assert active(world, mine[0]["session_id"]) == (True, 1)
    with world.Session() as db:
        act_as(db, world.employee.user_id)
        revoke_user_sessions(db, world.employee.user_id)
        db.commit()
    assert [active(world, s["session_id"]) for s in mine] == [(False, 0)] * 3
    assert active(world, foreign["session_id"]) == (True, 1)


@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_refreshes_give_one_token(world, signed_in, attempt):  # noqa: F811
    session = signed_in(world.employee)
    results = run_together([lambda: refresh(world, session["refresh_token"])] * 4)
    assert Counter(r.status_code for r in results) == {200: 1, 401: 3}
    # The others are reuse of a rotated token, which ends the session, also the new token.
    assert active(world, session["session_id"]) == (False, 0)
    assert world.scalar("SELECT count(*) FROM auth_refresh_tokens WHERE session_id = :s",
                        s=session["session_id"]) == 2


@pytest.mark.parametrize("attempt", range(3))
def test_refresh_meets_logout(world, signed_in, attempt):  # noqa: F811
    session = signed_in(world.employee)
    refreshed, ended = run_together([
        lambda: refresh(world, session["refresh_token"]),
        lambda: world.http.post("/auth/logout",
                                json={"refresh_token": session["refresh_token"]})])
    assert refreshed.status_code in (200, 401) and ended.status_code == 200
    assert active(world, session["session_id"]) == (False, 0)


# Managers of a branch


def role_of(world, who):  # noqa: F811
    return tuple(world.scalar(
        """SELECT ARRAY[role, is_active::text, branch_id::text, must_change_password::text]
           FROM users WHERE user_id = :u""", u=who.user_id))


def managers_left(world, branch_id):  # noqa: F811
    return world.scalar("""SELECT count(*) FROM users
                           WHERE branch_id = :b AND role = 'manager' AND is_active""",
                        b=branch_id)


REMOVALS = [("PATCH", "/status", {"is_active": False}), ("PATCH", "", {"role": "employee"})]


def test_manager_of_another_branch_is_untouchable(world, attacker):  # noqa: F811
    a, only = world.manager, world.other_manager
    before = role_of(world, only)
    for method, path, body in REMOVALS + [
        ("PATCH", "", {"branch_id": a.branch_id}),
        ("PATCH", "", {"role": "employee", "branch_id": a.branch_id}),
        ("POST", "/reset-password", None),
    ]:
        assert users(world, a, method, f"/{only.user_id}{path}", body).status_code == 403
    # The permissions of a manager come with the role and cannot be taken away at all.
    assert users(world, a, "PATCH", f"/{only.user_id}/permissions",
                 {"can_manage_users": False}).status_code == 403
    for sql in ("is_active = false", "role = 'employee'", f"branch_id = {a.branch_id}",
                "password_hash = 'x', must_change_password = true"):
        attacker.refused("42501", (f"UPDATE users SET {sql} WHERE user_id = {only.user_id}",
                                   {}), actor=a)
    assert role_of(world, only) == before


def test_managers_are_not_placed_in_another_branch(world, attacker):  # noqa: F811
    a, b = world.manager, world.other_manager
    foreign, own = world.new_employee(b.branch_id), second_manager(world)
    world.owner("UPDATE users SET is_active = false WHERE user_id = :u", u=b.user_id)
    for branch in (b.branch_id,):       # it has no active manager now
        for method, path, body in (
            ("POST", "", account(branch, "manager")),
            ("PATCH", f"/{foreign.user_id}", {"role": "manager"}),
            ("PATCH", f"/{own.user_id}", {"branch_id": branch}),
            ("PATCH", f"/{b.user_id}/status", {"is_active": True}),
        ):
            assert users(world, a, method, path, body).status_code == 403, (path, body)
        for sql in (f"UPDATE users SET role = 'manager' WHERE user_id = {foreign.user_id}",
                    f"UPDATE users SET branch_id = {branch} WHERE user_id = {own.user_id}",
                    f"UPDATE users SET is_active = true WHERE user_id = {b.user_id}"):
            attacker.refused("42501", (sql, {}), actor=a)
    assert managers_left(world, b.branch_id) == 0


@pytest.mark.parametrize("alone", [True, False])
def test_managers_do_not_remove_themselves(world, attacker, alone):  # noqa: F811
    a = world.manager
    if not alone:
        second_manager(world)
    before = role_of(world, a)
    for method, path, body in REMOVALS + [
        ("PATCH", "", {"branch_id": world.other_manager.branch_id}),
        ("PATCH", "", {"role": "employee", "branch_id": world.other_manager.branch_id}),
    ]:
        assert users(world, a, method, f"/{a.user_id}{path}", body).status_code == 403
    assert users(world, a, "PATCH", f"/{a.user_id}/permissions",
                 {"can_manage_users": False}).status_code == 409
    for sql in ("is_active = false", "role = 'employee'",
                f"branch_id = {world.other_manager.branch_id}"):
        attacker.refused("42501", (f"UPDATE users SET {sql} WHERE user_id = {a.user_id}", {}),
                         actor=a)
    assert role_of(world, a) == before


def test_one_manager_is_enough(world):  # noqa: F811
    """The only manager does the daily work, and gets and loses a second one freely."""
    a = world.manager
    assert managers_left(world, a.branch_id) == 1
    record = world.session(world.employee)
    assert world.approve_http(record, a).status_code == 200
    for operation in ("wage", "permissions", "address", "reset", "disable"):
        assert change(world, a, world.employee, operation).status_code == 200, operation
    assert users(world, a, "PATCH", f"/{world.colleague.user_id}",
                 {"role": "manager"}).status_code == 200
    assert change(world, a, world.colleague, "disable").status_code == 200
    assert users(world, a, "PATCH", f"/{world.colleague.user_id}/status",
                 {"is_active": True}).status_code == 200
    assert change(world, a, world.colleague, "demote").status_code == 200
    assert managers_left(world, a.branch_id) == 1


@pytest.mark.parametrize("removal_first", [False, True])
@pytest.mark.parametrize("removal", ["disable", "demote"])
@pytest.mark.parametrize("operation", ["reset", "permissions", "wage", "username", "disable", "demote"])
def test_removed_manager_meets_an_own_operation(
    world, overtake, operation, removal, removal_first  # noqa: F811
):
    """[a] works on someone while another manager removes [a]."""
    a = second_manager(world)
    target = second_manager(world) if operation == "demote" else world.employee
    before = role_of(world, target)
    calls = [lambda: change(world, a, target, operation),
             lambda: change(world, world.manager, a, removal)]
    if removal_first:
        removed, worked = overtake(*calls[::-1])
        assert role_of(world, target) == before
    else:
        worked, removed = overtake(*calls)
    assert (removed.status_code, worked.status_code) == (200, 403 if removal_first else 200)
    assert managers_left(world, world.manager.branch_id) >= 1


def test_only_manager_survives_every_attack_at_once(world):  # noqa: F811
    only, a = world.other_manager, world.manager
    b = second_manager(world)
    world.headers(only)
    results = run_together([
        lambda: change(world, only, only, "disable"),
        lambda: change(world, only, only, "demote"),
        lambda: change(world, a, only, "disable"),
        lambda: change(world, b, only, "demote")])
    assert [r.status_code for r in results] == [403] * 4
    assert managers_left(world, only.branch_id) == 1


@pytest.mark.parametrize("removal", ["disable", "demote"])
def test_managers_remove_each_other_in_a_ring(world, removal):  # noqa: F811
    ring = [world.manager, second_manager(world), second_manager(world)]
    for manager in ring:
        world.headers(manager)
    results = run_together([
        lambda one=one, two=two: change(world, one, two, removal)
        for one, two in zip(ring, ring[1:] + ring[:1])])
    assert {r.status_code for r in results} <= {200, 401, 403}
    assert managers_left(world, world.manager.branch_id) >= 1


@pytest.mark.parametrize("column", ["is_active = false", "role = 'employee'"])
def test_database_keeps_a_manager_without_the_locks_of_the_api(  # noqa: F811
    world, attacker, sqlstates, column
):
    """Two managers remove each other with bare SQL and real proofs."""
    a, b = world.manager, second_manager(world)

    def remove(actor, target):
        try:
            attacker((f"UPDATE users SET {column} WHERE user_id = {target.user_id}", {}),
                     actor=actor)
            return "done"
        except DBAPIError as error:
            return error.orig.sqlstate

    results = run_together([lambda: remove(a, b), lambda: remove(b, a)])
    # The loser is refused, or the victim of the deadlock that it asked for.
    assert sorted(results) in (["42501", "done"], ["40P01", "done"]), results
    sqlstates.pop("40P01", None)
    assert managers_left(world, a.branch_id) == 1
