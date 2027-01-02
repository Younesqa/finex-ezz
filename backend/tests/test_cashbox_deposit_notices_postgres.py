"""PostgreSQL tests of migration a8c4e6d2f719: money was put into the cashbox of an employee."""

from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import deposit, rates, staff  # noqa: F401
from tests.test_exchanges_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_vouchers_postgres import till  # noqa: F401

REVISION, PREVIOUS = "a8c4e6d2f719", "f5d2b8c6a397"


def box_of(till, user, code="USD"):  # noqa: F811
    return till.scalar(
        "SELECT cashbox_id FROM cashboxes WHERE branch_id = :b AND currency_id = :c"
        " AND user_id IS NOT DISTINCT FROM :u",
        b=till.manager.branch_id, c=till.currencies[code], u=user and user.user_id)


def notices(till, user):  # noqa: F811
    items = till.api.get("/api/notifications", user).json()["items"]
    return [item for item in items if item["notification_type"] == "cashbox_deposit"]


def test_the_owner_of_the_cashbox_is_told_once(till):  # noqa: F811
    before, others = notices(till, till.employee), notices(till, till.manager)
    box, key = box_of(till, till.employee, "ILS"), uuid4()
    for _ in range(2):  # The second one is a repeated request.
        assert deposit(till.api, till.manager, box, "1250.50", key).status_code == 200
    new = [item for item in notices(till, till.employee) if item not in before]
    assert len(new) == 1
    assert new[0]["title"] == "أُضيف رصيد إلى صندوقك"
    assert new[0]["message"] == "أُضيف مبلغ 1,250.50 ILS إلى صندوقك. افتح صندوقك لعرض رصيده."
    assert (new[0]["action_type"], new[0]["action_id"]) == ("cashbox", box)
    assert not new[0]["is_read"]
    assert notices(till, till.manager) == others


def test_nobody_is_told_about_the_own_cashbox_the_vault_or_a_refusal(till):  # noqa: F811
    count = "SELECT count(*) FROM notifications WHERE notification_type = 'cashbox_deposit'"
    before = till.scalar(count)
    for user in (till.manager, None):
        assert deposit(till.api, till.manager, box_of(till, user)).status_code == 200
    assert deposit(till.api, till.manager, box_of(till, till.employee), "0").status_code >= 400
    assert till.scalar(count) == before


def test_the_opening_balance_is_told_too(till):  # noqa: F811
    """A manager puts money into a new cashbox this way first (migration d3f9b7e5a128)."""
    def post(user):
        return till.api("/api/opening-balances",
                        {"cashbox_id": box_of(till, user), "amount": "100.00"},
                        till.manager, None)

    before, others = notices(till, till.employee), notices(till, till.manager)
    assert post(till.employee).status_code == 201
    new = [item for item in notices(till, till.employee) if item not in before]
    assert [item["message"] for item in new] == [
        "أُضيف مبلغ 100.00 USD إلى صندوقك. افتح صندوقك لعرض رصيده."]
    assert new[0]["action_id"] == box_of(till, till.employee)
    # It is recorded only once, and a refusal tells nobody.
    assert post(till.employee).status_code == 409
    assert post(till.manager).status_code == 201
    assert len(notices(till, till.employee)) == len(before) + 1
    assert notices(till, till.manager) == others


def test_the_migration_down_and_up(till, engine, app_engine):  # noqa: F811
    assert deposit(till.api, till.manager, box_of(till, till.employee)).status_code == 200
    engine.dispose()
    app_engine.dispose()
    name = f"finex_notice_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def state():
        with copy.connect() as conn:
            return [tuple(row) for row in conn.execute(text(
                """SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                   FROM pg_proc p WHERE proname ~ 'deposit' AND prokind = 'f'
                   UNION ALL
                   SELECT conname, pg_get_constraintdef(oid), NULL FROM pg_constraint
                   WHERE conrelid = 'notifications'::regclass ORDER BY 1"""))]

    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        now = state()
        _alembic(url, "downgrade", PREVIOUS)
        assert "cashbox_deposit" not in str(state())
        _alembic(url, "upgrade", REVISION)
        assert state() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
