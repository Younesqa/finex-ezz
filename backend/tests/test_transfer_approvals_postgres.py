"""PostgreSQL tests of large transfers, which wait for a manager (migration b4e8d1c7f935).

Two employees of one branch, their manager and a manager of another branch, over HTTP and
with SQL as the login of the API.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from app.services import transfer_service
from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

REVISION, PREVIOUS = "b4e8d1c7f935", "a9c4f7e1d358"


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.colleague = env.user(env.add_employee(env.sender.branch_id))
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)
    env.api = api

    def issue(amount="5000.00", code="USD", user=None, key=None):
        response = api("/transfers", {**env.payload, "amount": amount,
                                      "currency_id": env.currencies[code]},
                       user or env.employee, key or uuid4())
        assert response.status_code == 201, response.text
        return response.json()["transfer"]

    def decide(transfer, decision="approve", reason=None, user=None):
        return api(f"/transfers/{transfer['transaction_id']}/decision",
                   {"decision": decision, "reason": reason}, user or env.manager, None)

    def collect(transfer, user=None):
        user = user or env.employee
        return api(f"/transfers/{transfer['transaction_id']}/collect",
                   {"cashbox_id": env.boxes(user.user_id)[transfer["currency_code"]]},
                   user, uuid4())

    def listed(user, **params):
        response = api.get("/transfers/approvals", user, **params)
        assert response.status_code == 200, response.text
        return response.json()

    def told(transfer):
        return env.rows(
            """SELECT user_id, notification_type, title, message, for_managers
               FROM notifications WHERE action_type = 'transfer' AND action_id = :t
               ORDER BY notification_id""", t=transfer["transaction_id"])

    def state(transfer):
        return env.rows(
            """SELECT t.transaction_status, d.payout_status,
                      (SELECT count(*) FROM journal_entries j
                       WHERE j.transaction_id = t.transaction_id)
               FROM transactions t JOIN transfer_details d USING (transaction_id)
               WHERE t.transaction_id = :t""", t=transfer["transaction_id"])[0]

    env.issue, env.decide, env.collect = issue, decide, collect
    env.listed, env.told, env.state = listed, told, state
    yield env
    # Other tests take copies of this database back to earlier versions.
    env.execute("""UPDATE approvals SET approval_status = 'rejected', reviewed_at = now(),
                       reviewed_by = requested_by
                   WHERE approval_status = 'pending' AND transaction_id IN (
                       SELECT transaction_id FROM transactions
                       WHERE transaction_type = 'outgoing_transfer')""")


def refused(response, status, words):
    assert response.status_code == status, response.text
    assert words in response.json()["detail"]


# The rates of the fixture: ILS 0.27, JOD 1.41, EUR 1.10.
@pytest.mark.parametrize("code, below, from_here, usd", [
    ("USD", "4999.99", "5000.00", "5000.00"),
    ("ILS", "18518.49", "18518.52", "5000.00"),
    ("JOD", "3546.09", "3546.10", "5000.00"),
    ("EUR", "4545.44", "4545.46", "5000.01"),
])
def test_the_value_in_dollars_decides_whether_a_manager_is_asked(
        desk, code, below, from_here, usd):
    small = desk.issue(below, code)
    assert small["approval_status"] is None and desk.told(small) == []
    large = desk.issue(from_here, code)
    assert (large["approval_status"], large["transaction_status"]) == ("pending", "pending")
    (row,) = desk.told(large)
    amount = f"{Decimal(from_here):,.2f} {code}"
    assert row[:2] == (desk.manager.user_id, "transfer_request") and row[4] is True
    assert f"بقيمة {amount}" in row[3]
    assert ("ما يعادل" in row[3]) == (code != "USD")
    assert f"{Decimal(usd):,.2f} USD" in row[3]
    (request,) = desk.listed(desk.manager, status="pending")
    assert request["transaction_id"] == large["transaction_id"]
    assert Decimal(request["amount_usd"]) == Decimal(usd)


def balances(desk, user):
    return {code: Decimal(balance) for code, balance in desk.rows(
        """SELECT c.currency_code, b.balance FROM cashboxes b
           JOIN currencies c USING (currency_id) WHERE b.user_id = :u""", u=user.user_id)}


def test_an_approval_puts_the_money_into_the_cashbox_of_the_employee(desk):
    transfer = desk.issue("6000.00")
    others = balances(desk, desk.manager), balances(desk, desk.colleague)
    for user in (desk.employee, desk.colleague, desk.manager):
        refused(desk.collect(transfer, user), 409, "بانتظار موافقة")
    assert desk.state(transfer) == ("pending", "pending", 0)

    answer = desk.decide(transfer)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["approval_status"], body["transaction_status"]) == ("approved", "approved")
    assert body["reviewed_by_name"] == desk.manager.full_name
    # The amount and the fee of 2.50, and only in this cashbox.
    assert desk.state(transfer) == ("approved", "pending", 1)
    assert balances(desk, desk.employee) == {
        "USD": Decimal("6002.50"), "ILS": 0, "JOD": 0, "EUR": 0}
    assert others == (balances(desk, desk.manager), balances(desk, desk.colleague))
    assert desk.rows("""SELECT a.account_code, l.debit, l.credit, j.created_by, j.entry_status
                        FROM journal_entries j JOIN journal_entry_lines l USING (entry_id)
                        JOIN accounts a USING (account_id)
                        WHERE j.transaction_id = :t ORDER BY 1""",
                     t=transfer["transaction_id"]) == [
        ("1100", Decimal("6002.5"), 0, desk.employee.user_id, "posted"),
        ("2100", 0, 6000, desk.employee.user_id, "posted"),
        ("4200", 0, Decimal("2.5"), desk.employee.user_id, "posted")]
    last = desk.told(transfer)[-1]
    assert last[:2] == (desk.employee.user_id, "transfer_decision") and last[4] is False
    assert "وافق" in last[3] and "6,000.00 USD" in last[3]

    assert "إلى صندوقك" in last[3]

    # Collecting it again, or approving it again, adds nothing.
    refused(desk.collect(transfer), 409, "حُصّلت هذه الحوالة من قبل")
    refused(desk.decide(transfer), 409, "مسبقاً")
    assert balances(desk, desk.employee)["USD"] == Decimal("6002.50")
    paid = desk.api(f"/transfers/{transfer['transaction_id']}/payout",
                    {"cashbox_id": desk.receiver.cashbox_id}, desk.other, uuid4())
    assert paid.status_code == 200, paid.text
    assert desk.state(transfer) == ("completed", "paid", 2)


def test_the_currency_decides_the_cashbox(desk):
    transfer = desk.issue("20000.00", "ILS")
    assert desk.decide(transfer).status_code == 200
    assert balances(desk, desk.employee) == {
        "ILS": Decimal("20002.50"), "USD": 0, "JOD": 0, "EUR": 0}


@pytest.mark.parametrize("change, back, words", [
    ("UPDATE users SET is_active = false WHERE user_id = :u",
     "UPDATE users SET is_active = true WHERE user_id = :u", "معطّل"),
    ("UPDATE cashboxes SET is_active = false WHERE user_id = :u",
     "UPDATE cashboxes SET is_active = true WHERE user_id = :u", "صندوق نشط")])
def test_without_a_cashbox_for_the_money_the_request_keeps_waiting(desk, change, back, words):
    transfer = desk.issue()
    desk.execute(change, u=desk.employee.user_id)
    refused(desk.decide(transfer), 409, words)
    assert desk.state(transfer) == ("pending", "pending", 0)
    assert len(desk.told(transfer)) == 1
    assert len(desk.listed(desk.manager, status="pending")) == 1
    desk.execute(back, u=desk.employee.user_id)
    assert desk.decide(transfer).status_code == 200
    assert balances(desk, desk.employee)["USD"] == Decimal("5002.50")


def test_a_closed_cashbox_takes_no_money(desk):
    transfer = desk.issue()
    closed = desk.api("/cashboxes/closings", {"counts": [
        {"currency_id": c, "expected": "0.00", "counted": "0.00"}
        for c in desk.currencies.values()]}, desk.employee, None)
    assert closed.status_code in (200, 201), closed.text
    refused(desk.decide(transfer), 409, "الصندوق مغلق")
    assert desk.state(transfer) == ("pending", "pending", 0)


def test_an_approval_from_before_is_still_collected_by_the_employee(desk):
    transfer = desk.issue()
    desk.execute("""UPDATE approvals SET approval_status = 'approved', reviewed_at = now(),
                        reviewed_by = :m WHERE transaction_id = :t""",
                 m=desk.manager.user_id, t=transfer["transaction_id"])
    assert desk.collect(transfer).status_code == 200
    assert balances(desk, desk.employee)["USD"] == Decimal("5002.50")


def test_a_rejected_transfer_is_closed_for_good(desk):
    transfer = desk.issue()
    for reason in (None, "  ", "لا"):
        assert desk.decide(transfer, "reject", reason).status_code == 422
    answer = desk.decide(transfer, "reject", "  مصدر الأموال غير واضح ")
    assert answer.status_code == 200, answer.text
    assert answer.json()["review_notes"] == "مصدر الأموال غير واضح"
    assert desk.state(transfer) == ("rejected", "cancelled", 0)
    assert set(balances(desk, desk.employee).values()) == {0}
    refused(desk.collect(transfer), 409, "رفض مدير الفرع")
    refused(desk.decide(transfer), 409, "مسبقاً")
    message = desk.told(transfer)[-1][3]
    # The reason is in the request, not in the notification.
    assert "رفض" in message and "مصدر" not in message
    (own,) = desk.listed(desk.employee)
    assert own["review_notes"] == "مصدر الأموال غير واضح"


def test_a_manager_needs_nobody(desk):
    transfer = desk.issue("9000.00", user=desk.manager)
    assert transfer["approval_status"] is None and desk.told(transfer) == []
    assert desk.collect(transfer, desk.manager).status_code == 200


def test_who_sees_and_decides(desk):
    transfer = desk.issue()
    assert desk.decide(transfer, user=desk.employee).status_code == 403
    refused(desk.decide(transfer, user=desk.other), 404, "غير موجود")
    refused(desk.decide({"transaction_id": 2**31 - 1}), 404, "غير موجود")
    refused(desk.decide(desk.issue("10.00")), 404, "غير موجود")
    assert [len(desk.listed(user)) for user in
            (desk.manager, desk.employee, desk.colleague, desk.other)] == [1, 1, 0, 0]
    assert desk.listed(desk.manager, before_id=transfer["transaction_id"]) == []

    # With SQL alone, past the API.
    def run(user, sql):
        with desk.Session() as db:
            act_as(db, user.user_id)
            db.execute(text(sql), {"t": transfer["transaction_id"]})
            db.commit()

    for user, sql in (
        (desk.employee, "SELECT finex_api_decide_transfer(:t, true, NULL)"),
        (desk.employee, "UPDATE approvals SET approval_status = 'approved'"
                        " WHERE transaction_id = :t"),
        (desk.employee, "DELETE FROM approvals WHERE transaction_id = :t"),
        (desk.other, "SELECT finex_api_decide_transfer(:t, true, NULL)"),
    ):
        if "finex_api" not in sql and desk.Session.kw["bind"].url.username == "postgres":
            continue    # without the restricted login
        with pytest.raises(DBAPIError):
            run(user, sql)
    assert desk.state(transfer) == ("pending", "pending", 0)
    assert len(desk.listed(desk.manager, status="pending")) == 1


def test_a_repeated_request_asks_once(desk):
    key = uuid4()
    first, again = desk.issue(key=key), desk.issue(key=key)
    assert first["transaction_id"] == again["transaction_id"]
    assert len(desk.told(first)) == 1 and len(desk.listed(desk.manager)) == 1


def test_only_one_of_two_decisions_counts(desk):
    transfer = desk.issue()
    barrier = Barrier(2)

    # Without the HTTP helper, which shares one signed-in user.
    def decide(approve):
        barrier.wait(timeout=10)
        with desk.Session() as db:
            try:
                return transfer_service.decide_transfer(
                    db, actor=desk.manager, transaction_id=transfer["transaction_id"],
                    approve=approve, reason="قرار المدير")["approval_status"]
            except DBAPIError as error:
                return error.orig.diag.message_primary

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(decide, (True, False)))
    assert results.count("already_decided") == 1, results
    assert len(desk.told(transfer)) == 2


def test_the_migration_down_and_up(desk, engine, app_engine):  # noqa: F811
    """On a copy. It is refused while a request waits."""
    desk.issue()
    done = desk.issue("7000.00")
    assert desk.decide(done, "reject", "سبب الرفض").status_code == 200
    engine.dispose()
    app_engine.dispose()
    name = f"finex_approvals_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def owner(sql, **params):
        with copy.begin() as conn:
            result = conn.execute(text(sql), params)
            return [tuple(row) for row in result] if result.returns_rows else None

    functions = """SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                   FROM pg_proc p WHERE prokind = 'f' AND pronamespace IN (
                       'public'::regnamespace, 'finex_private'::regnamespace) ORDER BY 1"""
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        _alembic(url, "downgrade", PREVIOUS, fails="Decide the pending transfers")
        owner("""UPDATE approvals SET approval_status = 'approved', reviewed_by = requested_by,
                     reviewed_at = now() WHERE approval_status = 'pending'""")
        now = owner(functions)
        _alembic(url, "downgrade", PREVIOUS)
        assert owner("SELECT count(*) FROM notifications WHERE action_type = 'transfer'"
                     ) == [(0,)]
        assert not [f for f in owner(functions) if "transfer_approval" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert owner(functions) == now
        assert owner("SELECT count(*) FROM notifications WHERE action_type = 'transfer'"
                     ) == [(0,)]
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


def test_the_count_of_today_is_of_the_day(desk):
    def today(user):
        response = desk.api.get("/transfers/today", user)
        assert response.status_code == 200, response.text
        return response.json()

    def move(transfer, moment):
        desk.execute(f"UPDATE transactions SET created_at = {moment} WHERE transaction_id = :t",
                     t=transfer["transaction_id"])

    midnight = """(date_trunc('day', now() AT TIME ZONE 'Asia/Hebron')
                   AT TIME ZONE 'Asia/Hebron')"""
    assert today(desk.employee) == {"issued": 0}
    first, second, large = desk.issue("10.00"), desk.issue("20.00"), desk.issue("5000.00")
    desk.issue("30.00", user=desk.colleague)
    desk.issue("40.00", user=desk.manager)
    # An employee: the own ones. A manager: the whole branch, and no other.
    assert [today(user)["issued"] for user in (
        desk.employee, desk.colleague, desk.manager, desk.other)] == [3, 1, 5, 0]
    assert desk.decide(large, "reject", "مبلغ خطأ").status_code == 200
    assert today(desk.employee) == {"issued": 2}
    move(first, midnight)
    assert today(desk.employee) == {"issued": 2}
    move(second, f"{midnight} - interval '1 second'")
    assert today(desk.employee) == {"issued": 1}
    assert today(desk.manager) == {"issued": 3}
