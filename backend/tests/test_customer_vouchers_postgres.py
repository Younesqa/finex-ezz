"""PostgreSQL tests of migration e2c8b5f7a936: customers deposit, withdraw, borrow and repay
through the own cashbox of an employee, over HTTP and with SQL as the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db_actor import act_as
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
IN, OUT = "customer_deposit", "customer_withdrawal"
REPAY, LEND = "receivable_settlement", "credit_advance"


@pytest.fixture
def counter(till):  # noqa: F811
    """[till] with a customer of the branch; every test ends with books that agree."""
    def post(purpose, amount="100.00", user=None, code="USD", key=None, customer=None, **more):
        return till.api("/api/customer-vouchers", {
            "customer_id": customer or till.customer_id, "purpose": purpose,
            "currency_id": till.currencies[code], "amount": amount, **more,
        }, user or till.employee, key or uuid4())

    def account(user=None, customer=None, **params):
        return till.api.get(f"/api/customer-accounts/{customer or till.customer_id}",
                            user or till.employee, **params)

    def balance(code="USD"):
        return {b["currency_code"]: D(b["balance"]) for b in account().json()["balances"]}[code]

    till.post, till.account, till.balance = post, account, balance
    yield till
    # What the ledger, the balances and the journal say is the same.
    assert till.rows("""
        SELECT b.customer_id FROM customer_currency_balances b
        LEFT JOIN customer_ledger_entries l USING (customer_id, currency_id)
        GROUP BY b.customer_id, b.currency_id, b.balance
        HAVING b.balance <> coalesce(sum(l.delta), 0)""") == []
    assert till.scalar("""
        SELECT coalesce(sum(l.credit - l.debit), 0) FROM journal_entry_lines l
        JOIN accounts a USING (account_id) JOIN customer_vouchers v
          ON v.journal_entry_id = l.entry_id
        WHERE a.account_code IN ('1300', '2200') AND v.branch_id = :b""",
        b=till.manager.branch_id) == till.scalar("""
        SELECT coalesce(sum(balance), 0) FROM customer_currency_balances
        JOIN customers USING (customer_id) WHERE branch_id = :b""", b=till.manager.branch_id)
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == D(sheet["accumulated_result"]) == 0


def test_a_deposit_and_a_withdrawal(counter):
    response = counter.post(IN, "500.00", code="ILS", description=" أمانة ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["kind"], body["category_name"], body["description"]) == (
        "customer_voucher", "إيداع زبون", "زبون — أمانة")
    assert body["movements"] == [
        {"is_deposit": True, "amount": "500.00", "currency_code": "ILS"}]
    assert counter.lines(body["entry_id"]) == [
        ("1100", D(500), D(0), D(135), D(0)), ("2200", D(0), D(500), D(0), D(135))]
    paid = counter.post(OUT, "120.50", code="ILS").json()
    assert counter.lines(paid["entry_id"]) == [
        ("1100", D(0), D("120.5"), D(0), D("32.535")),
        ("2200", D("120.5"), D(0), D("32.535"), D(0))]
    assert counter.balance("ILS") == D("379.50") and counter.balance("USD") == 0
    assert counter.balances(counter.employee.user_id)["ILS"] == D("100379.50")
    assert counter.balances(counter.manager.user_id)["ILS"] == D(100000)


def test_a_debt_and_its_settlement(counter):
    lent = counter.post(LEND, "300.00", counter.manager).json()
    assert [line[0] for line in counter.lines(lent["entry_id"])] == ["1100", "1300"]
    assert counter.balance() == D(-300)
    counter.refused(counter.post(IN, "10.00"), 409, "دين قدره 300.00 USD")
    counter.refused(counter.post(REPAY, "300.01"), 409, "أكبر من دين الزبون")
    counter.refused(counter.post(OUT, "1.00"), 409, "وهو 0")
    assert counter.post(REPAY, "300.00").status_code == 201
    assert counter.balance() == 0
    counter.refused(counter.post(REPAY, "0.01"), 409, "أكبر من دين الزبون")


def test_only_a_manager_lends(counter):
    before = counter.money()
    counter.refused(counter.post(LEND), 403, "مدير الفرع فقط")
    assert counter.money() == before
    assert counter.post(IN, "50.00").status_code == 201
    counter.refused(counter.post(OUT, "50.01"), 409, "أكبر من رصيد الزبون، وهو 50.00")
    counter.refused(counter.post(LEND, "10.00", counter.manager), 409, "اصرفه له أولاً")


def test_what_is_refused_changes_nothing(counter):
    foreign = counter.customer(counter.other.branch_id)
    asleep = counter.customer(counter.employee.branch_id, active=False)
    before = counter.money()
    for customer in (foreign, asleep, 2**31 - 1):
        counter.refused(counter.post(IN, customer=customer), 404, "زبون نشط")
    counter.refused(counter.post(LEND, "100000.01", counter.manager), 409, "غير كافٍ")
    for changes in ({"amount": "0"}, {"amount": "1.001"}, {"amount": "NaN"}, {"purpose": "gift"},
                    {"description": "x" * 501}, {"cashbox_id": 1}):
        assert counter.post(**{"purpose": IN, **changes}).status_code == 422, changes
    assert counter.money() == before and counter.balance() == 0


def test_a_key_posts_once(counter):
    key = uuid4()
    first = counter.post(IN, key=key)
    before = counter.money()
    again = counter.post(IN, key=key)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json() == again.json()
    other = counter.customer(counter.employee.branch_id)
    for changes in ({"amount": "99.00"}, {"customer": other}, {"purpose": OUT}, {"code": "JOD"},
                    {"user": counter.manager}, {"description": "x"}):
        response = counter.post(**{"purpose": IN, "key": key, **changes})
        assert response.headers.get("idempotency-status") == "conflict", response.text
    # Expenses use the same keys.
    assert counter.pay(key=key).headers["idempotency-status"] == "conflict"
    assert counter.money() == before and counter.balance() == D(100)


def test_two_employees_at_the_same_time(counter):
    """Together they pay no more than the customer has."""
    assert counter.post(IN, "100.00").status_code == 201
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(r.status_code for r in pool.map(
            lambda n: counter.post(OUT, "40.00", (counter.employee, counter.manager)[n % 2]),
            range(6)))
    assert codes == [201, 201, 409, 409, 409, 409]
    assert counter.balance() == D(20)


def test_the_account(counter):
    counter.post(IN, "100.00")
    counter.post(IN, "70.00", code="JOD")
    counter.post(OUT, "30.00", counter.manager, description="دفعة")
    body = counter.account().json()
    assert body["customer_name"] == "زبون"
    assert [(e["purpose"], e["is_deposit"], D(e["amount"]), D(e["balance_after"]),
             e["currency_code"], e["description"]) for e in body["entries"]] == [
        (OUT, False, D(30), D(70), "USD", "دفعة"), (IN, True, D(70), D(70), "JOD", None),
        (IN, True, D(100), D(100), "USD", None)]
    assert len(counter.account(currency_code="JOD").json()["entries"]) == 1
    assert [D(e["amount"]) for e in counter.account(skip=1, limit=1).json()["entries"]] == [D(70)]
    now = counter.scalar("SELECT clock_timestamp()").isoformat()
    assert counter.account(created_from=now).json()["entries"] == []
    assert len(counter.account(created_to=now).json()["entries"]) == 3
    # The branch sees its customer, another branch does not.
    assert counter.account(counter.manager).json() == body
    counter.refused(counter.account(counter.other), 404, "غير موجود في فرعك")
    # The voucher list: the manager all, the employee the own ones.
    assert len(counter.vouchers(counter.manager, kind="customer_voucher")) == 3
    assert len(counter.vouchers(counter.employee, kind="customer_voucher")) == 2


def test_the_database_itself_asks_for_the_proof(counter):
    statements = (
        "SELECT finex_api_post_customer_voucher(:u, :c, 'customer_deposit', 1, 1,"
        " gen_random_uuid(), NULL)",
        "SELECT * FROM finex_api_customer_account(:u, :c, NULL, NULL, NULL, 0, 10)")
    values = {"u": counter.manager.user_id, "c": counter.customer_id}
    with counter.Session() as db:
        for statement in statements:
            for actor in (None, counter.employee.user_id):
                if actor:
                    act_as(db, actor)
                with pytest.raises(DBAPIError) as error:
                    db.execute(text(statement), values)
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        for table in ("customer_vouchers", "customer_ledger_entries",
                      "customer_currency_balances"):
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(f"SELECT * FROM {table}"))
            db.rollback()
