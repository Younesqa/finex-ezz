"""PostgreSQL tests for the Exchange Rates API, through real tokens and sessions.

Set FINEX_TEST_DB_URL to a migrated, disposable database whose name contains
"test" (the same convention as the other *_postgres tests). FINEX_TEST_APP_DB_URL
may name the restricted application login for that same database; the API then
runs with the application's own privileges while FINEX_TEST_DB_URL prepares and
inspects the data.

Each test creates its own branches, users and sessions, and claims one of the
fixed currency pairs that has no rate yet in the test database. Afterwards it
deletes the rate, history and sessions it created; it never changes rows it did
not create, and fails instead of reusing a pair that already has a rate.
"""

import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app


TEST_DB_URL = os.environ.get("FINEX_TEST_DB_URL")
TEST_APP_DB_URL = os.environ.get("FINEX_TEST_APP_DB_URL") or TEST_DB_URL

pytestmark = pytest.mark.skipif(
    not TEST_DB_URL, reason="FINEX_TEST_DB_URL is not configured"
)

PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"


def _configured_database_names() -> set[str]:
    """Names of the databases the project's .env points the application at."""
    values = dotenv_values(PROJECT_ENV) if PROJECT_ENV.exists() else {}
    names = {values.get("POSTGRES_DB")}
    if values.get("DATABASE_URL"):
        names.add(make_url(values["DATABASE_URL"]).database)
    return {name.lower() for name in names if name}


