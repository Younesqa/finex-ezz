"""PostgreSQL tests of migration f7d3a9c1e584: a manager records and voids opening balances,
over HTTP and with SQL as the login of the API."""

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
URL = "/api/opening-balances"


@pytest.fixture
def start(till):  # noqa: F811
    """[till]; every test ends with books that agree."""
    def box(user=None, code="USD"):
        return till.scalar("""SELECT cashbox_id FROM cashboxes
                              WHERE user_id = :u AND currency_id = :c""",
                           u=(user or till.employee).user_id, c=till.currencies[code])

    def cash(amount="500.00", user=None, code="USD", by=None, **more):
        return till.api(URL, {"cashbox_id": box(user, code), "amount": amount, **more},
                        by or till.manager, None)

    def customer(amount="100.00", code="USD", by=None, who=None, **more):
        return till.api(URL, {"customer_id": who or till.customer_id, "amount": amount,
                              "currency_id": till.currencies[code], **more},
                        by or till.manager, None)

    def void(entry, reason="خطأ في المبلغ", by=None):
        return till.api(f"{URL}/{entry}/void", {"reason": reason}, by or till.manager,
                        None)

    def balance(code="USD"):
        return till.scalar("""SELECT coalesce(sum(balance), 0) FROM customer_currency_balances
                              WHERE customer_id = :c AND currency_id = :u""",
                           c=till.customer_id, u=till.currencies[code])

    def voucher(purpose, amount):
        return till.api("/api/customer-vouchers", {
            "customer_id": till.customer_id, "purpose": purpose, "amount": amount,
            "currency_id": till.currencies["USD"]}, till.manager, uuid4())

    till.box, till.cash, till.customer_opening = box, cash, customer
    till.void, till.balance, till.voucher = void, balance, voucher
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
            WHERE balance <> 0 AND customer_id = :c GROUP BY 1, 2)
        SELECT * FROM books FULL JOIN held USING (currency_id, account_code)
        WHERE coalesce(books.amount, 0) <> coalesce(held.amount, 0)""",
        e=before, c=till.customer_id) == []
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == D(sheet["accumulated_result"]) == 0


def test_cash_that_was_in_a_cashbox(start):
    response = start.cash("500.00", code="ILS", description=" جرد ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["is_cashbox"], D(body["amount"]), body["currency_code"], body["description"],
            body["void_reason"]) == (True, D(500), "ILS", "جرد", None)
    assert start.lines(body["entry_id"]) == [
        ("1100", D(500), D(0), D(135), D(0)), ("3200", D(0), D(500), D(0), D(135))]
    assert start.balances(start.employee.user_id)["ILS"] == D(100500)
    assert start.balances(start.manager.user_id)["ILS"] == D(100000)
    listed = start.vouchers(start.manager, kind="opening_balance")
    assert [v["entry_id"] for v in listed] == [body["entry_id"]]
    assert listed[0]["description"] == f"صندوق {body['name']} — جرد"


@pytest.mark.parametrize("amount, lines", [
    ("100.00", [("2200", D(0), D(100)), ("3200", D(100), D(0))]),
    ("-100.00", [("1300", D(100), D(0)), ("3200", D(0), D(100))])])
def test_what_a_customer_had_or_owed(start, amount, lines):
    money = start.balances(start.employee.user_id), start.balances(start.manager.user_id)
    body = start.customer_opening(amount, description="دفتر قديم").json()
    assert [line[:3] for line in start.lines(body["entry_id"])] == lines
    assert (body["is_cashbox"], body["name"]) == (False, "زبون")
    assert start.balance() == D(amount)
    assert money == (start.balances(start.employee.user_id), start.balances(start.manager.user_id))
    [entry] = start.api.get(f"/api/customer-accounts/{start.customer_id}",
                            start.employee).json()["entries"]
    assert (entry["purpose"], entry["is_deposit"], D(entry["amount"]), D(entry["balance_after"]),
            entry["description"]) == ("opening_balance", D(amount) > 0, D(100), D(amount),
                                      "دفتر قديم")
    # The later vouchers go on from it.
    purpose = "customer_withdrawal" if D(amount) > 0 else "receivable_settlement"
    assert start.voucher(purpose, "100.00").status_code == 201
    assert start.balance() == 0


def test_once_until_it_is_voided(start):
    for post in (start.cash, start.customer_opening):
        first = post().json()
        start.refused(post("7.00"), 409, "من قبل")
        assert post(code="JOD").status_code == 201
        assert start.void(first["entry_id"]).status_code == 200
        second = post("7.00")
        assert second.status_code == 201, second.text
    assert start.balances(start.employee.user_id)["USD"] == D(100007)
    assert start.balance() == D(7)


@pytest.mark.parametrize("kind", ("cash", "credit", "debt"))
def test_voiding_is_the_exact_opposite(start, kind):
    before = start.balances(start.employee.user_id), start.balance("ILS")
    body = (start.cash("33.33", code="ILS") if kind == "cash" else start.customer_opening(
        "33.33" if kind == "credit" else "-33.33", code="ILS")).json()
    # A rate that changes meanwhile does not matter.
    voided = start.void(body["entry_id"])
    assert voided.status_code == 200, voided.text
    assert voided.json()["void_reason"] == "خطأ في المبلغ"
    void_entry = start.scalar("SELECT void_entry_id FROM opening_balances WHERE entry_id = :e",
                              e=body["entry_id"])
    assert start.lines(void_entry) == [
        (a, credit, debit, credit_usd, debit_usd)
        for a, debit, credit, debit_usd, credit_usd in start.lines(body["entry_id"])]
    assert before == (start.balances(start.employee.user_id), start.balance("ILS"))
    # The same request again changes nothing, another one is refused.
    money = start.money()
    assert start.void(body["entry_id"]).json() == voided.json()
    start.refused(start.void(body["entry_id"], "سبب مختلف"), 409, "من قبل")
    assert start.money() == money
    if kind == "cash":
        [undo] = start.vouchers(start.manager, kind="opening_void")
        assert (undo["entry_id"], undo["voids_entry_id"]) == (void_entry, body["entry_id"])
        [first] = start.vouchers(start.manager, kind="opening_balance")
        assert first["void_reason"] == "خطأ في المبلغ"
    else:
        entries = start.api.get(f"/api/customer-accounts/{start.customer_id}",
                                start.manager).json()["entries"]
        assert [e["purpose"] for e in entries] == ["opening_void", "opening_balance"]


def test_what_was_used_cannot_be_voided(start):
    credit = start.customer_opening("100.00").json()["entry_id"]
    assert start.voucher("customer_withdrawal", "0.01").status_code == 201
    start.refused(start.void(credit), 409, "استُعمل جزء")
    assert start.voucher("customer_deposit", "0.01").status_code == 201
    assert start.void(credit).status_code == 200
    debt = start.customer_opening("-100.00").json()["entry_id"]
    assert start.voucher("receivable_settlement", "0.01").status_code == 201
    start.refused(start.void(debt), 409, "استُعمل جزء")

    cash = start.cash("50.00", start.manager).json()["entry_id"]
    assert start.pay(start.manager, amount="100000.02").status_code == 201
    start.refused(start.void(cash), 409, "استُعمل جزء")
    # Undo the expense, for the books at the end of the test.
    [expense] = start.vouchers(start.manager, kind="expense")
    assert start.api(f"/api/expenses/{expense['entry_id']}/void", {"reason": "للاختبار"},
                     start.manager, None).status_code == 200


def test_the_opposite_of_what_the_customer_has_now(start):
    assert start.voucher("customer_deposit", "40.00").status_code == 201
    start.refused(start.customer_opening("-10.00"), 409, "له الآن 40.00 USD")
    assert start.customer_opening("10.00").status_code == 201
    assert start.balance() == D(50)


def test_only_the_manager_of_the_branch(start):
    own = start.customer_opening().json()["entry_id"]
    before = start.money(), start.balance()
    foreign = start.customer(start.other.branch_id)
    asleep = start.customer(start.employee.branch_id, active=False)
    start.refused(start.cash(by=start.employee), 403, "")
    start.refused(start.customer_opening(by=start.employee, code="JOD"), 403, "")
    start.refused(start.void(own, by=start.employee), 403, "")
    assert start.api.get(URL, start.employee).status_code == 403
    for who in (foreign, asleep, 2**31 - 1):
        start.refused(start.customer_opening(who=who), 404, "زبون نشط")
    start.refused(start.cash(user=start.other), 404, "صندوق نشط")
    start.refused(start.void(2**40), 404, "غير موجود في فرعك")
    if start.other.role == "manager":
        start.refused(start.void(own, by=start.other), 404, "غير موجود في فرعك")
        assert start.api.get(URL, start.other).json() == []
    assert (start.money(), start.balance()) == before


def test_what_is_not_an_opening_balance(start):
    for changes in ({"amount": "0"}, {"amount": "1.001"}, {"amount": "NaN"},
                    {"description": "x" * 501}, {"cashbox_id": 1}, {"currency_id": None}):
        assert start.customer_opening(**changes).status_code == 422, changes
    for changes in ({"amount": "-5"}, {"currency_id": 1}):
        assert start.cash(**changes).status_code == 422, changes
    entry = start.cash().json()["entry_id"]
    assert start.void(entry, "قصير"[:3]).status_code in (400, 422)


def test_at_the_same_time(start):
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(r.status_code for r in pool.map(
            lambda n: (start.cash, start.customer_opening)[n % 2](), range(6)))
    assert codes == [201, 201, 409, 409, 409, 409]
    entry = start.api.get(URL, start.manager).json()[0]["entry_id"]
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(r.status_code for r in pool.map(
            lambda n: start.void(entry, f"سبب رقم {n}"), range(4)))
    assert codes == [200, 409, 409, 409]


def test_the_list_has_pages(start):
    entries = [start.cash(code=code).json()["entry_id"] for code in ("USD", "ILS", "JOD")]
    assert [o["entry_id"] for o in start.api.get(URL, start.manager).json()] == entries[::-1]
    assert [o["entry_id"] for o in start.api.get(URL, start.manager, skip=1, limit=1).json()
            ] == [entries[1]]


def test_the_database_itself_guards_it(start):
    entry = start.cash().json()["entry_id"]
    values = {"u": start.manager.user_id, "c": start.customer_id, "e": entry}
    with start.Session() as db:
        for statement in (
                "SELECT finex_api_post_opening_balance(:u, NULL, :c, 1, 1, NULL)",
                "SELECT finex_api_void_opening_balance(:u, :e, 'سبب كاف')",
                "SELECT * FROM finex_api_list_opening_balances(:u, NULL, 0, 10)"):
            for actor in (None, start.employee.user_id):
                if actor:
                    act_as(db, actor)
                with pytest.raises(DBAPIError) as error:
                    db.execute(text(statement), values)
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        with pytest.raises(DBAPIError, match="permission denied"):
            db.execute(text("SELECT * FROM opening_balances"))
        db.rollback()
    # A manager still takes nothing else out of the cashbox of an employee.
    with pytest.raises(DBAPIError, match="does not belong to the employee"):
        start.execute("""SELECT record_cashbox_movement(:b, :u, 'withdrawal', 500, NULL,
                                                        gen_random_uuid(), NULL)""",
                      b=start.box(), u=start.manager.user_id)
