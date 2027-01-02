"""PostgreSQL tests of migration b9d5f7a3e821: a transfer far above what is usual."""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

REVISION, PREVIOUS = "b9d5f7a3e821", "a8c4e6d2f719"


@pytest.fixture
def sender(rates, api):  # noqa: F811
    """The branch env.sender: its manager, and an employee who issues the transfers."""
    rates.employee = rates.user(rates.colleague_id)

    def send(amount, days_ago=0, collected=True, code="USD", **changes):
        response = api("/transfers", {
            **rates.payload, "amount": str(amount), "currency_id": rates.currencies[code],
            "receiving_branch_id": rates.receiver.branch_id, **changes},
            rates.employee, uuid4())
        assert response.status_code == 201, response.text
        number = response.json()["transaction_id"]
        with rates.owner.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("""UPDATE transactions SET
                created_at = created_at - make_interval(days => :d),
                transaction_status = :s WHERE transaction_id = :t"""),
                {"d": days_ago, "s": "completed" if collected else "pending", "t": number})
        return number

    def alerts(user=None):
        items = api.get("/api/notifications", user or rates.employee).json()["items"]
        return [i for i in items if i["notification_type"] == "unusual_transfer"]

    def monthly(amount=1000, months=3, **changes):
        for month in range(months, 0, -1):
            send(amount, 30 * month + 5, **changes)

    rates.send, rates.alerts, rates.monthly, rates.api = send, alerts, monthly, api
    return rates


@pytest.fixture(autouse=True)
def _owner(rates, engine):  # noqa: F811
    rates.owner = engine


def beneficiary(sender, name, document=None):
    return sender.execute(
        """INSERT INTO beneficiaries (customer_id, full_name_ar, document_type, document_number)
           VALUES (:c, :n, :t, :d) RETURNING beneficiary_id""",
        c=sender.payload["customer_id"], n=name, t=document and "passport", d=document)


def test_five_times_the_usual_amount(sender):
    sender.monthly()
    assert sender.alerts() == []
    number = sender.send(5000, collected=False)
    for user in (sender.employee, sender.user(sender.sender.user_id)):
        (alert,) = sender.alerts(user)
        assert alert["title"] == "حركة غير اعتيادية"
        assert alert["message"] == (
            "حوالة بمبلغ 5,000.00 USD، والمعتاد من هذا المرسل إلى المستفيد نفسه نحو"
            " 1,000.00 USD. تحقق من سببها قبل إتمامها.")
        assert (alert["action_type"], alert["action_id"]) == ("transfer_alert", number)
    assert sender.alerts(sender.receiver) == []
    other = sender.user(sender.add_employee(sender.sender.branch_id))
    assert sender.alerts(other) == []
    # What the app opens: this transfer, and only for its branches.
    (found,) = sender.api.get("/transfers", sender.employee, transaction_id=number).json()
    assert found["transaction_id"] == number
    stranger = sender.user(sender.colleague_id)
    stranger.branch_id = 0
    assert sender.api.get("/transfers", stranger, transaction_id=number).json() == []


@pytest.mark.parametrize(("usual", "months", "amount", "count"), [
    (1000, 3, 3000, 1),
    (1000, 3, 2999, 0),
    (1000, 2, 5000, 0),   # Too few to know what is usual.
    (50, 3, 499, 0),      # Too small to matter.
    (50, 3, 500, 1),
])
def test_the_limits(sender, usual, months, amount, count):
    sender.monthly(usual, months)
    sender.send(amount)
    assert len(sender.alerts()) == count


def test_one_large_transfer_does_not_become_usual(sender):
    sender.monthly()
    sender.send(5000, 20)
    sender.send(5000)
    assert len(sender.alerts()) == 2


def test_an_amount_that_was_split(sender):
    sender.monthly()
    sender.send(1000, 4, collected=False)
    sender.send(1000, 2, collected=False)
    assert sender.alerts() == []
    for _ in range(2):  # Only the one that crosses the limit.
        sender.send(1000, collected=False)
    (alert,) = sender.alerts()
    assert "3,000.00 USD خلال 30 يوماً، والمعتاد نحو 1,000.00 USD" in alert["message"]


def test_what_does_not_count_as_usual(sender):
    sender.monthly(collected=False)
    sender.monthly(beneficiary_id=beneficiary(sender, "شخص آخر"))
    for _ in range(3):
        sender.send(1000, 400)
    sender.send(5000)
    assert sender.alerts() == []


@pytest.mark.parametrize("same", ("name", "document"))
def test_a_beneficiary_that_was_entered_again(sender, same):
    number = uuid4().hex[:10]
    first = beneficiary(sender, "أحمد  محمود", number)
    again = beneficiary(sender, *(("احمد محمود",) if same == "name" else ("A. Mahmoud", number)))
    sender.monthly(beneficiary_id=first)
    sender.send(5000, beneficiary_id=again)
    assert len(sender.alerts()) == 1


def test_currencies_are_compared_in_usd(sender):
    sender.monthly()
    sender.send(5000, code="ILS")
    assert sender.alerts() == []
    sender.send(20000, code="ILS")
    (alert,) = sender.alerts()
    assert "20,000.00 ILS (ما يعادل " in alert["message"]


def test_a_failure_never_stops_the_transfer(sender):
    sender.monthly()
    rename = "ALTER FUNCTION finex_private.work_key{}(text) RENAME TO work_key{}"
    sender.execute(rename.format("", "_gone"))
    try:
        sender.send(5000)
    finally:
        sender.execute(rename.format("_gone", ""))
    assert sender.alerts() == []


def test_the_migration_down_and_up(sender, engine, app_engine):  # noqa: F811
    sender.monthly()
    sender.send(5000)
    engine.dispose()
    app_engine.dispose()
    name = f"finex_unusual_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def state():
        with copy.connect() as conn:
            return [tuple(row) for row in conn.execute(text(
                """SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                   FROM pg_proc p WHERE proname ~ 'detect' AND prokind = 'f'
                   UNION ALL
                   SELECT conname, pg_get_constraintdef(oid), NULL FROM pg_constraint
                   WHERE conrelid = 'notifications'::regclass
                   UNION ALL
                   SELECT tgname, pg_get_triggerdef(oid), NULL FROM pg_trigger
                   WHERE tgrelid = 'transactions'::regclass AND NOT tgisinternal
                   ORDER BY 1"""))]

    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        now = state()
        _alembic(url, "downgrade", PREVIOUS)
        assert "unusual" not in str(state())
        _alembic(url, "upgrade", REVISION)
        assert state() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