def _assert_disposable_database(engine) -> str:
    """Refuses any database that is not clearly a disposable test database."""
    with engine.connect() as conn:
        name = conn.scalar(text("SELECT current_database()"))
    if "test" not in name.lower():
        raise RuntimeError(f"Refusing to run on non-test database: {name}")
    if name.lower() in _configured_database_names():
        raise RuntimeError(
            f"Refusing to run on {name}: it is the database configured in .env"
        )
    return name


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(TEST_DB_URL)
    _assert_disposable_database(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def app_engine(engine):
    app_engine = create_engine(TEST_APP_DB_URL)
    if _assert_disposable_database(app_engine) != _assert_disposable_database(engine):
        raise RuntimeError("Both test URLs must name the same database")
    yield app_engine
    app_engine.dispose()


@pytest.fixture
def world(engine):
    """Two branches with their staff, and two fresh currencies (base, quote)."""
    tag = secrets.token_hex(5)
    created = SimpleNamespace(pair=None, sessions=[])

    with engine.begin() as conn:
        def insert(sql, **params):
            return conn.execute(text(sql), params).scalar_one()

        def branch(name):
            return insert(
                """INSERT INTO branches (branch_name, location, phone)
                   VALUES (:n, 'test', '0') RETURNING branch_id""",
                n=f"rates-{name}-{tag}",
            )

        def user(name, branch_id, role, **flags):
            columns = ", ".join(["branch_id", "full_name", "username",
                                 "password_hash", "role", *flags])
            values = ", ".join([":b", ":n", ":n", "'not-a-hash'", ":r",
                                *(f":{flag}" for flag in flags)])
            user_id = insert(
                f"INSERT INTO users ({columns}) VALUES ({values}) RETURNING user_id",
                b=branch_id, n=f"rates-{name}-{tag}", r=role, **flags,
            )
            return SimpleNamespace(user_id=user_id, branch_id=branch_id, role=role)

        branch_a, branch_b = branch("a"), branch("b")
        staff = SimpleNamespace(
            manager_a=user("manager-a", branch_a, "manager"),
            manager_b=user("manager-b", branch_b, "manager"),
            rate_clerk_a=user(
                "clerk-a", branch_a, "employee", can_manage_exchange_rates=True
            ),
            employee_b=user("employee-b", branch_b, "employee"),
            must_change_b=user(
                "new-b", branch_b, "employee", must_change_password=True
            ),
            inactive_a=user(
                "inactive-a", branch_a, "manager", is_active=False
            ),
        )

        # The database allows only its four fixed currencies, and one rate per
        # pair, ordered by exchange_priority. Claim a valid pair that has no
        # rate yet; never take over or delete a rate this test did not create.
        free = conn.execute(text(
            """SELECT b.currency_id, q.currency_id
               FROM currencies b
               JOIN currencies q ON b.exchange_priority < q.exchange_priority
               WHERE b.is_active AND q.is_active
                 AND NOT EXISTS (
                     SELECT 1 FROM exchange_rates r
                     WHERE (r.base_currency_id, r.quote_currency_id)
                           IN ((b.currency_id, q.currency_id),
                               (q.currency_id, b.currency_id)))
               ORDER BY b.exchange_priority, q.exchange_priority
               LIMIT 1"""
        )).first()
        if free is None:
            pytest.fail("The test database has no currency pair without a rate")
        created.pair = tuple(free)

    def token(person, *, expires_in=timedelta(hours=1), revoked=False):
        now = datetime.now(timezone.utc)
        # A session must expire after it starts; an expired one started earlier.
        started = min(now, now + expires_in - timedelta(hours=1))
        with engine.begin() as conn:
            session_id = conn.execute(
                text(
                    """INSERT INTO auth_sessions
                           (user_id, created_at, last_activity_at, expires_at, revoked_at)
                       VALUES (:u, :s, :s, :e, :r) RETURNING session_id"""
                ),
                {
                    "u": person.user_id,
                    "s": started,
                    "e": now + expires_in,
                    "r": now if revoked else None,
                },
            ).scalar_one()
        created.sessions.append(session_id)
        return create_access_token(
            person.user_id, person.role, person.branch_id, session_id
        )

    yield SimpleNamespace(
        staff=staff,
        base=created.pair[0],
        quote=created.pair[1],
        token=token,
        scalar=lambda sql, **params: _scalar(engine, sql, **params),
    )

    # Remove exactly what this test created: the pair had no rate before it.
    with engine.begin() as conn:
        pair = {"b": created.pair[0], "q": created.pair[1]}
        match = """(base_currency_id, quote_currency_id) IN ((:b, :q), (:q, :b))"""
        conn.execute(text(f"DELETE FROM exchange_rate_history WHERE {match}"), pair)
        conn.execute(text(f"DELETE FROM exchange_rates WHERE {match}"), pair)
        if created.sessions:
            conn.execute(
                text("DELETE FROM auth_sessions WHERE session_id = ANY(:ids)"),
                {"ids": created.sessions},
            )


def _scalar(engine, sql, **params):
    with engine.connect() as conn:
        return conn.scalar(text(sql), params)


@pytest.fixture
def api(world, app_engine):
    """The real application, its database calls going to the test database."""
    Session = sessionmaker(bind=app_engine, autoflush=False)

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    # A server error is returned as HTTP 500 instead of being raised here.
    client = TestClient(app, raise_server_exceptions=False)

    def call(method, path, person=None, *, token=None, **kwargs):
        if token is None and person is not None:
            token = world.token(person)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return client.request(method, path, headers=headers, **kwargs)

    yield call
    client.close()
    app.dependency_overrides.pop(get_db, None)


def _payload(world, **changes):
    return {
        "base_currency_id": world.base,
        "quote_currency_id": world.quote,
        "buy_rate": "3.70000000",
        "sell_rate": "3.75000000",
        **changes,
    }


def test_exchange_rate_api_flow(world, api):
    manager = world.staff.manager_a

    response = api("POST", "/exchange-rates", manager, json=_payload(world))
    assert response.status_code == 201, response.text
    rate = response.json()
    rate_id = rate["rate_id"]
    assert rate["updated_by"] == manager.user_id
    assert rate["buy_rate"] == "3.70000000"

    response = api("GET", "/exchange-rates", manager)
    assert response.status_code == 200, response.text
    assert any(item["rate_id"] == rate_id for item in response.json())

    response = api("GET", f"/exchange-rates/{rate_id}", manager)
    assert response.status_code == 200, response.text
    assert response.json()["sell_rate"] == "3.75000000"

    response = api(
        "PATCH", f"/exchange-rates/{rate_id}", manager, json={"buy_rate": "3.72000000"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["buy_rate"] == "3.72000000"
    assert response.json()["sell_rate"] == "3.75000000"

    response = api("GET", f"/exchange-rates/{rate_id}/history", manager)
    assert response.status_code == 200, response.text
    history = response.json()
    assert [entry["change_type"] for entry in history] == ["UPDATE", "INSERT"]
    assert history[0]["changed_by"] == manager.user_id
    assert history[1]["changed_by"] == manager.user_id

    response = api("POST", "/exchange-rates", manager, json=_payload(world))
    assert response.status_code == 409, response.text

    response = api(
        "POST", "/exchange-rates", manager,
        json=_payload(world, base_currency_id=999_999),
    )
    assert response.status_code == 400, response.text

    response = api(
        "PATCH", f"/exchange-rates/{rate_id}", world.staff.employee_b,
        json={"buy_rate": "1.00000000"},
    )
    assert response.status_code == 403, response.text
    assert str(world.scalar(
        "SELECT buy_rate FROM exchange_rates WHERE rate_id = :r", r=rate_id
    )) == "3.72000000"


def test_employee_with_the_permission_manages_rates(world, api):
    clerk = world.staff.rate_clerk_a

    response = api("POST", "/exchange-rates", clerk, json=_payload(world))
    assert response.status_code == 201, response.text
    rate_id = response.json()["rate_id"]
    assert response.json()["updated_by"] == clerk.user_id

    response = api(
        "PATCH", f"/exchange-rates/{rate_id}", clerk, json={"sell_rate": "3.80000000"}
    )
    assert response.status_code == 200, response.text
    assert world.scalar(
        "SELECT changed_by FROM exchange_rate_history "
        "WHERE rate_id = :r AND change_type = 'UPDATE'",
        r=rate_id,
    ) == clerk.user_id


def test_employee_without_the_permission_reads_but_cannot_change(world, api):
    created = api("POST", "/exchange-rates", world.staff.manager_a, json=_payload(world))
    rate_id = created.json()["rate_id"]
    employee = world.staff.employee_b

    assert api("GET", "/exchange-rates", employee).status_code == 200
    assert api("GET", f"/exchange-rates/{rate_id}", employee).status_code == 200
    assert api("GET", f"/exchange-rates/{rate_id}/history", employee).status_code == 200

    response = api(
        "PATCH", f"/exchange-rates/{rate_id}", employee, json={"buy_rate": "9.00000000"}
    )
    assert response.status_code == 403, response.text
    response = api(
        "POST", "/exchange-rates", employee,
        json=_payload(world, base_currency_id=world.quote, quote_currency_id=world.base),
    )
    assert response.status_code == 403, response.text

    assert str(world.scalar(
        "SELECT buy_rate FROM exchange_rates WHERE rate_id = :r", r=rate_id
    )) == "3.70000000"
    assert world.scalar(
        "SELECT count(*) FROM exchange_rate_history WHERE rate_id = :r", r=rate_id
    ) == 1


def test_rates_are_shared_by_all_branches(world, api):
    """Exchange rates have no branch column: one rate per currency pair for the
    whole company. A manager of another branch sees and may revise it."""
    created = api("POST", "/exchange-rates", world.staff.manager_a, json=_payload(world))
    rate_id = created.json()["rate_id"]

    listed_b = api("GET", "/exchange-rates", world.staff.employee_b).json()
    assert any(item["rate_id"] == rate_id for item in listed_b)

    response = api(
        "PATCH", f"/exchange-rates/{rate_id}", world.staff.manager_b,
        json={"buy_rate": "3.71000000"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["updated_by"] == world.staff.manager_b.user_id

    response = api(
        "POST", "/exchange-rates", world.staff.manager_b, json=_payload(world)
    )
    assert response.status_code == 409, "a branch cannot add its own copy of a pair"


@pytest.mark.parametrize(
    ("who", "kind", "expected"),
    [
        ("nobody", "none", {401, 403}),
        ("manager_a", "garbage", {401}),
        ("manager_a", "revoked", {401}),
        ("manager_a", "expired", {401}),
        ("inactive_a", "valid", {401}),
        ("must_change_b", "valid", {403}),
    ],
)
def test_requests_without_a_valid_session_are_refused(world, api, who, kind, expected):
    person = getattr(world.staff, who, None)
    token = {
        "none": None,
        "garbage": "not-a-token",
        "revoked": lambda: world.token(person, revoked=True),
        "expired": lambda: world.token(person, expires_in=-timedelta(minutes=1)),
        "valid": lambda: world.token(person),
    }[kind]
    token = token() if callable(token) else token

    for method, path, body in [
        ("GET", "/exchange-rates", None),
        ("POST", "/exchange-rates", _payload(world)),
    ]:
        response = api(method, path, token=token or "", json=body)
        assert response.status_code in expected, (method, response.text)

    assert world.scalar(
        "SELECT count(*) FROM exchange_rates WHERE base_currency_id = :b",
        b=world.base,
    ) == 0


def _post_reversed_pair(world, api):
    return api(
        "POST", "/exchange-rates", world.staff.manager_a,
        json=_payload(world, base_currency_id=world.quote, quote_currency_id=world.base),
    )


def test_reversed_currency_pair_is_refused(world, api):
    """The database only accepts a pair whose base currency has the higher
    priority (the lower exchange_priority); the reverse pair stores nothing."""
    response = _post_reversed_pair(world, api)

    assert response.status_code >= 400, response.text
    assert world.scalar(
        "SELECT count(*) FROM exchange_rates WHERE base_currency_id = :q",
        q=world.quote,
    ) == 0


@pytest.mark.xfail(
    strict=True,
    reason="Known defect: the database refusal (Invalid currency pair priority) "
    "is not translated, so the API answers HTTP 500 instead of 400.",
)
def test_reversed_currency_pair_is_a_client_error(world, api):
    response = _post_reversed_pair(world, api)
    assert response.status_code == 400, response.text


def test_rate_values_are_validated(world, api):
    manager = world.staff.manager_a
    for body in [
        _payload(world, buy_rate="0"),
        _payload(world, sell_rate="-1"),
        _payload(world, buy_rate="1.123456789"),
        _payload(world, quote_currency_id=world.base),
    ]:
        response = api("POST", "/exchange-rates", manager, json=body)
        assert response.status_code == 422, (body, response.text)

    rate_id = api("POST", "/exchange-rates", manager, json=_payload(world)).json()["rate_id"]
    for body, status in [
        ({}, 422),
        ({"buy_rate": "0"}, 422),
        ({"buy_rate": "3.70000000", "sell_rate": "3.75000000"}, 400),
    ]:
        response = api("PATCH", f"/exchange-rates/{rate_id}", manager, json=body)
        assert response.status_code == status, (body, response.text)
    assert world.scalar(
        "SELECT count(*) FROM exchange_rate_history WHERE rate_id = :r", r=rate_id
    ) == 1


def test_unknown_rate_is_not_found(world, api):
    manager = world.staff.manager_a
    missing = world.scalar("SELECT coalesce(max(rate_id), 0) + 1000 FROM exchange_rates")

    assert api("GET", f"/exchange-rates/{missing}", manager).status_code == 404
    assert api("GET", f"/exchange-rates/{missing}/history", manager).status_code == 404
    response = api(
        "PATCH", f"/exchange-rates/{missing}", manager, json={"buy_rate": "1.00000000"}
    )
    assert response.status_code == 404


def test_guard_refuses_a_database_without_test_in_its_name(engine):
    other = create_engine(engine.url.set(database="postgres"))
    try:
        with pytest.raises(RuntimeError, match="non-test database: postgres"):
            _assert_disposable_database(other)
    finally:
        other.dispose()


def test_guard_reads_the_application_database_from_env(tmp_path, monkeypatch):
    # A file of its own: .env exists on a development computer only.
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql+psycopg://api:x@localhost:5433/EZZ_finex_db\n"
                   "POSTGRES_DB=ezz_other_db\n", encoding="utf-8")
    monkeypatch.setitem(globals(), "PROJECT_ENV", env)
    assert _configured_database_names() == {"ezz_finex_db", "ezz_other_db"}


def test_guard_refuses_the_database_configured_in_env(engine, monkeypatch):
    name = _scalar(engine, "SELECT current_database()")
    monkeypatch.setitem(globals(), "_configured_database_names", lambda: {name.lower()})
    with pytest.raises(RuntimeError, match="configured in .env"):
        _assert_disposable_database(engine)
