"""PostgreSQL tests of migrations d2a7f4c8e159 and f8c4d1a9e362: an employee or a manager moves an amount from the account of a
customer to that of another one, over HTTP and with SQL as the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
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
URL = "/api/customer-transfers"
IN, OUT = "customer_deposit", "customer_withdrawal"
LEND = "credit_advance"
REVISION, PREVIOUS = "d2a7f4c8e159", "b9f2c7e5a314"


def forget(conn):
    """The downgrade refuses while there are such entries, and other tests downgrade copies
    of this database."""
    conn.execute(text("DELETE FROM customer_transfers"))
    conn.execute(text("DELETE FROM customer_ledger_entries WHERE transfer_entry_id IS NOT NULL"))
    conn.execute(text("""
        UPDATE customer_currency_balances b SET balance = (
            SELECT coalesce(sum(l.delta), 0) FROM customer_ledger_entries l
            WHERE l.customer_id = b.customer_id AND l.currency_id = b.currency_id)"""))


@pytest.fixture
def books(till, engine):  # noqa: F811
    """[till] with the customers a and b; every test ends with books that agree."""
    till.a, till.b = till.customer_id, till.customer(till.employee.branch_id)

    def cash(customer, purpose, amount, code="USD"):
        response = till.api("/api/customer-vouchers", {
            "customer_id": customer, "purpose": purpose, "amount": amount,
            "currency_id": till.currencies[code]}, till.manager, uuid4())
        assert response.status_code == 201, response.text

    def move(amount="100.00", user=None, key=None, code="USD", **changes):
        return till.api(URL, {
            "from_customer_id": till.a, "to_customer_id": till.b, "amount": amount,
            "currency_id": till.currencies[code], **changes},
            user or till.manager, key or uuid4())

    def void(entry, reason="زبون خطأ", user=None):
        return till.api(f"{URL}/{entry}/void", {"reason": reason}, user or till.manager, None)

    def account(customer, user=None):
        return till.api.get(f"/api/customer-accounts/{customer}", user or till.manager).json()

    def held(code="USD"):
        return tuple(
            {x["currency_code"]: D(x["balance"]) for x in account(c)["balances"]}[code]
            for c in (till.a, till.b))

    def posted(entry):
        return [(line[0], line[1], line[2]) for line in till.lines(entry)]

    till.cash, till.move, till.void, till.account = cash, move, void, account
    till.held, till.posted = held, posted
    before = till.scalar("SELECT coalesce(max(entry_id), 0) FROM journal_entries")
    yield till
    assert till.rows("""
        SELECT b.customer_id FROM customer_currency_balances b
        LEFT JOIN customer_ledger_entries l USING (customer_id, currency_id)
        GROUP BY b.customer_id, b.currency_id, b.balance
        HAVING b.balance <> coalesce(sum(l.delta), 0)""") == []
    # In every currency: 2200 is what customers have, 1300 what they owe.
    assert till.rows("""
        WITH books AS (
            SELECT l.currency_id, a.account_code, sum(l.credit - l.debit) AS amount
            FROM journal_entry_lines l JOIN accounts a USING (account_id)
            WHERE a.account_code IN ('1300', '2200') AND l.entry_id > :e GROUP BY 1, 2),
        held AS (
            SELECT currency_id, CASE WHEN balance > 0 THEN '2200' ELSE '1300' END AS account_code,
                   sum(balance) AS amount
            FROM customer_currency_balances
            WHERE balance <> 0 AND customer_id IN (:a, :b) GROUP BY 1, 2)
        SELECT * FROM books FULL JOIN held USING (currency_id, account_code)
        WHERE coalesce(books.amount, 0) <> coalesce(held.amount, 0)""",
        e=before, a=till.a, b=till.b) == []
    # Every entry balances in its own currency too, not only in USD.
    assert till.rows("""
        SELECT l.entry_id FROM journal_entry_lines l JOIN customer_transfers t
          ON l.entry_id IN (t.entry_id, t.void_entry_id)
        GROUP BY l.entry_id HAVING sum(l.debit) <> sum(l.credit)
            OR sum(l.debit_usd) <> sum(l.credit_usd)""") == []
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == D(sheet["accumulated_result"]) == 0
    with engine.begin() as conn:
        forget(conn)


def test_an_amount_moves_and_no_cash_does(books):
    books.cash(books.a, IN, "500.00", "ILS")
    cash = books.money()[:2]
    response = books.move("200.50", code="ILS", description=" اتفاق ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert books.held("ILS") == (D("299.50"), D("200.50")) and books.held() == (0, 0)
    assert books.money()[:2] == cash
    assert books.lines(body["entry_id"]) == [
        ("2200", D("200.5"), D(0), D("54.135"), D(0)),
        ("2200", D(0), D("200.5"), D(0), D("54.135"))]
    assert (body["kind"], body["movements"]) == ("customer_transfer", [])
    assert body["description"] == "من زبون إلى زبون — 200.50 ILS — اتفاق"
    assert body["performed_by"] == books.scalar(
        "SELECT full_name FROM users WHERE user_id = :u", u=books.manager.user_id)
    for customer, purpose, word, left in (
            (books.a, "transfer_out", "إلى", D("299.50")), (books.b, "transfer_in", "من", D("200.50"))):
        entry = books.account(customer)["entries"][0]
        assert (entry["entry_id"], entry["purpose"], entry["is_deposit"], D(entry["amount"]),
                D(entry["balance_after"]), entry["description"]) == (
            body["entry_id"], purpose, word == "من", D("200.50"), left, f"{word} زبون — اتفاق")
        assert entry["performed_by"] == body["performed_by"]


@pytest.mark.parametrize("debt, lines, after", [
    ("40.00", [("2200", D(100), D(0)), ("1300", D(0), D(40)), ("2200", D(0), D(60))], D(60)),
    ("100.00", [("2200", D(100), D(0)), ("1300", D(0), D(100))], D(0)),
    ("130.00", [("2200", D(100), D(0)), ("1300", D(0), D(100))], D(-30))])
def test_a_debt_of_who_receives_is_settled_first(books, debt, lines, after):
    books.cash(books.a, IN, "100.00", "JOD")
    books.cash(books.b, LEND, debt, "JOD")
    entry = books.move(code="JOD").json()["entry_id"]
    assert books.posted(entry) == lines and books.held("JOD") == (0, after)
    # Voiding brings exactly that debt back.
    voided = books.void(entry)
    assert voided.status_code == 200, voided.text
    assert voided.json()["void_reason"] == "زبون خطأ"
    assert books.held("JOD") == (D(100), -D(debt))


def test_what_is_refused_changes_nothing(books):
    books.cash(books.a, IN, "100.00")
    foreign = books.customer(books.other.branch_id)
    asleep = books.customer(books.manager.branch_id, active=False)
    before = books.money()
    books.refused(books.move("100.01"), 409, "وهو 100.00 USD")
    books.refused(books.move("1.00", from_customer_id=books.b, to_customer_id=books.a), 409,
                  "وهو 0")
    books.refused(books.move(to_customer_id=books.a), 400, "مختلفين")
    for customer in (foreign, asleep, 2**31 - 1):
        books.refused(books.move(to_customer_id=customer), 404, "نشطين وفي فرعك")
        books.refused(books.move(from_customer_id=customer), 404, "نشطين وفي فرعك")
    books.refused(books.move(currency_id=2**31 - 1), 404, "العملة")
    # Another branch has other customers.
    books.refused(books.move(user=books.other), 404, "نشطين وفي فرعك")
    for changes in ({"amount": "0"}, {"amount": "-1"}, {"amount": "1.001"}, {"amount": "NaN"},
                    {"description": "x" * 501}, {"cashbox_id": 1}):
        assert books.move(**changes).status_code == 422, changes
    assert books.money() == before and books.held() == (D(100), 0)


def test_an_employee_posts_and_only_a_manager_voids(books):
    books.cash(books.a, IN, "100.00")
    cash = books.money()[:2]
    response = books.move("60.00", user=books.employee)
    assert response.status_code == 201, response.text
    entry = response.json()["entry_id"]
    assert books.held() == (D(40), D(60)) and books.money()[:2] == cash
    books.refused(books.move("40.01", user=books.employee), 409, "وهو 40.00 USD")
    # Both see it with the name of the employee.
    for user in (books.employee, books.manager):
        (listed,) = books.vouchers(user, kind="customer_transfer")
        assert listed["entry_id"] == entry
        assert listed["performed_by"] == books.employee.full_name
    assert books.void(entry, user=books.employee).status_code == 403
    assert books.void(entry).status_code == 200 and books.held() == (D(100), 0)
    (listed,) = books.vouchers(books.employee, kind="customer_transfer")
    assert listed["void_reason"] == "زبون خطأ"


def test_who_owes_cannot_give(books):
    books.cash(books.a, LEND, "50.00")
    books.refused(books.move("1.00"), 409, "وهو 0")


def test_a_key_posts_once(books):
    books.cash(books.a, IN, "300.00")
    key = uuid4()
    first, again = books.move(key=key), books.move(key=key)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json() == again.json() and books.held() == (D(200), D(100))
    for changes in ({"amount": "99.00"}, {"description": "x"}, {"code": "JOD"},
                    {"from_customer_id": books.b, "to_customer_id": books.a}):
        response = books.move(**{"key": key, **changes})
        assert response.headers.get("idempotency-status") == "conflict", response.text
    used = uuid4()
    assert books.pay(key=used, user=books.manager, category="equipment",
                     amount="1.00").status_code == 201
    assert books.move(key=used).headers["idempotency-status"] == "conflict"
    assert books.held() == (D(200), D(100))


def test_voiding(books):
    books.cash(books.a, IN, "100.00", "ILS")
    entry = books.move(code="ILS", description="اتفاق").json()["entry_id"]
    assert books.void(entry, "  لا ").status_code == 422
    assert books.void(entry, user=books.employee).status_code == 403
    assert books.void(entry, user=books.other).status_code in (403, 404)
    books.refused(books.void(2**62), 404, "غير موجود")
    # Who received it has spent a part.
    books.cash(books.b, OUT, "0.01", "ILS")
    books.refused(books.void(entry), 409, "استعمل الزبون المستلم")
    books.cash(books.b, IN, "0.01", "ILS")
    first, again = books.void(entry), books.void(entry)
    assert (first.status_code, again.status_code) == (200, 200)
    assert first.json() == again.json() and books.held("ILS") == (D(100), 0)
    books.refused(books.void(entry, "سبب آخر"), 409, "من قبل")
    (undo,) = books.vouchers(books.manager, kind="customer_transfer_void")
    assert undo["voids_entry_id"] == entry and undo["void_reason"] is None
    assert undo["description"].endswith("100.00 ILS — زبون خطأ")
    assert books.lines(undo["entry_id"]) == [
        ("2200", D(100), D(0), D(27), D(0)), ("2200", D(0), D(100), D(0), D(27))]
    for customer in (books.a, books.b):
        entries = books.account(customer)["entries"]
        assert entries[0]["purpose"] == "transfer_void"
        assert "زبون خطأ" in entries[0]["description"]


def test_voiding_settles_a_new_debt_of_who_gave(books):
    books.cash(books.a, IN, "100.00")
    entry = books.move().json()["entry_id"]
    books.cash(books.a, LEND, "30.00")
    assert books.void(entry).status_code == 200
    assert books.held() == (D(70), 0)


def test_the_list_keeps_its_rules(books):
    books.cash(books.a, IN, "100.00")
    entry = books.move().json()["entry_id"]
    assert [v["entry_id"] for v in books.vouchers(books.manager, kind="customer_transfer")] == [
        entry]
    everything = books.vouchers(books.manager)
    assert everything[0]["entry_id"] == entry and everything[1]["kind"] == "customer_voucher"
    # An employee sees the own ones only, another branch nothing.
    assert books.vouchers(books.employee) == []
    assert entry not in [v["entry_id"] for v in books.vouchers(books.other)]


def test_opposite_entries_at_the_same_time(books):
    """They neither block each other nor give more than there is."""
    books.cash(books.a, IN, "100.00")
    books.cash(books.b, IN, "100.00")
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda n: books.move("60.00", **(
            {"from_customer_id": books.b, "to_customer_id": books.a} if n % 2 else {})
        ).status_code, range(12)))
    assert set(codes) <= {201, 409} and 201 in codes
    a, b = books.held()
    assert a + b == 200 and a >= 0 and b >= 0


def test_voided_once_at_the_same_time(books):
    books.cash(books.a, IN, "100.00")
    entry = books.move().json()["entry_id"]
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: books.void(entry).status_code, range(6)))
    assert codes == [200] * 6 and books.held() == (D(100), 0)
    assert len(books.vouchers(books.manager, kind="customer_transfer_void")) == 1


def test_the_database_itself_asks_for_the_proof(books):
    statements = (
        "SELECT finex_api_post_customer_transfer(:u, :a, :b, 1, 1, gen_random_uuid(), NULL)",
        "SELECT finex_api_void_customer_transfer(:u, 1, 'reason')")
    with books.Session() as db:
        for statement, more in zip(statements, ((), ((books.employee, books.employee),))):
            for actor, claimed in ((None, books.manager), (books.employee, books.manager),
                                   *more):
                if actor:
                    act_as(db, actor.user_id)
                with pytest.raises(DBAPIError) as error:
                    db.execute(text(statement),
                               {"u": claimed.user_id, "a": books.a, "b": books.b})
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        for forbidden in (
                "SELECT * FROM customer_transfers",
                "SELECT finex_private.move_customer_balance(1, 1, 1, 1, 1, 1)"):
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(forbidden))
            db.rollback()


def test_the_migration_down_and_up(books, engine, app_engine):  # noqa: F811
    books.cash(books.a, IN, "100.00")
    books.void(books.move().json()["entry_id"])
    engine.dispose()
    app_engine.dispose()
    name = f"finex_customer_transfers_test_{uuid4().hex[:8]}"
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
        _alembic(url, "downgrade", PREVIOUS, fails="there are customer transfers")
        assert functions() == now
        with copy.begin() as conn:
            forget(conn)
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "customer_transfer" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert functions() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
