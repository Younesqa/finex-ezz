"""PostgreSQL tests of migration a4d8e2c6b193: what SQL alone can do as the login of the API.

Whoever has only the database password writes the statements here, with no proof, a forged
one or the proof of a real user. test_customer_branch_isolation_postgres.py tests the same
rules over HTTP.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core import db_actor
from app.core.db_actor import API_ITSELF, act_as
from tests.test_customer_branch_isolation_postgres import picture, world  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    approved_transfer,
    collect,
    create,
    engine,
    env,
    payout,
    pytestmark,
)

USE = "SELECT set_config('finex.actor', :p, true)"
NEW_CUSTOMER = """INSERT INTO customers
    (full_name_ar, document_type, document_number, branch_id, created_by_user_id)
    VALUES ('x', 'passport', :n, :b, :u)"""
NEW_BENEFICIARY = "INSERT INTO beneficiaries (customer_id, full_name_ar) VALUES (:c, 'x')"
STATE = """SELECT concat_ws('|',
    (SELECT md5(string_agg(x::text, '|' ORDER BY x::text)) FROM customers x),
    (SELECT md5(string_agg(x::text, '|' ORDER BY x::text)) FROM beneficiaries x),
    (SELECT count(*) FROM customer_audit_events), (SELECT count(*) FROM transactions),
    (SELECT md5(string_agg(x::text, '|' ORDER BY x::text)) FROM transactions x),
    (SELECT sum(balance) FROM cashboxes), (SELECT count(*) FROM cashbox_transactions),
    (SELECT count(*) FROM journal_entries), (SELECT count(*) FROM journal_entry_lines),
    (SELECT md5(string_agg(x::text, '|' ORDER BY x::text)) FROM accounting_valuation_rates x),
    (SELECT count(*) FROM transfer_beneficiary_snapshots),
    (SELECT count(*) FROM payout_authorizations))"""


@pytest.fixture
def sql(world, app_engine):  # noqa: F811
    with app_engine.connect() as conn:
        login = conn.execute(text(
            """SELECT rolsuper, rolbypassrls, pg_has_role(session_user, 'finex_app', 'MEMBER')
               FROM pg_roles WHERE rolname = session_user""")).one()
    if tuple(login) != (False, False, True):
        pytest.fail("FINEX_TEST_APP_DB_URL must name the restricted login of the API")

    def run(statement, actor=None, proof=None, **params):
        """The rows, or the number of rows that were written."""
        with world.env.Session() as db:
            if actor is not None:
                act_as(db, getattr(actor, "user_id", actor))
            if proof is not None:
                db.execute(text(USE), {"p": proof})
            result = db.execute(text(statement), params)
            value = result.all() if result.returns_rows else result.rowcount
            db.commit()
            return value

    def refused(state, statement, actor=None, proof=None, message="", **params):
        before = world.owner(STATE)
        with pytest.raises(DBAPIError) as error:
            run(statement, actor, proof, **params)
        assert error.value.orig.sqlstate == state, error.value
        assert re.match(message, error.value.orig.diag.message_primary), error.value
        assert world.owner(STATE) == before

    return SimpleNamespace(run=run, refused=refused)


def ids(sql, table, key, **who):
    return {row[0] for row in sql.run(f"SELECT {key} FROM {table}", **who)}


def expected(world, branch_id):  # noqa: F811
    customers = world.owner(
        "SELECT array_agg(customer_id) FROM customers WHERE branch_id = :b", b=branch_id)
    beneficiaries = world.owner(
        """SELECT array_agg(beneficiary_id) FROM beneficiaries JOIN customers USING (customer_id)
           WHERE branch_id = :b""", b=branch_id)
    assert customers and beneficiaries
    return set(customers), set(beneficiaries)


def seen(sql, **who):
    return (ids(sql, "customers", "customer_id", **who),
            ids(sql, "beneficiaries", "beneficiary_id", **who))


def real_proof(world, user):  # noqa: F811
    with world.env.Session() as db:
        act_as(db, user.user_id)
        return db.scalar(text("SELECT current_setting('finex.actor')"))


# =========================
# Reading
# =========================

@pytest.mark.parametrize("role", ("manager", "employee"))
def test_everybody_sees_the_customers_of_the_own_branch_only(world, sql, role):  # noqa: F811
    for side, other in ((world.a, world.b), (world.b, world.a)):
        user = getattr(side, role)
        assert seen(sql, actor=user) == expected(world, user.branch_id)
        for lock in ("", "FOR SHARE", "FOR UPDATE"):
            assert sql.run(f"SELECT 1 FROM customers WHERE branch_id = :b {lock}", user,
                           b=other.manager.branch_id) == []


def test_without_a_valid_proof_there_is_nothing(world, sql):  # noqa: F811
    boss = world.a.manager.user_id
    real = real_proof(world, world.a.manager)    # its transaction is over
    forged = [None, "", "x", str(boss), f"{boss}:", f"{boss}:{'0' * 64}", real,
              real.replace(str(boss), str(world.b.manager.user_id), 1)]
    for proof in forged:
        assert seen(sql, proof=proof) == (set(), set())
        assert sql.run("UPDATE customers SET city = 'x'", proof=proof) == 0
        assert sql.run("UPDATE beneficiaries SET city = 'x'", proof=proof) == 0
        sql.refused("42501", NEW_CUSTOMER, proof=proof, n=uuid4().hex,
                    b=world.a.manager.branch_id, u=boss)
        sql.refused("42501", NEW_BENEFICIARY, proof=proof, c=world.of_a["customer_id"])
    # The proof of the API itself is that of no user.
    assert seen(sql, actor=API_ITSELF) == (set(), set())


def test_a_proof_of_another_key_is_refused(world, sql, monkeypatch):  # noqa: F811
    monkeypatch.setattr(db_actor, "_key", lambda: b"x" * 32)
    with pytest.raises(db_actor.ActorProofRefused):
        sql.run("SELECT 1 FROM customers", world.a.manager)
    assert world.call(world.a.manager, "GET", "").status_code == 503


@pytest.mark.parametrize("change", ("is_active = false", "must_change_password = true"))
def test_the_account_must_be_usable_now(world, sql, change):  # noqa: F811
    user = world.a.employee
    assert seen(sql, actor=user)[0]
    world.owner(f"UPDATE users SET {change} WHERE user_id = :u", u=user.user_id)
    assert seen(sql, actor=user) == (set(), set())
    sql.refused("42501", NEW_CUSTOMER, user, n=uuid4().hex, b=user.branch_id, u=user.user_id)


def test_a_pooled_connection_forgets_the_actor(world, app_engine):  # noqa: F811
    one = create_engine(app_engine.url, pool_size=1, max_overflow=0)
    Pooled = sessionmaker(bind=one)
    look = text("""SELECT pg_backend_pid(), finex_verified_actor(),
                          (SELECT count(*) FROM customers)""")
    try:
        backends = set()
        for end in ("commit", "rollback", "close"):
            with Pooled() as db:
                act_as(db, world.a.manager.user_id)
                pid, actor, rows = db.execute(look).one()
                assert actor == world.a.manager.user_id and rows > 0
                getattr(db, end)()
                if end != "close":    # the same session, in its next transaction
                    assert db.execute(look).one() == (pid, None, 0)
            with Pooled() as db:
                assert db.execute(look).one() == (pid, None, 0)
            backends.add(pid)
        assert len(backends) == 1
        # An older trick: a setting for the whole connection still names one transaction.
        with Pooled() as db:
            act_as(db, world.a.manager.user_id)
            db.execute(text(
                "SELECT set_config('finex.actor', current_setting('finex.actor'), false)"))
            db.commit()
            assert db.execute(look).one() == (pid, None, 0)
    finally:
        one.dispose()


def test_simultaneous_requests_on_few_connections_stay_apart(world, app_engine):  # noqa: F811
    few = create_engine(app_engine.url, pool_size=2, max_overflow=0)
    Pooled = sessionmaker(bind=few)
    people = [world.a.manager, world.b.employee, None, world.a.employee, world.b.manager]

    def request(number):
        user = people[number % len(people)]
        with Pooled() as db:
            if user:
                act_as(db, user.user_id)
            branches = set(db.scalars(text("SELECT branch_id FROM customers")))
            if number % 2:
                db.commit()
            return branches == ({user.branch_id} if user else set())

    try:
        with ThreadPoolExecutor(8) as pool:
            assert all(pool.map(request, range(200)))
    finally:
        few.dispose()


# =========================
# Writing
# =========================

def test_rows_cannot_be_moved_or_forged_even_with_a_real_proof(world, sql):  # noqa: F811
    a, b = world.a.manager, world.b.manager
    own, foreign = world.of_a["customer_id"], world.of_b["customer_id"]
    person = world.beneficiary(a, own)
    for assignment in (f"branch_id = {b.branch_id}", f"branch_id = {a.branch_id}",
                       f"created_by_user_id = {b.user_id}", "created_at = now()",
                       "customer_id = DEFAULT"):
        sql.refused("42501", f"UPDATE customers SET {assignment} WHERE customer_id = :c", a,
                    c=own)
    for assignment in (f"customer_id = {foreign}", f"customer_id = {own}",
                       "created_at = now()", "beneficiary_id = DEFAULT"):
        sql.refused("42501", f"UPDATE beneficiaries SET {assignment} WHERE beneficiary_id = :p",
                    a, p=person)
    # Into another branch, or in the name of somebody else.
    for branch, user in ((b.branch_id, a), (a.branch_id, b), (a.branch_id, world.a.employee)):
        sql.refused("42501", NEW_CUSTOMER, a, n=uuid4().hex, b=branch, u=user.user_id)
    sql.refused("42501", NEW_CUSTOMER, a, n=uuid4().hex, b=a.branch_id, u=None)
    sql.refused("42501", NEW_BENEFICIARY, a, c=foreign)
    for table in ("customers", "beneficiaries"):
        sql.refused("42501", f"DELETE FROM {table}", a)
        sql.refused("42501", f"TRUNCATE {table} CASCADE", a)
        sql.refused("42501", f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", a)
        sql.refused("42501", f"DROP POLICY own_branch_select ON {table}", a)
    # Rows of another branch are not there to be written.
    before = world.owner(STATE)
    assert sql.run("UPDATE customers SET city = 'x' WHERE customer_id = :c", a, c=foreign) == 0
    assert sql.run("UPDATE beneficiaries SET city = 'x' WHERE beneficiary_id = :p", a,
                   p=world.beneficiary_of_b) == 0
    assert world.owner(STATE) == before
    assert sql.run("UPDATE customers SET city = 'x' WHERE customer_id = :c", a, c=own) == 1


@pytest.fixture
def lab(engine):  # noqa: F811
    """One transaction of the owner that is never committed, to remove one layer at a time."""
    with engine.connect() as conn, Session(bind=conn) as db:
        yield db
        db.rollback()


def lab_refuses(db, message, statement, **params):
    with pytest.raises(DBAPIError, match=message), db.begin_nested():
        db.execute(text(statement), params)


def test_the_policies_hold_even_with_too_many_privileges(world, lab):  # noqa: F811
    a, b = world.a.manager, world.b.manager
    lab.execute(text("GRANT ALL ON customers, beneficiaries, customer_audit_events TO finex_app"))
    lab.execute(text("SET LOCAL ROLE finex_app"))
    act_as(lab, a.user_id)
    lab_refuses(lab, "row-level security", "UPDATE customers SET branch_id = :b"
                " WHERE customer_id = :c", b=b.branch_id, c=world.of_a["customer_id"])
    person = lab.scalar(text("SELECT min(beneficiary_id) FROM beneficiaries"))
    lab_refuses(lab, "row-level security", "UPDATE beneficiaries SET customer_id = :c"
                " WHERE beneficiary_id = :p", c=world.of_b["customer_id"], p=person)
    lab_refuses(lab, "row-level security", """INSERT INTO customer_audit_events
        (customer_id, actor_user_id, branch_id, event_type, changes)
        VALUES (:c, :u, :b, 'customer_updated', '{}')""",
                c=world.of_a["customer_id"], u=a.user_id, b=a.branch_id)
    assert lab.execute(text("DELETE FROM customers")).rowcount == 0
    assert lab.execute(text("DELETE FROM customer_audit_events")).rowcount == 0
    branches = set(lab.scalars(text("SELECT branch_id FROM customer_audit_events")))
    assert branches == {a.branch_id}


def test_row_security_includes_an_ordinary_owner(world, lab):  # noqa: F811
    role = f"finex_test_owner_{uuid4().hex[:8]}"
    lab.execute(text(f"CREATE ROLE {role}"))
    lab.execute(text(f"GRANT USAGE, CREATE ON SCHEMA public TO {role}"))
    lab.execute(text(f"GRANT EXECUTE ON FUNCTION finex_actor_branch() TO {role}"))
    tables = ("customers", "beneficiaries", "customer_audit_events")
    for table in tables:
        lab.execute(text(f"ALTER TABLE {table} OWNER TO {role}"))
    lab.execute(text(f"SET LOCAL ROLE {role}"))
    for table in tables:
        assert lab.scalar(text(f"SELECT count(*) FROM {table}")) == 0


# =========================
# Audit events
# =========================

def events(world, customer_id):  # noqa: F811
    with world.engine.connect() as conn:
        return conn.execute(text(
            """SELECT event_type, actor_user_id, branch_id, changes FROM customer_audit_events
               WHERE customer_id = :c ORDER BY event_id"""), {"c": customer_id}).all()


@pytest.fixture
def audited(world, engine):  # noqa: F811
    world.engine = engine
    return world


def test_the_database_records_who_changed_what(audited, sql):
    world, user = audited, audited.a.employee
    number = uuid4().hex[:12].upper()
    customer_id = world.register(user, number=number, notes="سري").json()["customer_id"]
    path = f"/{customer_id}"
    other = uuid4().hex[:12].upper()
    assert world.call(world.a.manager, "PATCH", path, {
        "city": "نابلس", "document_number": other}).status_code == 200
    assert world.call(user, "PATCH", path, {"city": "نابلس"}).status_code == 200    # no change
    assert world.call(user, "PATCH", f"{path}/status", {"is_active": False}).status_code == 200
    person = world.beneficiary(user, customer_id)
    world.call(user, "PATCH", f"{path}/beneficiaries/{person}", {"notes": "x", "city": "يافا"})

    log = events(world, customer_id)
    assert [e[0] for e in log] == [
        "customer_created", "customer_updated", "customer_status_changed",
        "beneficiary_created", "beneficiary_updated"]
    assert [e[1] for e in log] == [user.user_id, world.a.manager.user_id] + [user.user_id] * 3
    assert {e[2] for e in log} == {user.branch_id}
    created = log[0][3]["new"]
    assert set(created) == {
        "full_name_ar", "full_name_en", "phone", "city", "street", "country", "work_sector",
        "profession", "customer_status", "document_type", "document_number",
        "document_image_path", "notes"}
    assert created["document_number"] == f"***{number[-4:]}"
    assert created["document_image_path"] is True and created["notes"] == {"updated": True}
    assert log[1][3] == {
        "city": {"old": None, "new": "نابلس"},
        "document_number": {"old": f"***{number[-4:]}", "new": f"***{other[-4:]}"}}
    assert log[2][3] == {"is_active": {"old": True, "new": False}}
    assert set(log[3][3]["new"]) == {
        "full_name_ar", "full_name_en", "phone", "country", "city", "address",
        "document_type", "document_number"}
    assert log[4][3] == {"city": {"old": None, "new": "يافا"}}
    everything = str(log)
    assert number not in everything and other not in everything and "سري" not in everything


def test_audit_events_can_be_neither_forged_nor_changed(audited, sql):
    world, a = audited, audited.a.manager
    event = """INSERT INTO customer_audit_events
                   (customer_id, actor_user_id, branch_id, event_type, changes)
               VALUES (:c, :u, :b, 'customer_updated', '{}')"""
    for customer, user, branch in (
        (world.of_a, a, a.branch_id), (world.of_b, a, a.branch_id),
        (world.of_a, world.b.manager, a.branch_id), (world.of_a, a, world.b.manager.branch_id)):
        sql.refused("42501", event, a, c=customer["customer_id"], u=user.user_id, b=branch)
    for statement in ("SELECT 1 FROM customer_audit_events",
                      "UPDATE customer_audit_events SET changes = '{}'",
                      "DELETE FROM customer_audit_events", "TRUNCATE customer_audit_events",
                      "SELECT finex_private.audit_customer_change()"):
        sql.refused("42501", statement, a)
    for statement in ("UPDATE customer_audit_events SET actor_user_id = NULL",
                      "DELETE FROM customer_audit_events", "TRUNCATE customer_audit_events"):
        with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
            world.owner(statement)


def test_an_event_belongs_to_its_change(audited):
    world, a, customer_id = audited, audited.a.manager, audited.of_a["customer_id"]
    before = events(world, customer_id)
    with world.env.Session() as db:
        act_as(db, a.user_id)
        db.execute(text("UPDATE customers SET city = 'x' WHERE customer_id = :c"),
                   {"c": customer_id})
        db.rollback()
    assert events(world, customer_id) == before
    # The owner is no user; the change is recorded all the same.
    world.owner("UPDATE customers SET city = 'y' WHERE customer_id = :c", c=customer_id)
    assert events(world, customer_id)[len(before):] == [
        ("customer_updated", None, a.branch_id, {"city": {"old": None, "new": "y"}})]


def test_the_audit_trigger_checks_the_actor_itself(audited, sql, lab):
    world, a = audited, audited.a.manager
    act_as(lab, a.user_id)    # the owner is not subject to the policies
    lab_refuses(lab, "another branch", "UPDATE customers SET city = 'x' WHERE customer_id = :c",
                c=world.of_b["customer_id"])
    lab_refuses(lab, "another branch",
                "UPDATE beneficiaries SET city = 'x' WHERE beneficiary_id = :p",
                p=world.beneficiary_of_b)
    lab.rollback()
    world.owner("ALTER TABLE customers DISABLE ROW LEVEL SECURITY")
    try:
        sql.refused("42501", "UPDATE customers SET city = 'x' WHERE customer_id = :c",
                    c=world.of_a["customer_id"])
    finally:
        world.owner("ALTER TABLE customers ENABLE ROW LEVEL SECURITY")


# =========================
# Functions
# =========================

CREATE = """SELECT finex_api_create_transfer(:u, :branch, :customer, :person, :usd, 100, 2.5,
                repeat('a', 64), now() + interval '5 minutes')"""
COLLECT = "SELECT finex_api_collect_transfer(:u, :pending, :box)"
PAY = "SELECT finex_api_payout_transfer(:u, :waiting, :box)"
DEPOSIT = "SELECT finex_api_deposit_owner_capital(:u, :box, 10, gen_random_uuid(), NULL)"
ADD_RATE = """SELECT finex_api_add_valuation_rate(:u, :ils, 0.27,
                  now() + interval '1 day', 'source', NULL)"""
UNPROVEN = "Not authorized|Unauthorized actor"
CANCEL_RATE = "SELECT finex_api_cancel_valuation_rate(:u, :rate)"


@pytest.fixture
def money(world):  # noqa: F811
    e = world.env
    ils = world.owner("SELECT currency_id FROM currencies WHERE currency_code = 'ILS'")
    rate = world.owner(
        """INSERT INTO accounting_valuation_rates (branch_id, currency_id, usd_per_unit,
               effective_at, approval_source, created_by)
           VALUES (:b, :c, 0.26, now() + interval '2 days', 'source', :u)
           RETURNING valuation_id""", b=e.sender.branch_id, c=ils, u=e.sender.user_id)
    return {"branch": e.sender.branch_id, "customer": e.payload["customer_id"],
            "person": e.payload["beneficiary_id"], "usd": e.payload["currency_id"],
            "pending": create(e, uuid4())["transaction_id"], "waiting": approved_transfer(e),
            "ils": ils, "rate": rate}


@pytest.mark.parametrize("name", ("CREATE", "COLLECT", "PAY", "DEPOSIT", "ADD_RATE",
                                  "CANCEL_RATE"))
def test_money_functions_demand_the_proof_of_the_named_actor(world, sql, money, name):  # noqa: F811
    call = globals()[name]
    side, other = world.a, world.b
    if name == "PAY":
        side, other = other, side
    boss = side.manager
    values = {k: v for k, v in {**money, "box": boss.cashbox_id}.items() if f":{k}" in call}
    proof = real_proof(world, boss)
    for who in ({}, {"proof": proof}, {"proof": f"{boss.user_id}:{'0' * 64}"},
                {"actor": side.employee}, {"actor": other.manager}, {"actor": API_ITSELF}):
        sql.refused("42501", call, **who, message=UNPROVEN, u=boss.user_id, **values)
    # Nor does the own proof help somebody who may not do it.
    worker = side.employee.user_id
    own = dict(values)
    if "box" in own:
        own["box"] = world.owner("""SELECT cashbox_id FROM cashboxes WHERE user_id = :u
                                    AND currency_id = :c""", u=worker, c=money["usd"])
    world.owner("UPDATE users SET can_issue_transfers = false WHERE user_id = :u", u=worker)
    sql.refused("42501", call, side.employee, message=UNPROVEN, u=worker, **own)
    if name in ("CREATE", "COLLECT"):
        world.owner("UPDATE users SET can_issue_transfers = true WHERE user_id = :u", u=worker)
        assert sql.run(call, side.employee, u=worker, **own)
    else:
        assert sql.run(call, boss, u=boss.user_id, **values)


def test_functions_check_the_branch_themselves(world, sql, money):  # noqa: F811
    a, b = world.a.manager, world.b.manager
    values = {**money, "customer": world.of_b["customer_id"], "person": world.beneficiary_of_b}
    names = ("branch", "customer", "person", "usd")
    sql.refused("FX409", CREATE, a, u=a.user_id, **{n: values[n] for n in names})
    sql.refused("42501", CREATE, b, u=b.user_id, **{n: values[n] for n in names})
    sql.refused("P0001", COLLECT, b, u=b.user_id, pending=money["pending"], box=b.cashbox_id)
    sql.refused("FX404", DEPOSIT, b, u=b.user_id, box=a.cashbox_id)
    sql.refused("FX404", CANCEL_RATE, b, u=b.user_id, rate=money["rate"])

    parties = "SELECT sender_name FROM finex_api_transfer_parties(ARRAY[:p, :w]::integer[])"
    both = {"p": money["pending"], "w": money["waiting"]}
    assert len(sql.run(parties, a, **both)) == 2
    assert len(sql.run(parties, b, **both)) == 1    # only the collected one
    assert sql.run(parties, **both) == []
    exchange = """SELECT finex_api_create_exchange('buy', 'quick', :usd, :ils, 1, 3, 3, :c, '')"""
    sql.refused("42501", exchange, usd=money["usd"], ils=money["ils"],
                c=world.of_a["customer_id"])


def test_transfers_are_found_only_by_verified_staff(world, sql, money, api):  # noqa: F811
    find = "SELECT finex_api_find_transfer(:r, :q)"
    reference = world.owner("SELECT transfer_reference FROM transactions"
                            " WHERE transaction_id = :t", t=money["pending"])
    qr = world.owner("SELECT qr_token_hash FROM transactions WHERE transaction_id = :t",
                     t=money["pending"])
    sql.refused("42501", find, r=reference, q=None)
    sql.refused("42501", find, proof=real_proof(world, world.a.manager), r=reference, q=None)
    found = [(money["pending"],)]
    assert sql.run(find, world.b.manager, r=reference, q=None) == found
    assert sql.run(find, world.b.manager, r=None, q=qr) == found
    assert sql.run(find, world.b.manager, r="FX-x", q=None) == [(None,)]
    assert sql.run(find, world.a.employee, r=reference, q=None) == found
    sql.refused("42501", find, world.a.employee, r=None, q=qr)    # QR codes are for payouts
    world.owner("UPDATE users SET can_issue_transfers = false WHERE user_id = :u",
                u=world.a.employee.user_id)
    sql.refused("42501", find, world.a.employee, r=reference, q=None)
    # The token still says that the employee may; the database knows better.
    assert api.get(f"/transfers/reference/{reference}", world.a.employee).status_code == 403
    world.owner("UPDATE transactions SET qr_expires_at = now() - interval '1 minute'"
                " WHERE transaction_id = :t", t=money["pending"])
    # The date of an old code does not end it (f5d2b8c6a397).
    assert sql.run(find, world.b.manager, r=None, q=qr) == found


def test_closed_functions_and_tables_stay_closed(world, sql, money):  # noqa: F811
    a, waiting = world.a.manager, money["waiting"]
    for statement in (
        "SELECT * FROM find_transfer_by_reference('x')",
        "SELECT * FROM find_transfer_by_qr('x')",
        "SELECT api_post_exchange(1, 1)",
        "SELECT check_exchange_posting_permission(1, 1)",
        "SELECT finex_private.require_actor(1, NULL)",
        "SELECT * FROM finex_private.actor_key",
        "UPDATE finex_private.actor_key SET inner_pad = outer_pad",
        "SELECT * FROM transfer_beneficiary_snapshots",
        f"UPDATE transfer_beneficiary_snapshots SET sender_name = 'x'"
        f" WHERE transaction_id = {waiting}",
        "DELETE FROM transfer_beneficiary_snapshots",
        f"""INSERT INTO transfer_beneficiary_snapshots
                (transaction_id, sender_name, beneficiary_name, origin)
            VALUES ({waiting}, 'x', 'x', 'collection')""",
        "SELECT * FROM payout_authorizations",
        "UPDATE payout_authorizations SET status = 'approved'",
        "DELETE FROM payout_authorizations",
        "INSERT INTO payout_authorizations DEFAULT VALUES",
        "INSERT INTO payout_authorization_events DEFAULT VALUES",
        "SET ROLE postgres",
        "SET session_replication_role = replica",
    ):
        sql.refused("42501", statement, a)


# =========================
# The API on top
# =========================

def test_a_user_of_another_branch_by_now_is_refused_cleanly(world):  # noqa: F811
    """The request began in branch B; by now the database has the user in branch A."""
    moved = SimpleNamespace(**{**vars(world.a.employee), "branch_id": world.b.manager.branch_id})
    before, pictures = world.owner(STATE), sorted(world.images.iterdir())
    assert world.register(moved).status_code == 403
    assert world.call(moved, "GET", "").json() == []
    for user_view in (world.of_a, world.of_b):
        path = f"/{user_view['customer_id']}"
        assert world.call(moved, "GET", path).status_code == 404
        assert world.call(moved, "PATCH", path, {"city": "x"}).status_code == 404
        assert world.call(moved, "POST", f"{path}/beneficiaries", {
            "customer_id": user_view["customer_id"], "full_name_ar": "x"}).status_code == 404
    assert world.owner(STATE) == before
    assert sorted(world.images.iterdir()) == pictures


def test_answers_are_complete_although_the_proof_ends_at_the_commit(world):  # noqa: F811
    user = world.a.employee
    created = world.register(user, city="رام الله").json()
    path = f"/{created['customer_id']}"
    assert created["city"] == "رام الله" and created["created_at"]
    assert world.call(user, "GET", path).json() == created
    changed = world.call(user, "PATCH", path, {"city": "غزة"}).json()
    assert changed == {**created, "city": "غزة"} == world.call(user, "GET", path).json()
    off = world.call(user, "PATCH", f"{path}/status", {"is_active": False}).json()
    assert off == {**changed, "is_active": False} == world.call(user, "GET", path).json()
