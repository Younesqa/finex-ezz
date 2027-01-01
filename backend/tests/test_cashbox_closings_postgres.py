"""PostgreSQL tests of closing a cashbox (migration f3b6d8a1c470), over HTTP and with SQL as
the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from app.core.db_errors import CASHBOX_CLOSED
from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import deposit, issue, rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_vault_postgres import made, refused

REVISION, PREVIOUS = "f3b6d8a1c470", "e1a7c4d9b352"
SHIFT, CLOSINGS = "/cashboxes/shift", "/cashboxes/closings"


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)
    env.branch = env.manager.branch_id

    def shift(user=None):
        return made(api.get(SHIFT, user or env.employee), 200)

    def put(amount, code="USD", user=None):
        box = env.boxes((user or env.employee).user_id)[code]
        return deposit(api, env.manager, box, amount)

    def close(user=None, notes=None, shown=None, **counted):
        """Counts what the cashbox should hold, apart from [counted]."""
        rows = (shown or shift(user))["currencies"]
        return api(CLOSINGS, {"notes": notes, "counts": [
            {"currency_id": r["currency_id"], "expected": r["expected"],
             "counted": counted.get(r["currency_code"], r["expected"])} for r in rows
        ]}, user or env.employee, None)

    def act(closing, action, body=None, user=None):
        return api(f"{CLOSINGS}/{closing['closing_id']}/{action}", body or {},
                   user or env.employee, None)

    def decide(closing, decision="approve", reason=None, user=None):
        return act(closing, "decision", {"decision": decision, "reason": reason},
                   user or env.manager)

    def told(closing):
        return env.rows(
            """SELECT user_id, notification_type, message, for_managers FROM notifications
               WHERE action_type = 'cashbox_closing' AND action_id = :c
               ORDER BY notification_id""", c=closing["closing_id"])

    def own(code="USD", user=None):
        return env.balances((user or env.employee).user_id)[code]

    env.shift, env.put, env.close, env.act, env.decide = shift, put, close, act, decide
    env.told, env.own, env.api = told, own, api
    yield env
    # Other tests take copies of this database back to earlier versions.
    env.execute("""UPDATE cashbox_closings SET status = 'cancelled', decided_by = user_id,
                       decided_at = now() WHERE status = 'pending'""")
    env.execute("""UPDATE vault_requests SET status = 'cancelled', decided_by = user_id,
                       decided_at = now() WHERE status = 'pending'""")


def row(view, code="USD"):
    return next(c for c in view["currencies"] if c["currency_code"] == code)


def test_cash_that_agrees_closes_at_once(desk):
    made(desk.put("100.00"), 200)
    now = desk.shift()
    assert (now["status"], now["opened_at"], now["closing"]) == ("open", None, None)
    assert len(now["currencies"]) == 4
    closing = made(desk.close())
    assert (closing["status"], closing["journal_entry_id"]) == ("closed", None)
    usd = row(closing)
    assert [usd[k] for k in ("opening_balance", "total_in", "total_out", "expected", "counted",
                             "difference")] == ["0.00", "100.00", "0.00", "100.00", "100.00",
                                                "0.00"]
    assert desk.told(closing) == [] and desk.own() == 100
    assert desk.shift()["closing"] == closing
    refused(desk.close(), 409, "مغلق")
    refused(desk.put("1.00"), 409, CASHBOX_CLOSED)

    opened = made(desk.act(closing, "reopen"), 200)
    assert opened["status"] == "open" and opened["opened_at"]
    assert made(desk.act(closing, "reopen"), 200) == opened
    made(desk.put("25.00"), 200)
    usd = row(desk.shift())    # the next shift begins with what was left
    assert [usd[k] for k in ("opening_balance", "total_in", "expected")
            ] == ["100.00", "25.00", "125.00"]


def test_a_difference_waits_for_the_manager(desk):
    made(desk.put("100.00"), 200)
    made(desk.put("400.00", "ILS"), 200)
    refused(desk.close(USD="95.00"), 400, "سبب العجز")
    closing = made(desk.close(USD="95.00", ILS="410.00", notes="خطأ في الصرف"))
    assert (closing["status"], closing["journal_entry_id"]) == ("pending", None)
    assert (row(closing)["difference"], row(closing, "ILS")["difference"]) == ("-5.00", "10.00")
    (told,) = desk.told(closing)
    assert told[:2] == (desk.manager.user_id, "closing_request") and told[3] is True
    assert "عجز 5.00 USD" in told[2] and "زيادة 10.00 ILS" in told[2]
    assert desk.own() == 100
    refused(desk.put("1.00"), 409, CASHBOX_CLOSED)
    refused(desk.act(closing, "reopen"), 409)

    done = made(desk.decide(closing), 200)
    assert done["status"] == "closed" and done["decided_by_name"]
    assert desk.own() == 95 and desk.own("ILS") == 410
    assert desk.told(closing)[1][:2] == (desk.employee.user_id, "closing_decision")
    refused(desk.decide(closing), 409, "مسبقاً")
    lines = desk.rows("""SELECT account_code, currency_id, debit, credit, debit_usd, credit_usd,
                                entry_status
                         FROM journal_entry_lines JOIN accounts USING (account_id)
                         JOIN journal_entries USING (entry_id)
                         WHERE entry_id = :e""", e=done["journal_entry_id"])
    usd, ils = desk.currencies["USD"], desk.currencies["ILS"]
    assert set(lines) == {
        ("5800", usd, 5, 0, 5, 0, "posted"), ("1100", usd, 0, 5, 0, 5, "posted"),
        ("1100", ils, 10, 0, Decimal("2.7"), 0, "posted"),
        ("4300", ils, 0, 10, 0, Decimal("2.7"), "posted"),
    }
    for user in (desk.manager, desk.employee):
        (voucher,) = made(desk.api.get("/api/vouchers", user, kind="closing_difference"), 200)
        assert voucher["entry_id"] == done["journal_entry_id"]
        assert "خطأ في الصرف" in voucher["description"]
    # The differences belong to the closed shift.
    usd = row(made(desk.act(closing, "reopen"), 200))
    assert [usd[k] for k in ("opening_balance", "total_in", "total_out", "expected")
            ] == ["95.00", "0.00", "0.00", "95.00"]


def test_rejected_or_cancelled_is_open_again(desk):
    made(desk.put("100.00"), 200)
    first = made(desk.close(USD="90.00", notes="ناقص نقد"))
    refused(desk.decide(first, "reject"), 400, "السبب مطلوب")
    gone = made(desk.decide(first, "reject", "أعد العد من فضلك"), 200)
    assert (gone["status"], gone["journal_entry_id"]) == ("rejected", None)
    assert desk.shift()["status"] == "open" and desk.own() == 100
    made(desk.put("1.00"), 200)
    second = made(desk.close(USD="90.00", notes="ناقص نقد"))
    assert made(desk.act(second, "cancel"), 200)["status"] == "cancelled"
    refused(desk.decide(second), 409)
    assert desk.own() == 101
    assert row(made(desk.close()))["total_in"] == "101.00"


def test_a_manager_closes_the_own_cashbox(desk):
    before = desk.own(user=desk.manager)
    closing = made(desk.close(desk.manager, notes="زيادة بسيطة", USD=str(before + 3)))
    assert closing["status"] == "closed" and closing["journal_entry_id"]
    assert desk.own(user=desk.manager) == before + 3 and desk.told(closing) == []
    made(desk.act(closing, "reopen", user=desk.manager), 200)


def test_nothing_moves_through_a_closed_cashbox(desk):
    made(desk.put("500.00"), 200)
    usd, ils = desk.currencies["USD"], desk.currencies["ILS"]
    transfer = issue(desk, desk.api, desk.employee)
    request = made(desk.api("/cashboxes/vault/requests", {
        "direction": "to_vault", "amount": "10.00", "currency_id": usd}, desk.employee, uuid4()))
    refused(desk.close(), 409, "طلب خزنة")
    made(desk.api(f"/cashboxes/vault/requests/{request['request_id']}/cancel", {},
                  desk.employee, None), 200)
    made(desk.close())
    asked = made(desk.api("/cashboxes/vault/requests", {
        "direction": "to_vault", "amount": "10.00", "currency_id": usd}, desk.employee, uuid4()))
    box = desk.boxes(desk.employee.user_id)["USD"]
    for answer in (
        desk.api(f"/transfers/{transfer['transaction_id']}/collect", {"cashbox_id": box},
                 desk.employee, uuid4()),
        desk.api("/api/expenses", {"category_code": "rent", "amount": "1.00",
                                   "currency_id": usd}, desk.employee, uuid4()),
        desk.api(f"/cashboxes/vault/requests/{asked['request_id']}/decision",
                 {"decision": "approve"}, desk.manager, None),
    ):
        refused(answer, 409, CASHBOX_CLOSED)
    assert desk.own() == 500 and ils
    # The colleague at the next desk goes on.
    made(desk.put("1.00", user=desk.manager), 200)


def test_who_sees_and_does_what(desk):
    made(desk.put("100.00"), 200)
    closing = made(desk.close(USD="99.00", notes="ناقص دولار"))
    colleague = desk.user(desk.add_employee(desk.branch))
    for user in (colleague, desk.manager, desk.other):
        refused(desk.act(closing, "cancel", user=user), 404)
        refused(desk.act(closing, "reopen", user=user), 404)
    refused(desk.decide(closing, user=desk.employee), 403)
    refused(desk.decide(closing, user=desk.other), 404)
    for user, count in ((desk.employee, 1), (desk.manager, 1), (colleague, 0), (desk.other, 0)):
        assert len(made(desk.api.get(CLOSINGS, user), 200)) == count
    assert made(desk.api.get(CLOSINGS, desk.manager, status="closed"), 200) == []


def test_wrong_counts(desk):
    made(desk.put("100.00"), 200)
    shown = desk.shift()
    made(desk.put("1.00"), 200)
    refused(desk.close(shown=shown), 409, "تغيّر رصيد")
    shown = desk.shift()
    for rows in (shown["currencies"][1:], shown["currencies"] + shown["currencies"][:1]):
        refused(desk.close(shown={"currencies": rows}), 400, "لكل عملة")
    for bad in ("-1", "1.001", "NaN", "Infinity", ""):
        assert desk.close(USD=bad).status_code == 422
    assert desk.shift()["status"] == "open"


def test_sql_alone_gets_no_further(desk):
    made(desk.put("100.00"), 200)
    closing = made(desk.close(USD="99.00", notes="ناقص دولار"))
    number = {"c": closing["closing_id"]}
    decide = "SELECT finex_api_decide_cashbox_closing(:c, true, NULL)"
    close = "SELECT finex_api_close_cashbox(CAST(:j AS jsonb), NULL)"
    for user, sql, values in (
        (desk.employee, decide, number), (desk.other, decide, number), (None, decide, number),
        (desk.manager, "SELECT finex_api_decide_cashbox_closing(:c, NULL, NULL)", number),
        (None, "SELECT * FROM finex_api_cashbox_shift()", {}),
        (None, "SELECT * FROM finex_api_list_cashbox_closings(NULL, NULL, NULL, 9)", {}),
        (None, close, {"j": "[]"}), (desk.manager, close, {"j": "[]"}),
        (desk.manager, close, {"j": "{}"}), (desk.manager, close, {"j": None}),
    ):
        with desk.Session() as db, pytest.raises(DBAPIError) as error:
            if user:
                act_as(db, user.user_id)
            db.execute(text(sql), values).all()
        assert error.value.orig.sqlstate in ("42501", "FX400", "FX404"), (sql, values)
    with desk.Session() as db:
        if db.get_bind().url.username != "postgres":
            for sql in ("SELECT * FROM cashbox_closings", "DELETE FROM cashbox_closing_lines",
                        "SELECT finex_private.finish_cashbox_closing(1, 1, NULL)"):
                with pytest.raises(DBAPIError, match="permission denied"):
                    db.execute(text(sql))
                db.rollback()
    assert desk.own() == 100


def test_simultaneous_closings_and_movements(desk):
    made(desk.put("100.00"), 200)
    shown = desk.shift()
    barrier = Barrier(8)

    def run(number):
        barrier.wait()
        return (desk.close(shown=shown) if number % 2 else desk.put("1.00")).status_code
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(run, range(8)))
    assert set(codes) <= {200, 201, 409} and codes.count(201) <= 1
    now = desk.shift()
    # Whatever came first: what was closed is what is there.
    assert desk.own() == 100 + codes.count(200)
    if now["closing"]:
        assert codes.count(201) == 1 and row(now["closing"])["expected"] == f"{desk.own()}"

    made(desk.put("0.01"), 200) if not now["closing"] else None
    if now["closing"]:
        made(desk.act(now["closing"], "reopen"), 200)
    closing = made(desk.close(USD="1.00", notes="ناقص كثيراً"))
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda _: desk.decide(closing).status_code, range(4)))
    assert codes == [200, 409, 409, 409] and desk.own() == 1


def test_the_migration_down_and_up(desk, engine, app_engine):  # noqa: F811
    made(desk.put("100.00"), 200)
    done = made(desk.close(USD="99.00", notes="ناقص دولار"))
    made(desk.decide(done), 200)
    made(desk.act(done, "reopen"), 200)
    made(desk.close(USD="98.00", notes="ناقص دولار"))
    engine.dispose()
    app_engine.dispose()
    name = f"finex_closing_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def read(sql):
        with copy.connect() as conn:
            return [tuple(r) for r in conn.execute(text(sql))]

    def functions():
        return read("""SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                       FROM pg_proc p WHERE prokind = 'f' AND pronamespace IN (
                           'public'::regnamespace, 'finex_private'::regnamespace) ORDER BY 1""")

    money = "SELECT cashbox_id, balance FROM cashboxes ORDER BY 1"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        now, balances = functions(), read(money)
        _alembic(url, "downgrade", PREVIOUS, fails="Decide the pending cashbox closings")
        with copy.begin() as conn:
            conn.execute(text("""UPDATE cashbox_closings SET status = 'cancelled',
                                     decided_by = user_id, decided_at = now()
                                 WHERE status = 'pending'"""))
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "cashbox_closing" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert functions() == now and read(money) == balances
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
