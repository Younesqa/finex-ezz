"""PostgreSQL tests of migrations b8e3f1a6c924 and c7a5d2e8f413: expenses and taxes from the
own cashbox, their voiding and the list of cash vouchers, over HTTP and with SQL as the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db_actor import act_as
from tests.test_employee_cashboxes_postgres import deposit, rates, staff  # noqa: F401
from tests.test_exchanges_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    approved_transfer,
    engine,
    env,
    payout,
    pytestmark,
)

D = Decimal


@pytest.fixture
def till(desk):  # noqa: F811
    """[desk]: an employee and a manager of one branch, with 100000 of each currency."""
    def pay(user=None, category="rent", code="USD", amount="250.00", key=None, **changes):
        body = {"category_code": category, "currency_id": desk.currencies[code],
                "amount": amount, **changes}
        return desk.api("/api/expenses", body, user or desk.employee, key or uuid4())

    def vouchers(user, **params):
        response = desk.api.get("/api/vouchers", user, **params)
        assert response.status_code == 200, response.text
        return response.json()

    def lines(entry):
        return desk.rows(
            """SELECT a.account_code, l.debit, l.credit, l.debit_usd, l.credit_usd
               FROM journal_entry_lines l JOIN accounts a USING (account_id)
               WHERE l.entry_id = :e ORDER BY l.line_id""", e=entry)

    def money():
        """Everything that a refused payment must leave as it was."""
        return (desk.balances(desk.employee.user_id), desk.balances(desk.manager.user_id),
                desk.rows("""SELECT (SELECT count(*) FROM expenses),
                                    (SELECT count(*) FROM journal_entries),
                                    (SELECT count(*) FROM cashbox_transactions)"""))

    desk.pay, desk.vouchers, desk.lines, desk.money = pay, vouchers, lines, money
    return desk


@pytest.mark.parametrize("who", ("employee", "manager"))
def test_an_expense_leaves_the_own_cashbox_and_is_posted(till, who):
    user = getattr(till, who)
    other = till.manager if who == "employee" else till.employee
    response = till.pay(user, code="ILS", amount="1000.50", description="  إيجار آذار ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["kind"], body["category_name"], body["description"]) == (
        "expense", "إيجار المكتب", "إيجار آذار")
    assert body["movements"] == [
        {"is_deposit": False, "amount": "1000.50", "currency_code": "ILS"}]
    assert till.balances(user.user_id) == {
        "USD": D(100000), "JOD": D(100000), "EUR": D(100000), "ILS": D("98999.50")}
    assert set(till.balances(other.user_id).values()) == {D(100000)}
    assert till.lines(body["entry_id"]) == [
        ("5100", D("1000.5"), D(0), D("270.135"), D(0)),
        ("1100", D(0), D("1000.5"), D(0), D("270.135"))]
    assert till.rows("""SELECT branch_id, created_by, amount, payment_method, category_code
                        FROM expenses WHERE journal_entry_id = :e""", e=body["entry_id"]) == [
        (user.branch_id, user.user_id, D("1000.5"), "cash", "rent")]


@pytest.mark.parametrize("category, kind, account, expense", [
    ("salaries", "expense", "5200", True), ("electricity", "expense", "5300", True),
    ("office_maintenance", "expense", "5400", True), ("bank_fees", "expense", "5700", True),
    ("other", "expense", "5900", True), ("income_tax", "tax", "5600", True),
    ("vat", "tax", "5600", True), ("equipment", "expense", "1500", False)])
def test_the_category_decides_the_account(till, category, kind, account, expense):
    start = till.scalar("SELECT clock_timestamp()")
    body = till.pay(category=category, amount="80.00").json()
    assert body["kind"] == kind and till.lines(body["entry_id"])[0][0] == account
    end = till.scalar("SELECT clock_timestamp()")
    income = till.api.get("/api/reports/income-statement", till.manager,
                          created_from=start.isoformat(), created_to=end.isoformat()).json()
    # An asset does not lower the profit.
    assert D(income["net_result"]) == (D(-80) if expense else 0)
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == 0


def test_every_category_has_an_active_account(till):
    options = till.api.get("/api/expenses/options", till.employee).json()
    assert len(options["categories"]) == 25
    assert [c["category_code"] for c in options["categories"] if c["is_tax"]] == [
        "income_tax", "vat", "other_tax"]
    assert {b["currency_code"]: D(b["balance"]) for b in options["balances"]} == dict.fromkeys(
        ("USD", "ILS", "JOD", "EUR"), D(100000))
    for category in options["categories"]:
        assert till.pay(category=category["category_code"], amount="1.00").status_code == 201


@pytest.mark.parametrize("changes, status, words", [
    ({"amount": "100000.01"}, 409, "رصيد صندوقك غير كافٍ"),
    ({"category": "unknown"}, 404, "نوع المصروف"),
    ({"currency_id": 2**31 - 1}, 404, "صندوق نشط"),
    ({"code": "ILS", "amount": "0.0001"}, 422, None),
    ({"amount": "0"}, 422, None), ({"amount": "-5"}, 422, None), ({"amount": "NaN"}, 422, None),
    ({"cashbox_id": 1}, 422, None), ({"description": "x" * 501}, 422, None)])
def test_what_is_refused_changes_nothing(till, changes, status, words):
    before = till.money()
    response = till.pay(**changes)
    assert response.status_code == status, response.text
    assert words is None or words in response.json()["detail"]
    assert till.money() == before


def test_a_currency_without_a_rate_is_refused(till, engine):  # noqa: F811
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))   # it is protected
        conn.execute(text("DELETE FROM accounting_valuation_rates WHERE branch_id = :b"
                          " AND currency_id = :c"),
                     {"b": till.employee.branch_id, "c": till.currencies["EUR"]})
    before = till.money()
    till.refused(till.pay(code="EUR"), 409, "سعر تقييم")
    assert till.money() == before


def test_a_key_pays_once(till):
    key = uuid4()
    first = till.pay(key=key, description="مرة")
    before = till.money()
    again = till.pay(key=key, description="مرة")
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json() == again.json() and till.money() == before
    for changes in ({"amount": "251.00"}, {"category": "water"}, {"code": "JOD"},
                    {"description": "أخرى"}, {"user": till.manager, "description": "مرة"}):
        response = till.pay(key=key, **changes)
        assert response.status_code == 409, response.text
        assert response.headers["idempotency-status"] == "conflict"
    assert till.money() == before


def test_the_key_of_a_deposit_pays_nothing(till):
    key = uuid4()
    box = till.boxes(till.manager.user_id)["USD"]
    assert deposit(till.api, till.manager, box, "250.00", key).status_code == 200
    before = till.money()
    assert till.pay(till.manager, key=key).headers["idempotency-status"] == "conflict"
    # Nor the other way round.
    key = uuid4()
    assert till.pay(till.manager, key=key).status_code == 201
    assert deposit(till.api, till.manager, box, "250.00", key).status_code == 409
    assert till.balances(till.manager.user_id)["USD"] == before[1]["USD"] - 250


def test_at_the_same_time(till):
    """One key pays once, and together no more than there is leaves the cashbox."""
    key = uuid4()
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(r.status_code for r in pool.map(
            lambda _: till.pay(key=key, amount="40000.00"), range(6)))
        assert codes == [200] * 5 + [201]
        codes = sorted(r.status_code for r in pool.map(
            lambda _: till.pay(amount="40000.00"), range(6)))
    assert codes == [201] + [409] * 5
    assert till.balances(till.employee.user_id)["USD"] == D(20000)


def test_who_sees_which_vouchers(till):
    mine = till.pay().json()["entry_id"]
    managers = till.pay(till.manager, category="vat").json()["entry_id"]
    theirs = till.other
    till.execute("UPDATE cashboxes SET balance = 500 WHERE user_id = :u", u=theirs.user_id)
    foreign = till.pay(theirs).json()["entry_id"]

    def seen(user, **params):
        return [v["entry_id"] for v in till.vouchers(user, **params)]

    assert seen(till.manager) == [managers, mine]
    assert seen(till.employee) == [mine]
    assert seen(theirs) == [foreign]
    assert seen(till.manager, kind="tax") == [managers]
    assert seen(till.manager, entry_id=foreign) == seen(till.employee, entry_id=managers) == []
    assert seen(till.manager, limit=1) == [managers]
    assert seen(till.manager, limit=1, skip=1) == [mine]
    now = till.scalar("SELECT clock_timestamp()")
    assert seen(till.manager, created_from=now.isoformat()) == []
    assert seen(till.manager, created_to=(now + timedelta(days=1)).isoformat()) == [managers, mine]


def test_the_list_names_every_kind(till):
    box = till.boxes(till.manager.user_id)["USD"]
    assert deposit(till.api, till.manager, box).status_code == 200
    assert till.trade("buy", rate="3.60").status_code == 201
    transfer = approved_transfer(till)
    payout(till, transfer, uuid4())
    listed = till.vouchers(till.manager)
    assert [v["kind"] for v in listed] == ["transfer_collect", "exchange", "capital"]
    assert listed[0]["transfer_reference"]
    assert sorted((m["is_deposit"], m["currency_code"]) for m in listed[1]["movements"]) == [
        (False, "ILS"), (True, "USD")]
    assert till.vouchers(till.other)[0]["kind"] == "transfer_payout"


def test_the_database_itself_asks_for_the_proof(till):
    pay = text("SELECT finex_api_pay_expense(:u, 'rent', :c, 1, gen_random_uuid(), NULL)")
    listing = text("SELECT count(*) FROM finex_api_list_vouchers("
                   ":u, NULL, NULL, NULL, NULL, 0, 10)")
    values = {"u": till.employee.user_id, "c": till.currencies["USD"]}
    with till.Session() as db:
        for statement in (pay, listing):
            for actor in (None, till.manager.user_id):
                if actor:
                    act_as(db, actor)
                with pytest.raises(DBAPIError) as error:
                    db.execute(statement, values)
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        for statement in ("SELECT * FROM expenses", "DELETE FROM expense_categories",
                          "UPDATE expense_categories SET is_tax = true"):
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(statement))
            db.rollback()


@pytest.mark.parametrize("change", ("is_active = false", "must_change_password = true"))
def test_a_blocked_employee_pays_nothing(till, change):
    till.execute(f"UPDATE users SET {change} WHERE user_id = :u", u=till.employee.user_id)
    before = till.money()
    assert till.pay().status_code == 403
    assert till.money() == before


# Voiding


def void(till, entry, user=None, reason="دُفع مرتين"):
    return till.api(f"/api/expenses/{entry}/void", {"reason": reason},
                    user or till.manager, None)


@pytest.mark.parametrize("category", ("rent", "vat", "equipment"))
def test_voiding_returns_the_money_and_reverses_the_entry(till, category):
    start = till.scalar("SELECT clock_timestamp()")
    before = till.money()
    entry = till.pay(category=category, code="ILS", amount="99.99").json()["entry_id"]
    # A new rate must not leave a difference behind.
    till.execute("""INSERT INTO accounting_valuation_rates
                        (branch_id, currency_id, usd_per_unit, approval_source, created_by)
                    VALUES (:b, :c, 0.5, 'test rate', :u)""", b=till.manager.branch_id,
                 c=till.currencies["ILS"], u=till.manager.user_id)
    response = void(till, entry, reason="  خطأ في المبلغ ")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["entry_id"], body["void_reason"]) == (entry, "خطأ في المبلغ")
    after = till.money()
    assert after[:2] == before[:2]                  # both cashboxes
    reversal = till.vouchers(till.manager)[0]
    assert (reversal["kind"], reversal["voids_entry_id"], reversal["description"]) == (
        "expense_void", entry, "خطأ في المبلغ")
    assert reversal["movements"] == [
        {"is_deposit": True, "amount": "99.99", "currency_code": "ILS"}]
    assert till.lines(reversal["entry_id"]) == [
        (code, credit, debit, credit_usd, debit_usd)
        for code, debit, credit, debit_usd, credit_usd in till.lines(entry)]
    income = till.api.get(
        "/api/reports/income-statement", till.manager, created_from=start.isoformat(),
        created_to=till.scalar("SELECT clock_timestamp()").isoformat()).json()
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(income["net_result"]) == D(sheet["difference"]) == 0
    assert {D(a["amount_usd"]) for a in sheet["assets"]} == {D(0)}


def test_an_expense_is_voided_once(till):
    entry = till.pay().json()["entry_id"]
    with ThreadPoolExecutor(5) as pool:
        codes = [r.status_code for r in pool.map(lambda _: void(till, entry), range(5))]
    assert codes == [200] * 5                       # the same request, repeated
    before = till.money()
    assert before[0]["USD"] == D(100000)
    till.refused(void(till, entry, reason="سبب آخر"), 409, "من قبل")
    # The voiding itself, a deposit and an exchange are no expenses.
    other = till.vouchers(till.manager)[0]["entry_id"]
    till.refused(void(till, other), 404, "غير موجود")
    assert till.trade("buy", rate="3.60").status_code == 201
    till.refused(void(till, till.vouchers(till.manager)[0]["entry_id"]), 404, "غير موجود")


def test_who_voids(till):
    entry = till.pay().json()["entry_id"]
    before = till.money()
    assert void(till, entry, till.employee).status_code == 403
    till.refused(void(till, entry, till.other), 404, "غير موجود")
    till.refused(void(till, 2**62), 404, "غير موجود")
    for reason in ("", "  a ", "x" * 501):
        assert void(till, entry, reason=reason).status_code == 422
    call = text("SELECT finex_api_void_expense(:u, :e, 'a reason')")
    with till.Session() as db:
        for actor, claimed in ((None, till.manager), (till.employee, till.manager),
                               (till.employee, till.employee)):
            if actor:
                act_as(db, actor.user_id)
            with pytest.raises(DBAPIError) as error:
                db.execute(call, {"u": claimed.user_id, "e": entry})
            assert error.value.orig.sqlstate == "42501"
            db.rollback()
    assert till.money() == before


def test_the_employee_sees_the_voiding(till):
    entry = till.pay().json()["entry_id"]
    managers = till.pay(till.manager).json()["entry_id"]
    assert void(till, entry).status_code == void(till, managers).status_code == 200
    seen = till.vouchers(till.employee)
    assert [(v["kind"], v["voids_entry_id"], v["void_reason"]) for v in seen] == [
        ("expense_void", entry, None), ("expense", None, "دُفع مرتين")]
    assert len(till.vouchers(till.manager, kind="expense_void")) == 2


def test_a_closed_cashbox_gets_nothing_back(till):
    entry = till.pay().json()["entry_id"]
    till.execute("UPDATE cashboxes SET is_active = false WHERE user_id = :u",
                 u=till.employee.user_id)
    entries = till.scalar("SELECT count(*) FROM journal_entries")
    till.refused(void(till, entry), 409, "لم يعد نشطاً")
    assert till.scalar("SELECT count(*) FROM journal_entries") == entries
