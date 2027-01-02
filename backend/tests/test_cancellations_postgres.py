"""PostgreSQL tests of migration e6c4a9d1b735: cancelling a transfer that was not paid out and
taking back an exchange, over HTTP and with SQL as the login of the API."""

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
from tests.test_exchanges_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_vouchers_postgres import till  # noqa: F401

D = Decimal
REVISION, PREVIOUS = "e6c4a9d1b735", "d3f9b7e5a128"
WHY = "طلب الزبون الإلغاء"


@pytest.fixture
def counter(till, engine):  # noqa: F811
    """[till]: cashboxes with 100000 of each currency, without entries behind them."""
    till.colleague = till.user(till.add_employee(till.manager.branch_id))

    def issue(amount="100.00", code="USD", user=None, collect=True):
        user = user or till.employee
        response = till.api("/transfers", {**till.payload, "amount": amount,
                                           "currency_id": till.currencies[code]}, user, uuid4())
        assert response.status_code == 201, response.text
        number = response.json()["transaction_id"]
        if collect:
            done = till.api(f"/transfers/{number}/collect",
                            {"cashbox_id": till.boxes(user.user_id)[code]}, user, uuid4())
            assert done.status_code == 200, done.text
        return number

    def cancel(number, user=None, reason=WHY, kind="transfers"):
        return till.api(f"/{kind}/{number}/cancellation", {"reason": reason},
                        user or till.manager, None)

    def seen(number, user):
        (row,) = till.api.get("/transfers", user, transaction_id=number).json()
        return row

    def exchange(number, user):
        return next(e for e in till.api.get("/exchanges", user).json()
                    if e["transaction_id"] == number)

    def told(number):
        return till.rows("""SELECT user_id, title, message, action_type FROM notifications
                            WHERE notification_type = 'operation_cancelled' AND action_id = :t
                            ORDER BY user_id""", t=number)

    def books():
        """Of the branch: every account in every currency, in it and in USD."""
        return {row[:2]: row[2:] for row in till.rows(
            """SELECT a.account_code, c.currency_code, sum(l.debit - l.credit),
                      sum(l.debit_usd - l.credit_usd)
               FROM journal_entry_lines l JOIN journal_entries j USING (entry_id)
               JOIN accounts a USING (account_id) JOIN currencies c USING (currency_id)
               WHERE j.branch_id = :b AND j.entry_status = 'posted' GROUP BY 1, 2
               HAVING sum(l.debit - l.credit) <> 0 OR sum(l.debit_usd - l.credit_usd) <> 0""",
            b=till.manager.branch_id)}

    def pay(number):
        return till.api(f"/transfers/{number}/payout", {"cashbox_id": till.receiver.cashbox_id},
                        till.other, uuid4())

    till.issue, till.cancel, till.seen, till.exchange = issue, cancel, seen, exchange
    till.told, till.books, till.payout = told, books, pay
    yield till
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == 0
    # Other tests take copies of this database back, which is refused with such rows.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM transaction_cancellations"))


def test_an_uncollected_transfer_is_closed_without_moving_money(counter):
    before = counter.money()
    number = counter.issue(collect=False)
    assert counter.seen(number, counter.employee)["can_cancel"] is True
    assert counter.seen(number, counter.colleague)["can_cancel"] is False
    counter.refused(counter.cancel(number, counter.colleague), 403, "من أصدرها")
    done = counter.cancel(number, counter.employee, f"  {WHY} ")
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["transaction_status"], body["payout_status"], body["cancel_reason"],
            body["can_cancel"]) == ("cancelled", "cancelled", WHY, False)
    assert counter.money() == before and counter.told(number) == []
    late = counter.api(f"/transfers/{number}/collect",
                       {"cashbox_id": counter.boxes(counter.employee.user_id)["USD"]},
                       counter.employee, uuid4())
    assert late.status_code == 400 and counter.money() == before


