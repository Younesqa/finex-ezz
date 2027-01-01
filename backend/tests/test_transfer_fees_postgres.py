"""PostgreSQL tests of the transfer fee that a branch manager sets (migration c8f5a2e6d149)."""

from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from app.core.dependencies import get_current_user
from app.main import app
from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

REVISION, PREVIOUS = "c8f5a2e6d149", "b4e8d1c7f935"


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)

    def set_fee(kind, value=None, code="USD", user=None):
        user = user or env.manager
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app).put("/transfers/fees", json={
            "currency_id": env.currencies[code], "fee_type": kind, "fee_value": value})

    def issue(amount, fee, code="USD", user=None, key=None):
        return api("/transfers", {**env.payload, "amount": amount, "fee_amount": fee,
                                  "currency_id": env.currencies[code]},
                   user or env.employee, key or uuid4())

    def shown(user, code="USD"):
        (item,) = [c for c in api.get("/transfers/currencies", user).json()
                   if c["currency_code"] == code]
        return item["fee_type"], item["fee_value"] and Decimal(item["fee_value"])

    env.set_fee, env.issue, env.shown, env.api = set_fee, issue, shown, api
    return env


def refused(response, status, words=""):
    assert response.status_code == status, response.text
    assert words in str(response.json()["detail"])


@pytest.mark.parametrize("kind, value, amount, fee, wrong", [
    ("fixed", "10.00", "100.00", "10.00", ("0", "9.99", "10.01")),
    ("percent", "1.50", "1000.00", "15.00", ("0", "14.99", "1.50")),
    ("percent", "0.25", "10.00", "0.03", ("0.02",)),    # 0.025 is rounded up
    ("percent", "1.00", "0.49", "0.00", ("0.01",)),
    ("fixed", "0", "100.00", "0", ("0.01",)),
])
def test_only_the_fee_of_the_rule_is_accepted(desk, kind, value, amount, fee, wrong):
    answer = desk.set_fee(kind, value)
    assert answer.status_code == 200, answer.text
    assert desk.shown(desk.employee) == (kind, Decimal(value))
    for user in (desk.employee, desk.manager):    # the manager's own transfers, too
        for other in wrong:
            refused(desk.issue(amount, other, user=user), 409, "العمولة لا تطابق")
        issued = desk.issue(amount, fee, user=user)
        assert issued.status_code == 201, issued.text
        assert Decimal(issued.json()["transfer"]["fee_amount"]) == Decimal(fee)


def test_a_rule_is_for_one_currency_of_one_branch(desk):
    assert desk.shown(desk.employee) == (None, None)
    assert desk.issue("100.00", "7.77").status_code == 201
    desk.set_fee("percent", "2")
    assert desk.issue("100.00", "7.77", "ILS").status_code == 201
    assert desk.shown(desk.employee, "ILS") == (None, None)
    assert desk.shown(desk.other) == (None, None)


def test_the_newest_rule_counts_and_all_are_kept(desk):
    key = uuid4()
    desk.set_fee("fixed", "5")
    first = desk.issue("100.00", "5.00", key=key)
    desk.set_fee("percent", "3")
    # A repeated request gets its first result.
    again = desk.issue("100.00", "5.00", key=key)
    assert again.status_code == 201
    assert again.json()["transaction_id"] == first.json()["transaction_id"]
    refused(desk.issue("100.00", "5.00"), 409, "العمولة")
    assert desk.issue("100.00", "3.00").status_code == 201
    assert desk.set_fee("manual").status_code == 200
    assert desk.shown(desk.employee) == (None, None)
    assert desk.issue("100.00", "4.44").status_code == 201
    assert desk.rows("""SELECT fee_type, fee_value, created_by FROM transfer_fee_rules
                        WHERE branch_id = :b ORDER BY rule_id""", b=desk.manager.branch_id) == [
        ("fixed", Decimal(5), desk.manager.user_id),
        ("percent", Decimal(3), desk.manager.user_id),
        ("manual", None, desk.manager.user_id)]


def test_who_sets_what(desk, engine):  # noqa: F811
    assert desk.set_fee("fixed", "5", user=desk.employee).status_code == 403
    for kind, value in (("percent", "100.01"), ("fixed", "-1"), ("fixed", "1.001"),
                        ("fixed", None), ("manual", "1"), ("free", "1")):
        assert desk.set_fee(kind, value).status_code == 422, (kind, value)

    # With SQL alone, past the API.
    usd, branch = desk.currencies["USD"], desk.manager.branch_id
    call = "SELECT finex_api_set_transfer_fee(:c, :k, CAST(:v AS numeric))"
    for user, kind, value in (
        (desk.employee, "fixed", "1"), (desk.manager, "percent", "101"),
        (desk.manager, "percent", "NaN"), (desk.manager, "fixed", "Infinity"),
        (desk.manager, "fixed", "0.001"), (desk.manager, "fixed", None),
        (desk.manager, None, "1"), (desk.manager, "manual", "1"),
    ):
        with desk.Session() as db, pytest.raises(DBAPIError) as error:
            act_as(db, user.user_id)
            db.execute(text(call), {"c": usd, "k": kind, "v": value})
        assert error.value.orig.sqlstate in ("42501", "FX409"), (kind, value)
    if desk.Session.kw["bind"].url.username != engine.url.username:
        for sql in ("INSERT INTO transfer_fee_rules (branch_id, currency_id, fee_type,"
                    " fee_value, created_by) VALUES (:b, :c, 'fixed', 0, :u)",
                    "UPDATE transfer_fee_rules SET fee_value = 0 WHERE branch_id = :b"
                    " AND currency_id = :c AND created_by = :u"):
            with desk.Session() as db, pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(sql), {"b": branch, "c": usd, "u": desk.employee.user_id})
    assert desk.shown(desk.manager) == (None, None)


def test_a_large_transfer_with_a_fee_rule_still_waits(desk):
    desk.set_fee("percent", "1")
    transfer = desk.issue("5000.00", "50.00").json()["transfer"]
    assert transfer["approval_status"] == "pending"
    decided = desk.api(f"/transfers/{transfer['transaction_id']}/decision",
                       {"decision": "approve"}, desk.manager, None)
    assert decided.status_code == 200
    collected = desk.api(f"/transfers/{transfer['transaction_id']}/collect",
                         {"cashbox_id": desk.boxes(desk.employee.user_id)["USD"]},
                         desk.employee, uuid4())
    assert collected.status_code == 200, collected.text
    assert desk.balances(desk.employee.user_id)["USD"] == Decimal("5050.00")


def test_the_migration_down_and_up(desk, engine, app_engine):  # noqa: F811
    desk.set_fee("fixed", "5")
    engine.dispose()
    app_engine.dispose()
    name = f"finex_fees_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def functions():
        with copy.connect() as conn:
            return [tuple(row) for row in conn.execute(text(
                """SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                   FROM pg_proc p WHERE prokind = 'f' AND pronamespace IN (
                       'public'::regnamespace, 'finex_private'::regnamespace) ORDER BY 1"""))]

    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        now = functions()
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "transfer_fee" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert functions() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
