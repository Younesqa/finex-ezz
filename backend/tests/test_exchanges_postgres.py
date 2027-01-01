"""PostgreSQL tests of buying and selling currency.

A manager of another branch, two employees of one branch and their manager, over HTTP and
with SQL as the login of the API.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.db_actor import act_as
from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

D = Decimal


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)
    env.execute("UPDATE cashboxes SET balance = 100000 WHERE user_id IN (:a, :b)",
                a=env.employee.user_id, b=env.manager.user_id)

    def rate(base, quote, buy, sell, margin="0"):
        env.execute(
            """INSERT INTO exchange_rates (base_currency_id, quote_currency_id, buy_rate,
                                           sell_rate, margin_percent, updated_by)
               VALUES (:b, :q, :buy, :sell, :m, :u)
               ON CONFLICT (base_currency_id, quote_currency_id) DO UPDATE
               SET buy_rate = :buy, sell_rate = :sell, margin_percent = :m, updated_by = :u""",
            b=env.currencies[base], q=env.currencies[quote], buy=D(buy), sell=D(sell),
            m=D(margin), u=env.manager.user_id)

    def customer(branch_id, active=True):
        return env.execute(
            """INSERT INTO customers (full_name_ar, document_type, document_number,
                                      customer_status, branch_id, is_active)
               VALUES ('زبون', 'passport', :n, 'regular', :b, :a) RETURNING customer_id""",
            n=uuid4().hex[:10], b=branch_id, a=active)

    def trade(operation="buy", amount="100", rate="3.60", user=None, key=None, **changes):
        base_amount = D(amount)
        body = {
            "operation": operation,
            "base_currency_id": env.currencies["USD"],
            "quote_currency_id": env.currencies["ILS"],
            "base_amount": amount,
            "quote_amount": str((base_amount * D(rate)).quantize(D("0.01"))),
            "rate": rate, **changes,
        }
        return api("/exchanges", body, user or env.employee, key or uuid4())

    def decide(user, transaction_id, decision, notes=None):
        return api(f"/exchanges/{transaction_id}/decision",
                   {"decision": decision, "notes": notes}, user, None)

    def refused(response, status, words):
        assert response.status_code == status, response.text
        assert words in response.json()["detail"]

    rate("USD", "ILS", "3.60", "3.70")
    env.rate, env.customer, env.trade, env.decide = rate, customer, trade, decide
    env.refused, env.api = refused, api
    env.customer_id = customer(env.employee.branch_id)
    env.exchanges = lambda: env.scalar(
        "SELECT count(*) FROM transactions WHERE branch_id = :b", b=env.employee.branch_id)
    yield env
    # Rates are shared by all branches, and so by the other tests of this database.
    env.execute("DELETE FROM exchange_rate_history")
    env.execute("DELETE FROM exchange_rates")


def journal(env, transaction_id):  # noqa: F811
    return env.rows(
        """SELECT e.entry_number, e.entry_status, a.account_code, c.currency_code,
                  l.debit, l.credit, l.debit_usd, l.credit_usd
           FROM journal_entries e JOIN journal_entry_lines l USING (entry_id)
           JOIN accounts a USING (account_id) JOIN currencies c USING (currency_id)
           WHERE e.transaction_id = :t ORDER BY l.line_id""", t=transaction_id)


@pytest.mark.parametrize("operation, rate, usd, ils", [
    ("buy", "3.60", 100, -360), ("sell", "3.70", -100, 370)])
def test_an_exchange_moves_both_cashboxes_and_posts_a_balanced_journal(
        desk, operation, rate, usd, ils):
    response = desk.trade(operation, rate=rate)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["status"], body["operation"], body["base_currency_code"],
            D(body["base_amount"]), D(body["quote_amount"])) == (
        "completed", operation, "USD", D(100), D(abs(ils)))
    assert desk.balances(desk.employee.user_id) == {
        "USD": D(100000 + usd), "ILS": D(100000 + ils), "JOD": D(100000), "EUR": D(100000)}
    assert desk.balances(desk.manager.user_id)["USD"] == D(100000)

    lines = journal(desk, body["transaction_id"])
    assert {line[:2] for line in lines} == {(f"FINEX-TX-{body['transaction_id']}", "posted")}
    assert sum(line[6] for line in lines) == sum(line[7] for line in lines) > 0
    cash = {line[3]: line[4] - line[5] for line in lines if line[2] == "1100"}
    assert cash == {"USD": usd, "ILS": ils}
    # Bought 100 USD for 97.20 USD of ILS; sold 100 USD for 99.90.
    assert [(line[2], line[6], line[7]) for line in lines if line[2] != "1100"] == [
        ("4100", D(0), D("2.8")) if operation == "buy" else ("5500", D("0.1"), D(0))]


def test_the_margin_of_the_manager_limits_the_rate(desk):
    desk.refused(desk.trade(rate="3.61"), 409, "الهامش")
    desk.rate("USD", "ILS", "3.60", "3.70", margin="1")
    assert desk.trade(rate="3.636").status_code == 201
    assert desk.trade(rate="3.564").status_code == 201
    for rate in ("3.63600001", "3.56399999"):
        desk.refused(desk.trade(rate=rate), 409, "الهامش")
    # The limits belong to the operation: 3.70 is the price of selling only.
    desk.refused(desk.trade("buy", rate="3.70"), 409, "الهامش")


@pytest.mark.parametrize("changes, words", [
    ({"quote_amount": "359.98"}, "لا يطابقان"),
    ({"quote_amount": "1"}, "لا يطابقان"),
    ({"base_amount": "1000000", "quote_amount": "3600000"}, "رصيد"),
    ({"category": "cash"}, "زبون"),
    ({"customer_id": 2**31 - 1}, "الزبون غير موجود"),
])
def test_refused_exchanges_change_nothing(desk, changes, words):
    before = desk.balances(desk.employee.user_id), desk.exchanges()
    desk.refused(desk.trade(**changes), 409, words)
    assert (desk.balances(desk.employee.user_id), desk.exchanges()) == before


def test_the_other_amount_may_be_the_agreed_one(desk):
    """Selling JOD for a round USD amount: 100 / 0.71 = 140.85, but 140.85 x 0.71 = 100.00."""
    assert desk.trade(base_amount="27.79", quote_amount="100.04").status_code == 201
    assert desk.trade(base_amount="27.78", quote_amount="100").status_code == 201


def test_pairs_need_a_rate_and_valuations(desk):
    pair = {"base_currency_id": desk.currencies["JOD"],
            "quote_currency_id": desk.currencies["EUR"]}
    desk.execute("DELETE FROM exchange_rate_history")
    desk.execute("DELETE FROM exchange_rates WHERE base_currency_id = :b",
                 b=desk.currencies["JOD"])
    desk.refused(desk.trade(**pair), 409, "لا يوجد سعر معتمد")
    reverse = {"base_currency_id": desk.currencies["ILS"],
               "quote_currency_id": desk.currencies["USD"]}
    desk.refused(desk.trade(**reverse), 409, "لا يوجد سعر معتمد")
    branch = desk.execute("""INSERT INTO branches (branch_name, location, phone)
                             VALUES (:n, 'x', '0') RETURNING branch_id""", n=uuid4().hex)
    newcomer = desk.user(desk.add_employee(branch))
    desk.execute("UPDATE cashboxes SET balance = 1000 WHERE user_id = :u", u=newcomer.user_id)
    desk.refused(desk.trade(user=newcomer), 409, "تقييم")


def test_customers_are_those_of_the_branch(desk):
    foreign = desk.customer(desk.other.branch_id)
    inactive = desk.customer(desk.employee.branch_id, active=False)
    for customer in (foreign, inactive):
        for user in (desk.employee, desk.manager):
            desk.refused(desk.trade(customer_id=customer, user=user), 409,
                         "الزبون غير موجود")
    done = desk.trade(customer_id=desk.customer_id, category="cash")
    assert (done.json()["status"], done.json()["customer_name"]) == ("completed", "زبون")


def test_from_the_identification_threshold_on_a_customer_is_required(desk):
    limit = desk.scalar("""SELECT setting_value FROM system_settings
                           WHERE setting_key = 'customer_identification_threshold_usd'""")
    desk.refused(desk.trade(amount=limit), 409, "زبون")
    assert desk.trade(amount=str(D(limit) - 1)).status_code == 201


def test_a_large_exchange_waits_for_the_manager(desk):
    before = desk.balances(desk.employee.user_id)
    desk.refused(desk.trade(amount="5000"), 409, "زبون")
    asked = desk.trade(amount="5000", customer_id=desk.customer_id, notes="سبب")
    assert (asked.status_code, asked.json()["status"]) == (201, "pending")
    number = asked.json()["transaction_id"]
    assert desk.balances(desk.employee.user_id) == before
    assert journal(desk, number) == []

    desk.refused(desk.decide(desk.employee, number, "approve"), 403, "صلاحية")
    desk.refused(desk.decide(desk.other, number, "approve"), 404, "غير موجودة")
    desk.refused(desk.decide(desk.manager, number, "cancel"), 403, "صلاحية")
    desk.rate("USD", "ILS", "3.50", "3.70")
    shown = desk.api.get("/exchanges", desk.manager, status="pending").json()
    assert [(e["transaction_id"], D(e["rate"]), D(e["current_rate"])) for e in shown] == [
        (number, D("3.6"), D("3.5"))]

    done = desk.decide(desk.manager, number, "approve", "موافق")
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["reviewed_by_name"]) == (
        "completed", desk.manager.full_name)
    after = desk.balances(desk.employee.user_id)
    assert (after["USD"], after["ILS"]) == (D(105000), D(82000))
    assert desk.balances(desk.manager.user_id)["USD"] == D(100000)
    desk.refused(desk.decide(desk.manager, number, "approve"), 409, "مسبقاً")


def test_value_counts_on_either_side_and_a_manager_needs_no_approval(desk):
    # Pays 4860 USD of ILS for 5000 USD, receives 5000 USD.
    body = {"amount": "5000", "customer_id": desk.customer_id}
    assert desk.trade(**body).json()["status"] == "pending"
    assert desk.trade(**body, user=desk.manager).json()["status"] == "completed"
    assert desk.trade(**{**body, "amount": "4999.99"}).json()["status"] == "completed"


@pytest.mark.parametrize("decision, status", [("reject", "rejected"), ("cancel", "cancelled")])
def test_a_refused_request_moves_nothing(desk, decision, status):
    before = desk.balances(desk.employee.user_id)
    number = desk.trade(amount="6000", customer_id=desk.customer_id).json()["transaction_id"]
    who = desk.manager if decision == "reject" else desk.employee
    done = desk.decide(who, number, decision, "ملاحظة")
    assert (done.json()["status"], done.json()["review_notes"]) == (status, "ملاحظة")
    desk.refused(desk.decide(desk.manager, number, "approve"), 409, "مسبقاً")
    assert desk.balances(desk.employee.user_id) == before


def test_approval_checks_the_cashbox_and_the_employee_again(desk):
    number = desk.trade(amount="6000", customer_id=desk.customer_id).json()["transaction_id"]
    ils = desk.boxes(desk.employee.user_id)["ILS"]
    desk.execute("UPDATE cashboxes SET balance = 5 WHERE cashbox_id = :c", c=ils)
    desk.refused(desk.decide(desk.manager, number, "approve"), 409, "رصيد")
    desk.execute("UPDATE cashboxes SET balance = 90000 WHERE cashbox_id = :c", c=ils)
    desk.execute("UPDATE users SET is_active = false WHERE user_id = :u",
                 u=desk.employee.user_id)
    desk.refused(desk.decide(desk.manager, number, "approve"), 409, "معطّل")
    assert desk.decide(desk.manager, number, "reject").json()["status"] == "rejected"


def test_employees_see_their_own_exchanges_only(desk):
    number = desk.trade().json()["transaction_id"]
    colleague = desk.user(desk.add_employee(desk.employee.branch_id))

    def seen(user):
        return [e["transaction_id"] for e in desk.api.get("/exchanges", user).json()]

    assert seen(desk.employee) == seen(desk.manager) == [number]
    assert seen(colleague) == seen(desk.other) == []


def test_a_key_trades_once(desk):
    key = uuid4()
    first, again = desk.trade(key=key), desk.trade(key=key)
    assert (first.status_code, again.json()) == (201, first.json())
    assert desk.trade(key=key, rate="3.6000").json() == first.json()
    conflict = desk.trade(key=key, amount="200")
    assert (conflict.status_code, conflict.headers["idempotency-status"]) == (409, "conflict")
    assert desk.trade(key=key, user=desk.manager).status_code == 409
    assert desk.exchanges() == 1
    assert desk.api("/exchanges", {}, desk.employee, None).status_code == 422


def concurrently(*calls):
    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result() for f in [pool.submit(call) for call in calls]]


def sql_trade(desk, key, amount):
    """As the service does it, because the test client has one user at a time."""
    from app.schemas.exchange import ExchangeCreate
    from app.services import exchange_service

    data = ExchangeCreate(
        operation="buy", base_currency_id=desk.currencies["USD"],
        quote_currency_id=desk.currencies["ILS"], base_amount=amount,
        quote_amount=D(amount) * D("3.6"), rate="3.6")
    with desk.Session() as db:
        try:
            return exchange_service.create_exchange(
                db, actor=desk.employee, data=data, idempotency_key=key)["transaction_id"]
        except exchange_service.ExchangeRefused as refusal:
            return str(refusal)


def test_concurrent_exchanges(desk):
    key = uuid4()
    assert len(set(concurrently(*[lambda: sql_trade(desk, key, 10)] * 4))) == 1
    assert desk.exchanges() == 1
    # 1000 ILS pay for two of these four exchanges.
    desk.execute("UPDATE cashboxes SET balance = 1000 WHERE cashbox_id = :c",
                 c=desk.boxes(desk.employee.user_id)["ILS"])
    results = concurrently(*[lambda: sql_trade(desk, uuid4(), 100)] * 4)
    assert sorted(isinstance(r, int) for r in results) == [False, False, True, True]
    assert desk.balances(desk.employee.user_id)["ILS"] == D(280)


def test_concurrent_decisions_settle_once(desk):
    from app.services import exchange_service

    number = desk.trade(amount="5000", customer_id=desk.customer_id).json()["transaction_id"]

    def decide(actor, decision):
        with desk.Session() as db:
            try:
                return exchange_service.decide_exchange(
                    db, actor=actor, transaction_id=number, decision=decision,
                    notes=None)["status"]
            except exchange_service.ExchangeRefused:
                return "refused"

    results = concurrently(lambda: decide(desk.manager, "approve"),
                           lambda: decide(desk.employee, "cancel"),
                           lambda: decide(desk.manager, "approve"))
    assert results.count("refused") == 2
    settled = next(r for r in results if r != "refused")
    moved = desk.balances(desk.employee.user_id)["USD"] - 100000
    assert (settled, moved) in (("completed", 5000), ("cancelled", 0))


CALL = """SELECT finex_api_create_exchange('buy', 'quick', :usd, :ils, {amount}, {quote},
                                           {rate}, NULL, NULL)"""


@pytest.mark.parametrize("amount, quote, rate", [
    ("'NaN'", "'NaN'", "3.6"), ("1", "'NaN'", "'NaN'"), ("'Infinity'", "'Infinity'", "3.6"),
    ("-1", "-3.6", "3.6"), ("0", "0", "3.6"), ("0.001", "0.0036", "3.6"),
    ("NULL", "3.6", "3.6"), ("1", "3.6", "NULL")])
def test_sql_refuses_impossible_numbers(desk, amount, quote, rate):
    with desk.Session() as db, pytest.raises(Exception, match="invalid_exchange"):
        act_as(db, desk.employee.user_id)
        db.execute(text(CALL.format(amount=amount, quote=quote, rate=rate)),
                   {"usd": desk.currencies["USD"], "ils": desk.currencies["ILS"]})


def test_the_api_account_needs_the_proof_and_cannot_write_the_tables(desk):
    if desk.Session.kw["bind"].url.username == "postgres":
        pytest.skip("FINEX_TEST_APP_DB_URL does not name a restricted account")
    pair = {"usd": desk.currencies["USD"], "ils": desk.currencies["ILS"]}
    for sql, values in (
        (CALL.format(amount=1, quote=3.6, rate=3.6), pair),
        ("SELECT finex_api_decide_exchange(1, 'approve', NULL)", {}),
        ("UPDATE transactions SET transaction_status = 'approved'", {}),
        ("UPDATE approvals SET approval_status = 'approved'", {}),
        ("UPDATE system_settings SET setting_value = '1'", {}),
        ("INSERT INTO approvals (transaction_id, requested_by) VALUES (1, 1)", {}),
        ("SELECT post_exchange_transaction(1)", {}),
    ):
        with desk.Session() as db, pytest.raises(Exception, match="42501|denied|Not authorized"):
            db.execute(text(sql), values)


def test_the_api_account_cannot_post_an_exchange_itself(desk):
    number = desk.trade(amount="5000", customer_id=desk.customer_id).json()["transaction_id"]
    with desk.Session() as db, pytest.raises(Exception, match="permission denied"):
        db.execute(text("SELECT api_post_exchange(:u, :t)"),
                   {"u": desk.manager.user_id, "t": number})


def test_managers_set_the_margin_and_its_history_is_kept(desk):
    options = desk.api.get("/exchanges/options", desk.employee).json()
    assert D(options["approval_threshold_usd"]) == 5000
    rate = next(r for r in options["rates"]
                if r["base_currency_id"] == desk.currencies["USD"]
                and r["quote_currency_id"] == desk.currencies["ILS"])
    assert {c["currency_code"] for c in options["currencies"]} == {"USD", "ILS", "JOD", "EUR"}

    from app.schemas.exchange_rate import ExchangeRateUpdate
    from app.services import exchange_rate_service

    with desk.Session() as db:
        exchange_rate_service.update_exchange_rate(
            db, rate["rate_id"], ExchangeRateUpdate(margin_percent="2.5"),
            desk.manager.user_id)
        latest = exchange_rate_service.list_exchange_rate_history(db, rate["rate_id"])[0]
        assert (latest.old_margin_percent, latest.new_margin_percent) == (D(0), D("2.5"))
    for margin in ("5.01", "-1"):
        with pytest.raises(ValueError):
            ExchangeRateUpdate(margin_percent=margin)


def test_a_closed_cashbox_exchanges_nothing(desk):
    shift = desk.api.get("/cashboxes/shift", desk.employee).json()
    closed = desk.api("/cashboxes/closings", {"counts": [
        {"currency_id": c["currency_id"], "expected": c["expected"], "counted": c["expected"]}
        for c in shift["currencies"]]}, desk.employee, None)
    assert closed.status_code == 201, closed.text
    desk.refused(desk.trade(), 409, "الصندوق مغلق")
    assert desk.exchanges() == 0
    desk.api(f"/cashboxes/closings/{closed.json()['closing_id']}/reopen", {}, desk.employee, None)
    assert desk.trade().status_code == 201