def test_a_manager_closes_the_transfer_of_an_employee(counter):
    number = counter.issue(collect=False)
    assert counter.cancel(number).status_code == 200
    (notice,) = counter.told(number)
    assert notice == (counter.employee.user_id, "أُلغيت حوالة",
                      "ألغى مدير الفرع حوالة بمبلغ 100.00 USD قبل تحصيلها.", "transfer_alert")


@pytest.mark.parametrize("code", ["USD", "ILS"])
def test_a_collected_transfer_returns_the_amount_and_the_fee(counter, code):
    cash, books = counter.balances(counter.employee.user_id), counter.books()
    number = counter.issue("1000.00", code)
    assert counter.balances(counter.employee.user_id)[code] == cash[code] + D("1002.50")
    assert counter.seen(number, counter.employee)["can_cancel"] is False
    assert counter.seen(number, counter.manager)["can_cancel"] is True
    counter.refused(counter.cancel(number, counter.employee), 403, "مدير الفرع")

    first, again = counter.cancel(number), counter.cancel(number)
    assert (first.status_code, again.status_code) == (200, 200), first.text
    assert first.json() == again.json()
    counter.refused(counter.cancel(number, reason="سبب آخر"), 409, "من قبل")
    assert counter.balances(counter.employee.user_id) == cash and counter.books() == books

    (notice,) = counter.told(number)
    assert notice[0] == counter.employee.user_id
    assert notice[2] == (f"ألغى مدير الفرع حوالة بمبلغ 1,000.00 {code}. خرج من صندوقك "
                         f"1,002.50 {code} مع العمولة، ويُعاد المبلغ إلى المرسل.")
    # Both vouchers stay, for the manager and for the owner of the cashbox.
    for user in (counter.manager, counter.employee):
        (undo,) = counter.vouchers(user, kind="transfer_cancel")
        assert undo["movements"] == [
            {"is_deposit": False, "amount": "1002.50", "currency_code": code}]
        assert (undo["description"], undo["transfer_reference"]) == (
            WHY, first.json()["transfer_reference"])
        (voided,) = counter.vouchers(user, entry_id=undo["voids_entry_id"])
        assert (voided["kind"], voided["void_reason"]) == ("transfer_collect", WHY)
    archive = counter.api.get("/api/cash-archive", counter.manager)
    assert archive.status_code == 200, archive.text
    assert archive.json()["movements"][0]["kind"] == "transfer_cancel"


def test_a_cancelled_transfer_is_not_paid_out(counter):
    number = counter.issue()
    reference = counter.seen(number, counter.manager)["transfer_reference"]
    assert counter.cancel(number).status_code == 200
    paying = counter.balances(counter.other.user_id)
    assert counter.payout(number).status_code == 400
    assert counter.balances(counter.other.user_id) == paying
    # The receiving branch sees that it is cancelled, but not why.
    found = counter.api.get(f"/transfers/reference/{reference}", counter.other).json()
    assert (found["transaction_status"], found["cancel_reason"], found["can_cancel"]) == (
        "cancelled", None, False)


def test_a_paid_transfer_stays(counter):
    number = counter.issue()
    assert counter.payout(number).status_code == 200
    books = counter.books()
    counter.refused(counter.cancel(number), 409, "صُرفت الحوالة")
    assert counter.seen(number, counter.manager)["can_cancel"] is False
    assert counter.books() == books


