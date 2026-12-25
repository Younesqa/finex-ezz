"""PostgreSQL tests of migration a7c4e1f9b268: the balance sheet and the income statement
of the reader's own branch, over HTTP and with SQL as the login of the API."""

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
SHEET, INCOME = "/api/reports/balance-sheet", "/api/reports/income-statement"
CALL = "SELECT count(*) FROM finex_api_branch_accounts(:u, NULL, NULL)"


@pytest.fixture
def books(desk):  # noqa: F811
    """[desk] with both statements; every sheet that is read must balance."""
    def amounts(rows):
        return {row["account_code"]: D(row["amount_usd"]) for row in rows}

    def sheet(user=None, **params):
        response = desk.api.get(SHEET, user or desk.manager, **params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert D(body["difference"]) == 0
        assert D(body["total_assets"]) == sum(amounts(body["assets"]).values())
        assert D(body["total_liabilities"]) == sum(amounts(body["liabilities"]).values())
        assert D(body["total_equity"]) == (
            sum(amounts(body["equity"]).values()) + D(body["accumulated_result"]))
        body["codes"] = {
            code: amount for kind in ("assets", "liabilities", "equity")
            for code, amount in amounts(body[kind]).items() if amount}
        return body

    def income(start, end, user=None):
        response = desk.api.get(INCOME, user or desk.manager,
                                created_from=start.isoformat(), created_to=end.isoformat())
        assert response.status_code == 200, response.text
        body = response.json()
        body["codes"] = {code: amount for kind in ("revenue", "expenses")
                         for code, amount in amounts(body[kind]).items() if amount}
        return body

    def capital(user, amount="1000.00"):
        response = deposit(desk.api, user, desk.boxes(user.user_id)["USD"], amount)
        assert response.status_code == 200, response.text

    desk.sheet, desk.income, desk.capital = sheet, income, capital
    desk.now = lambda: desk.scalar("SELECT clock_timestamp()")
    return desk


def grant(books, value=True):
    books.execute("UPDATE users SET can_view_financial_reports = :v WHERE user_id = :u",
                  v=value, u=books.employee.user_id)
    return books.user(books.employee.user_id)


def test_a_branch_without_entries_is_all_zero(books):
    sheet = books.sheet()
    assert sheet["branch_name"] == books.scalar(
        "SELECT branch_name FROM branches WHERE branch_id = :b", b=books.manager.branch_id)
    assert sheet["codes"] == {}
    listed = {row["account_code"] for kind in ("assets", "liabilities", "equity")
              for row in sheet[kind]}
    # The accounts themselves, without the headings of the chart.
    assert {"1100", "2100", "3100"} <= listed and not listed & {"1000", "2000", "3000"}


def test_capital_and_an_exchange_loss_and_gain(books):
    start = books.now()
    books.capital(books.manager)
    assert books.trade("buy", rate="3.60").status_code == 201      # gains 2.80
    assert books.trade("sell", rate="3.70").status_code == 201     # loses 0.10
    sheet = books.sheet()
    assert sheet["codes"] == {"1100": D("1002.7"), "3100": D(1000)}
    assert D(sheet["accumulated_result"]) == D("2.7")
    income = books.income(start, books.now())
    assert income["codes"] == {"4100": D("2.8"), "5500": D("0.1")}
    assert (D(income["total_revenue"]), D(income["total_expenses"]),
            D(income["net_result"])) == (D("2.8"), D("0.1"), D("2.7"))


def test_a_transfer_between_branches(books):
    """The sender owes what it collected, the payer is owed what it paid. Together: zero."""
    transfer = approved_transfer(books)
    assert books.sheet()["codes"] == {"1100": D("102.5"), "2100": D(100)}
    assert books.sheet(books.other)["codes"] == {}
    payout(books, transfer, uuid4())
    sender, payer = books.sheet(), books.sheet(books.other)
    assert sender["codes"] == {"1100": D("102.5"), "2100": D(100)}
    assert D(sender["accumulated_result"]) == D("2.5")
    assert payer["codes"] == {"1100": D(-100), "2100": D(-100)}
    assert D(payer["accumulated_result"]) == 0


def test_no_branch_sees_the_money_of_another(books):
    start = books.now()
    books.capital(books.manager, "4321.00")
    assert books.trade("buy", rate="3.60").status_code == 201
    assert books.sheet(books.other)["codes"] == {}
    assert books.income(start, books.now(), books.other)["codes"] == {}
    # A branch in the request is not even looked at.
    body = books.sheet(books.other, branch_id=books.manager.branch_id)
    assert body["codes"] == {} and "4321" not in str(body)


def test_periods_include_the_start_and_exclude_the_end(books):
    first = books.now()
    assert books.trade("buy", rate="3.60").status_code == 201
    second = books.now()
    assert books.trade("buy", rate="3.60").status_code == 201
    end = books.now()
    assert books.income(first, second)["codes"] == {"4100": D("2.8")}
    assert books.income(first, end)["codes"] == {"4100": D("5.6")}
    assert books.income(end, end + timedelta(days=1))["codes"] == {}
    assert D(books.sheet(as_of=second.isoformat())["accumulated_result"]) == D("2.8")
    assert D(books.sheet(as_of=first.isoformat())["accumulated_result"]) == 0
    posted = books.scalar("SELECT min(entry_date) FROM journal_entries WHERE branch_id = :b",
                          b=books.manager.branch_id)
    assert books.income(first, posted)["codes"] == {}
    assert books.income(posted, second)["codes"] == {"4100": D("2.8")}


def test_drafts_do_not_count(books):
    books.execute(
        """WITH e AS (INSERT INTO journal_entries (entry_number, branch_id, entry_status)
                      VALUES (:n, :b, 'draft') RETURNING entry_id)
           INSERT INTO journal_entry_lines (entry_id, account_id, currency_id, debit, debit_usd)
           SELECT entry_id, (SELECT account_id FROM accounts WHERE account_code = '1100'),
                  :c, 77, 77 FROM e""",
        n=f"CBX-{uuid4().hex.upper()}", b=books.manager.branch_id, c=books.currencies["USD"])
    assert books.sheet()["codes"] == {}


def test_an_employee_needs_the_permission(books):
    books.capital(books.manager)
    now = books.now()
    period = {"created_from": (now - timedelta(days=1)).isoformat(),
              "created_to": now.isoformat()}
    plain = books.user(books.employee.user_id)
    assert books.api.get(SHEET, plain).status_code == 403
    assert books.api.get(INCOME, plain, **period).status_code == 403
    allowed = grant(books)
    assert books.sheet(allowed)["codes"] == books.sheet()["codes"] != {}
    # The database asks again: here the API still believes in the permission.
    grant(books, False)
    assert books.api.get(SHEET, allowed).status_code == 403


def test_refused_dates(books):
    now = books.now()
    same = {"created_from": now.isoformat(), "created_to": now.isoformat()}
    refused = books.api.get(INCOME, books.manager, **same)
    assert refused.status_code == 400 and "تاريخ البداية" in refused.json()["detail"]
    assert books.api.get(INCOME, books.manager).status_code == 422
    # Without a time zone the moment would be a guess.
    assert books.api.get(SHEET, books.manager,
                         as_of="2026-12-01T00:00:00").status_code == 422


def test_sql_needs_the_proof_and_reads_no_table(books):
    def refused(sql, actor=None, **params):
        with books.Session() as db, pytest.raises(DBAPIError) as error:
            if actor:
                act_as(db, actor.user_id)
            db.execute(text(sql), params)
        assert error.value.orig.sqlstate == "42501"

    boss = books.manager.user_id
    refused(CALL, u=boss)
    refused(CALL, books.other, u=boss)
    refused(CALL, books.employee, u=boss)
    refused(CALL, books.employee, u=books.employee.user_id)
    for name in ("journal_entries", "journal_entry_lines", "v_finex_trial_balance_usd",
                 "v_finex_balance_sheet_usd", "v_finex_income_statement_usd"):
        refused(f"SELECT * FROM {name}", books.manager)
    assert books.scalar(
        """SELECT count(*) FROM pg_proc p, aclexplode(p.proacl) a
           WHERE p.proname = 'finex_api_branch_accounts' AND a.grantee = 0""") == 0


def test_without_the_migration_only_the_statements_are_missing(books, engine):  # noqa: F811
    rename = "ALTER FUNCTION {}(integer, timestamptz, timestamptz) RENAME TO {}"
    books.execute(rename.format("finex_api_branch_accounts", "hidden_accounts"))
    try:
        response = books.api.get(SHEET, books.manager)
        assert response.status_code == 503 and "غير مفعّلة" in response.json()["detail"]
        assert books.api.get("/cashboxes/balances", books.manager).status_code == 200
    finally:
        books.execute(rename.format("hidden_accounts", "finex_api_branch_accounts"))
