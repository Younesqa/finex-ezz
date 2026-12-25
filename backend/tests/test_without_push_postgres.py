"""PostgreSQL tests of the API on a database with f7d3a9c1e584 but without the push migration
d6a2f8b4c917: push says that it is not there, and everything else works.

They run on a copy of the test database.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app import push_worker
from app.core.db_actor import act_as
from app.core.security import hash_password
from app.db.session import get_db
from app.main import app
from tests.test_attendance_postgres import _alembic
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

BEFORE_PUSH = "f7d3a9c1e584"
PASSWORD = "A-Test-Passw0rd!"


@pytest.fixture
def bare(env, engine, app_engine):  # noqa: F811
    """The API on the copy, with both managers of [env] signed in over HTTP."""
    name = f"finex_nopush_test_{uuid4().hex[:8]}"
    # Without connections, so that the database can be copied.
    engine.dispose()
    app_engine.dispose()
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    url = engine.url.set(database=name)
    copy = create_engine(url, poolclass=NullPool)
    login = create_engine(app_engine.url.set(database=name), poolclass=NullPool)

    def owner(sql, **params):
        with copy.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def override_db():
        with sessionmaker(bind=login, autoflush=False)() as db:
            yield db

    client = None
    try:
        if owner("SELECT to_regclass('public.push_outbox') IS NOT NULL"):
            _alembic(url, "downgrade", BEFORE_PUSH)
        assert owner("SELECT version_num FROM alembic_version") == BEFORE_PUSH
        assert owner("SELECT count(*) FROM pg_proc WHERE proname LIKE '%push%'") == 0
        app.dependency_overrides[get_db] = override_db
        client = TestClient(app, raise_server_exceptions=False)

        def sign_in(user):
            username = f"np-{uuid4().hex[:10]}"
            owner("UPDATE users SET username = :n, password_hash = :p WHERE user_id = :u",
                  n=username, p=hash_password(PASSWORD), u=user.user_id)
            answer = client.post("/auth/login", json={
                "username": username, "password": PASSWORD})
            assert answer.status_code == 200, answer.text
            return SimpleNamespace(
                user=user, tokens=answer.json(),
                headers={"Authorization": f"Bearer {answer.json()['access_token']}"})

        yield SimpleNamespace(
            env=env, owner=owner, http=client, Session=sessionmaker(bind=login),
            sign_in=sign_in, boss=sign_in(env.sender), other=sign_in(env.receiver))
    finally:
        app.dependency_overrides.pop(get_db, None)
        if client:
            client.close()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


def test_push_says_that_it_is_not_there(bare):
    fid = {"installation_id": "a" * 22, "platform": "android"}
    for method, path, body in (("PUT", "/api/push/device", fid),
                               ("DELETE", "/api/push/device", None),
                               ("GET", f"/api/push/events/{uuid4()}", None)):
        response = bare.http.request(method, path, json=body, headers=bare.boss.headers)
        assert response.status_code == 503, (path, response.text)
        assert "غير مفعّلة" in response.json()["detail"]
        # Nor does it tell strangers anything.
        assert bare.http.request(method, path, json=body).status_code in (401, 403)


def test_everything_else_works(bare):
    http, boss = bare.http, bare.boss.headers
    assert http.get("/health").json()["status"] == "healthy"
    for path in ("/auth/me", "/cashboxes/balances", "/cashboxes/employees",
                 "/cashboxes/statement", "/valuation-rates", "/transfers",
                 "/transfers/currencies", "/customers", "/exchanges", "/api/branches",
                 "/api/users", "/api/attendance", "/api/employee-transfers",
                 "/api/payout-authorizations", "/api/notifications",
                 "/api/reports/balance-sheet", "/api/expenses/options",
                 "/api/vouchers"):
        response = http.get(path, headers=boss)
        assert response.status_code == 200, (path, response.text)

    # An event stores its notification, and the end of a session needs no device.
    branch = bare.env.sender.branch_id
    name = f"np-{uuid4().hex[:10]}"
    bare.owner("""INSERT INTO users (branch_id, full_name, username, password_hash, role)
                  VALUES (:b, :n, :n, 'x', 'employee')""", b=branch, n=name)
    assert http.post("/auth/password-reset-requests",
                     json={"username": name}).status_code == 202
    page = http.get("/api/notifications", headers=boss).json()
    assert page["unread_count"] == 1
    assert http.patch(f"/api/notifications/{page['items'][0]['notification_id']}",
                      json={"is_read": True}, headers=boss).status_code == 200
    renewed = http.post("/auth/refresh", json={
        "refresh_token": bare.boss.tokens["refresh_token"]})
    assert renewed.status_code == 200, renewed.text
    assert http.post("/auth/logout", headers=boss, json={
        "refresh_token": renewed.json()["refresh_token"]}).status_code == 200
    assert http.get("/auth/me", headers=boss).status_code == 401


def test_the_reads_are_protected_without_push(bare):
    read = text("SELECT count(*) FROM finex_api_list_cashboxes(:u, true)")
    boss, other = bare.env.sender.user_id, bare.env.receiver.user_id
    with bare.Session() as db:
        act_as(db, boss)
        assert db.scalar(read, {"u": boss}) > 0
        with pytest.raises(DBAPIError) as error:
            db.scalar(read, {"u": other})
        assert error.value.orig.sqlstate == "42501"


def test_the_worker_waits_and_harms_nothing(bare, monkeypatch, caplog):
    """The loop itself, with a client that must never be used."""
    class Stop(Exception):
        pass

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            raise Stop

    waits = []
    monkeypatch.setattr(push_worker, "SessionLocal", bare.Session)
    monkeypatch.setattr(push_worker.time, "sleep", sleep)
    with pytest.raises(Stop):
        push_worker.run(client=None)
    assert waits == [30, 30] and "not ready" in caplog.text
    assert bare.http.get("/health").status_code == 200