def test_open_requests_to_pay_it_elsewhere_end(counter):
    branch = counter.execute("""INSERT INTO branches (branch_name, location, phone)
                                VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex)
    third = counter.user(counter.add_employee(branch))
    number = counter.issue()
    with counter.Session() as db:
        act_as(db, third.user_id)
        db.execute(text("SELECT finex_api_request_payout_authorization(:r, 'المستفيد هنا')"),
                   {"r": counter.seen(number, counter.manager)["transfer_reference"]})
        db.commit()
    assert counter.cancel(number).status_code == 200
    assert counter.rows("SELECT status FROM payout_authorizations WHERE transaction_id = :t",
                        t=number) == [("invalid",)]


def test_a_transfer_that_waits_for_the_manager(counter):
    first, second = (counter.issue("6000.00", collect=False) for _ in range(2))
    assert counter.seen(first, counter.manager)["can_cancel"] is False
    counter.refused(counter.cancel(first), 409, "ارفضها")
    done = counter.cancel(first, counter.employee)
    assert done.status_code == 200, done.text
    # The request is closed, and nobody is told that a manager rejected it.
    assert counter.rows("""SELECT approval_status, reviewed_by FROM approvals
                           WHERE transaction_id = :t""", t=first) == [
        ("rejected", counter.employee.user_id)]
    decisions = """SELECT count(*) FROM notifications
                   WHERE notification_type = 'transfer_decision' AND action_id = :t"""
    assert counter.scalar(decisions, t=first) == 0
    decide = {"decision": "reject", "reason": "سبب الرفض"}
    counter.refused(counter.api(f"/transfers/{first}/decision", decide, counter.manager, None),
                    409, "مسبقاً")
    # A rejection by the manager is still told, and is not a cancellation.
    assert counter.api(f"/transfers/{second}/decision", decide, counter.manager,
                       None).status_code == 200
    assert counter.scalar(decisions, t=second) == 1
    counter.refused(counter.cancel(second), 409, "حالتها")


def test_what_left_the_cashbox_cannot_be_returned(counter):
    number = counter.issue()
    box = counter.boxes(counter.employee.user_id)["USD"]
    left = counter.scalar("SELECT balance FROM cashboxes WHERE cashbox_id = :b", b=box)
    counter.execute("UPDATE cashboxes SET balance = 102.49 WHERE cashbox_id = :b", b=box)
    before = counter.money()
    counter.refused(counter.cancel(number), 409, "إخراج 102.50 USD من الصندوق، ورصيده الآن 102.49")
    assert counter.money() == before
    assert counter.seen(number, counter.manager)["transaction_status"] == "approved"
    counter.execute("UPDATE cashboxes SET balance = :l WHERE cashbox_id = :b", l=left, b=box)
    counter.execute("UPDATE cashboxes SET is_active = false WHERE cashbox_id = :b", b=box)
    counter.refused(counter.cancel(number), 409, "لم يعد نشطاً")
    counter.execute("UPDATE cashboxes SET is_active = true WHERE cashbox_id = :b", b=box)
    assert counter.cancel(number).status_code == 200


def test_a_closed_cashbox_returns_nothing(counter):
    number = counter.issue()
    traded = counter.trade().json()["transaction_id"]
    shift = counter.api.get("/cashboxes/shift", counter.employee).json()
    closed = counter.api("/cashboxes/closings", {"counts": [
        {"currency_id": c["currency_id"], "expected": c["expected"], "counted": c["expected"]}
        for c in shift["currencies"]]}, counter.employee, None)
    assert closed.status_code == 201, closed.text
    before = counter.money()
    counter.refused(counter.cancel(number), 409, "الصندوق مغلق")
    counter.refused(counter.cancel(traded, kind="exchanges"), 409, "الصندوق مغلق")
    assert counter.money() == before


@pytest.mark.parametrize("operation, rate", [("buy", "3.60"), ("sell", "3.70")])
def test_an_exchange_is_taken_back_at_its_own_rates(counter, operation, rate):
    cash, books = counter.balances(counter.employee.user_id), counter.books()
    number = counter.trade(operation, rate=rate).json()["transaction_id"]
    assert counter.balances(counter.employee.user_id) != cash
    # The rates of now do not matter.
    counter.rate("USD", "ILS", "3.00", "3.10")
    counter.execute("""INSERT INTO accounting_valuation_rates
                           (branch_id, currency_id, usd_per_unit, approval_source, created_by)
                       VALUES (:b, :c, 0.31, 'later', :u)""", b=counter.manager.branch_id,
                    c=counter.currencies["ILS"], u=counter.manager.user_id)
    assert counter.exchange(number, counter.manager)["can_cancel"] is True
    assert counter.exchange(number, counter.employee)["can_cancel"] is False
    assert counter.cancel(number, counter.employee, kind="exchanges").status_code == 403
    done = counter.cancel(number, kind="exchanges")
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["cancel_reason"], done.json()["can_cancel"]) == (
        "cancelled", WHY, False)
    assert counter.cancel(number, kind="exchanges").json() == done.json()
    assert counter.balances(counter.employee.user_id) == cash
    # Profit, loss and cash are as before, in every currency and in USD.
    assert counter.books() == books

    (notice,) = counter.told(number)
    paid, received = (("360.00 ILS", "100.00 USD") if operation == "buy"
                      else ("100.00 USD", "370.00 ILS"))
    assert notice == (counter.employee.user_id, "أُلغيت عملية صرافة",
                      f"ألغى مدير الفرع عملية صرافة: عاد إلى صندوقك {paid}، وخرج منه {received}.",
                      "exchange")
    (undo,) = counter.vouchers(counter.employee, kind="exchange_cancel")
    assert len(undo["movements"]) == 2
    assert counter.exchange(number, counter.employee)["cancel_reason"] == WHY


def test_an_exchange_is_cancelled_on_its_own_day_only(counter, engine):  # noqa: F811
    number = counter.trade().json()["transaction_id"]
    # A posted entry is final, also for this test.
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("""UPDATE journal_entries SET entry_date =
                                 date_trunc('day', now() AT TIME ZONE 'Asia/Hebron')
                                 AT TIME ZONE 'Asia/Hebron' - interval '1 second'
                             WHERE transaction_id = :t"""), {"t": number})
        conn.execute(text("""UPDATE transactions SET created_at = (
                                 SELECT entry_date FROM journal_entries j
                                 WHERE j.transaction_id = :t)
                             WHERE transaction_id = :t"""), {"t": number})
    before = counter.money()
    assert counter.exchange(number, counter.manager)["can_cancel"] is False
    counter.refused(counter.cancel(number, kind="exchanges"), 409, "في يوم تنفيذها فقط")
    assert counter.money() == before


def test_an_exchange_that_was_not_completed(counter):
    number = counter.trade(amount="6000", customer_id=counter.customer_id
                           ).json()["transaction_id"]
    counter.refused(counter.cancel(number, kind="exchanges"), 409, "لم تُنفّذ")
    assert counter.decide(counter.employee, number, "cancel").status_code == 200
    counter.refused(counter.cancel(number, kind="exchanges"), 409, "من قبل")


def test_the_activity_of_the_employee_leaves_it_out(counter):
    def done():
        rows = counter.api.get("/transfers/today", counter.employee).json()["issued"]
        return rows

    before = done()
    number = counter.issue()
    assert done() == before + 1
    assert counter.cancel(number).status_code == 200
    assert done() == before


def test_who_may(counter):
    number, traded = counter.issue(), counter.trade().json()["transaction_id"]
    before = counter.money()
    for kind, item in (("transfers", number), ("exchanges", traded)):
        counter.refused(counter.cancel(item, counter.other, kind=kind), 404, "غير موجودة")
        counter.refused(counter.cancel(2**31 - 1, kind=kind), 404, "غير موجودة")
        assert counter.cancel(item, reason=" لا ", kind=kind).status_code == 422
    # One is not the other.
    counter.refused(counter.cancel(traded), 404, "غير موجودة")
    counter.refused(counter.cancel(number, kind="exchanges"), 404, "غير موجودة")
    with counter.Session() as db:
        for name in ("transfer", "exchange"):
            for actor, claimed in ((None, counter.manager), (counter.employee, counter.manager)):
                if actor:
                    act_as(db, actor.user_id)
                with pytest.raises(DBAPIError) as error:
                    db.execute(text(f"SELECT finex_api_cancel_{name}(:u, :t, 'reason')"),
                               {"u": claimed.user_id, "t": number})
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        if counter.Session.kw["bind"].url.username != "postgres":
            for forbidden in (
                "DELETE FROM transaction_cancellations",
                "INSERT INTO transaction_cancellations (transaction_id, cancelled_by, reason)"
                f" VALUES ({number}, {counter.manager.user_id}, 'reason')",
                f"SELECT finex_private.reverse_transaction_entry({number}, 1, 1, 'reason')"):
                with pytest.raises(DBAPIError, match="permission denied"):
                    db.execute(text(forbidden))
                db.rollback()
    assert counter.money() == before


def test_a_manager_takes_from_an_employee_for_a_cancellation_only(counter):
    box = counter.boxes(counter.employee.user_id)["USD"]
    with pytest.raises(DBAPIError, match="does not belong to the employee"):
        counter.execute("""SELECT record_cashbox_movement(
            :b, :m, 'withdrawal', 5, NULL, gen_random_uuid(), 'x')""",
                        b=box, m=counter.manager.user_id)


def test_a_transfer_is_either_paid_or_cancelled(counter):
    """Without the HTTP helper, which shares one signed-in user."""
    for _ in range(4):
        cash = counter.balances(counter.employee.user_id)["USD"]
        number = counter.issue()
        barrier = Barrier(3)

        def cancel():
            barrier.wait(timeout=10)
            with counter.Session() as db:
                try:
                    transfer_service.cancel_transfer(
                        db, actor_id=counter.manager.user_id, transaction_id=number, reason=WHY)
                    return "cancelled"
                except DBAPIError:
                    return "refused"

        def pay():
            barrier.wait(timeout=10)
            with counter.Session() as db:
                try:
                    transfer_service.payout_transfer(
                        db, number, counter.receiver.cashbox_id, counter.other.user_id, uuid4())
                    return "paid"
                except DBAPIError:
                    return "refused"

        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(job) for job in (cancel, pay, cancel)]
            results = {job.result() for job in jobs}
        assert results in ({"cancelled", "refused"}, {"paid", "refused"})
        assert counter.rows("""SELECT transaction_status, payout_status FROM transactions
                               JOIN transfer_details USING (transaction_id)
                               WHERE transaction_id = :t""", t=number) == [
            ("cancelled", "cancelled") if "cancelled" in results else ("completed", "paid")]
        kept = 0 if "cancelled" in results else D("102.50")
        assert counter.balances(counter.employee.user_id)["USD"] == cash + kept


def test_the_migration_down_and_up(counter, engine, app_engine):  # noqa: F811
    assert counter.cancel(counter.issue()).status_code == 200
    engine.dispose()
    app_engine.dispose()
    name = f"finex_cancel_test_{uuid4().hex[:8]}"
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
        _alembic(url, "downgrade", PREVIOUS, fails="there are cancelled transactions")
        with copy.begin() as conn:
            conn.execute(text("DELETE FROM transaction_cancellations"))
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "transaction_cancellations" in f[1]]
        # The app still reads transfers and exchanges, as before this migration.
        with copy.connect() as conn:
            from sqlalchemy.orm import Session

            from app.services import exchange_service
            with Session(conn) as db:
                assert transfer_service.has_cancellations(db) is False
                assert "can_cancel" not in exchange_service._view(db)
                db.execute(text("SET LOCAL ROLE postgres"))
                rows = transfer_service.list_branch_transfers(
                    db, counter.manager.branch_id, counter.manager.user_id)
                assert rows and "can_cancel" not in rows[0]
        _alembic(url, "upgrade", REVISION)
        assert functions() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
