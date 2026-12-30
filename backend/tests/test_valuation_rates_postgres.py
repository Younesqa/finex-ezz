"""PostgreSQL tests: official valuation rates, and branch isolation inside the database.

Uses the databases and fixtures of test_transfer_idempotency_postgres.py. Every rate
here is invented for the test database.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.permissions import PERMISSION_FIELDS
from app.core.db_actor import act_as
from tests.test_employee_cashboxes_postgres import (  # noqa: F401
    CURRENCIES,
    api,
    app_engine,
    deposit,
    engine,
    env,
    issue,
    pytestmark,
    staff,
)

FOREIGN = ("ILS", "JOD", "EUR")


@pytest.fixture
def market(staff, engine):  # noqa: F811
    """No currency but USD has a rate. sender and receiver manage two branches."""
    # Rates belong to branches, and both branches are new: neither has a rate.
    staff.rate_count = lambda: staff.scalar(
        "SELECT count(*) FROM accounting_valuation_rates WHERE branch_id IN (:s, :r)",
        s=staff.sender.branch_id, r=staff.receiver.branch_id)
    staff.manager = staff.user(staff.sender.user_id)
    staff.other = staff.user(staff.receiver.user_id)
    return staff


def add_rate(env, api, code, rate, *, user=None, **fields):  # noqa: F811
    body = {"currency_id": env.currencies[code], "usd_per_unit": rate,
            "approval_source": "Board decision 1", **fields}
    return api("/valuation-rates", body, user or env.manager, None)


def try_transfer(env, api, code):  # noqa: F811
    return api("/transfers", {**env.payload, "currency_id": env.currencies[code]},
               env.manager, uuid4())


def enabled(env, api, user=None):  # noqa: F811
    body = api.get("/cashboxes/balances", user or env.manager).json()
    return {b["currency_code"]: b["accounting_enabled"] for b in body["balances"]}


@pytest.mark.parametrize("code", FOREIGN)
def test_no_operation_without_a_rate_then_success_with_one(market, api, code):  # noqa: F811
    env = market
    box = env.boxes(env.manager.user_id)[code]
    env.execute("UPDATE cashboxes SET balance = 70 WHERE cashbox_id = :b", b=box)

    assert enabled(env, api) == {c: c == "USD" for c in CURRENCIES}
    message = f"No accounting valuation rate for currency {code}"
    for response in (try_transfer(env, api, code), deposit(api, env.manager, box, "10")):
        assert (response.status_code, response.json()["detail"]) == (400, message)
    # The balance stays visible.
    assert env.balances(env.manager.user_id)[code] == 70
    assert env.scalar("SELECT count(*) FROM cashbox_transactions WHERE cashbox_id = :b", b=box) == 0
    assert try_transfer(env, api, "USD").status_code == 201

    added = add_rate(env, api, code, "0.27000001", notes="n")
    assert added.status_code == 201, added.text
    rate = added.json()["rates"][0]
    assert (rate["currency_code"], rate["base_currency_code"], rate["approval_source"],
            rate["created_by_name"], rate["status"]) == (
        code, "USD", "Board decision 1", env.manager.full_name, "current")
    assert Decimal(rate["usd_per_unit"]) == Decimal("0.27000001")
    assert rate["created_at"] and rate["effective_at"]

    assert enabled(env, api) == {c: c in ("USD", code) for c in CURRENCIES}
    # The rate is the sender branch's; the receiving branch is still without one.
    assert enabled(env, api, env.other) == {c: c == "USD" for c in CURRENCIES}
    assert {c["currency_code"]: c["available"] for c in
            api.get("/transfers/currencies", env.other).json()}[code] is False
    transfer = issue(env, api, env.manager, code)
    collected = api(f"/transfers/{transfer['transaction_id']}/collect",
                    {"cashbox_id": box}, env.manager, uuid4())
    assert collected.status_code == 200, collected.text
    assert deposit(api, env.manager, box, "10").status_code == 200
    assert env.rows(
        """SELECT DISTINCT l.exchange_rate, e.entry_status,
                  (SELECT sum(debit) = sum(credit) AND sum(debit_usd) = sum(credit_usd)
                   FROM journal_entry_lines x WHERE x.entry_id = e.entry_id)
           FROM journal_entries e JOIN journal_entry_lines l USING (entry_id)
           WHERE e.created_by = :u""", u=env.manager.user_id,
    ) == [(Decimal("0.27000001"), "posted", True)]


def test_a_new_rate_leaves_the_past_alone(market, api):  # noqa: F811
    env = market
    box = env.boxes(env.manager.user_id)["ILS"]
    assert add_rate(env, api, "ILS", "0.25").status_code == 201
    old = issue(env, api, env.manager, "ILS", to=env.manager.branch_id)
    path = f"/transfers/{old['transaction_id']}"
    assert api(f"{path}/collect", {"cashbox_id": box}, env.manager, uuid4()).status_code == 200

    def history():
        return env.rows(
            """SELECT e.entry_id, e.entry_status, l.* FROM journal_entries e
               JOIN journal_entry_lines l USING (entry_id)
               WHERE e.created_by = :u ORDER BY l.line_id""", u=env.manager.user_id
        ), env.rows("SELECT * FROM cashboxes WHERE user_id = :u ORDER BY 1",
                    u=env.manager.user_id)

    before = history()
    body = add_rate(env, api, "ILS", "0.30").json()
    assert [r["status"] for r in body["rates"]] == ["current", "superseded"]
    assert history() == before

    # The open transfer is paid at the rate it was issued with, so its liability closes.
    assert api(f"{path}/payout", {"cashbox_id": box}, env.manager, uuid4()).status_code == 200
    assert env.rows(
        """SELECT DISTINCT l.exchange_rate FROM journal_entries e
           JOIN journal_entry_lines l USING (entry_id) WHERE e.transaction_id = :t""",
        t=old["transaction_id"]) == [(Decimal("0.25"),)]
    assert env.scalar(
        """SELECT sum(credit_usd - debit_usd) FROM journal_entries e
           JOIN journal_entry_lines l USING (entry_id) JOIN accounts a USING (account_id)
           WHERE e.transaction_id = :t AND a.account_code = '2100'""",
        t=old["transaction_id"]) == 0
    new = issue(env, api, env.manager, "ILS")
    assert env.scalar("SELECT usd_conversion_rate FROM transactions WHERE transaction_id = :t",
                      t=new["transaction_id"]) == Decimal("0.30")


def test_a_scheduled_rate_waits_and_can_be_cancelled(market, api):  # noqa: F811
    env = market
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    rate = add_rate(env, api, "EUR", "1.1", effective_at=tomorrow).json()["rates"][0]
    assert rate["status"] == "scheduled"
    assert try_transfer(env, api, "EUR").status_code == 400
    assert add_rate(env, api, "EUR", "1.2", effective_at=tomorrow).status_code == 409

    cancel = f"/valuation-rates/{rate['valuation_id']}/cancel"
    cancelled = api(cancel, None, env.manager, None).json()["rates"][0]
    assert (cancelled["status"], cancelled["cancelled_by_name"]) == (
        "cancelled", env.manager.full_name)
    assert api(cancel, None, env.manager, None).status_code == 409
    assert api("/valuation-rates/999999999/cancel", None, env.manager, None).status_code == 404
    assert add_rate(env, api, "EUR", "1.2", effective_at=tomorrow).status_code == 201

    current = add_rate(env, api, "EUR", "1.3").json()["rates"]
    current = next(r for r in current if r["status"] == "current")
    assert api(f"/valuation-rates/{current['valuation_id']}/cancel", None,
               env.manager, None).status_code == 409

    assert env.rows(
        """SELECT action, user_id, new_values->>'usd_per_unit', new_values->>'approval_source',
                  old_values IS NOT NULL
           FROM audit_logs WHERE entity_type = 'accounting_valuation_rate'
             AND entity_id = :r ORDER BY audit_id""", r=rate["valuation_id"],
    ) == [
        ("valuation_rate_added", env.manager.user_id, "1.1000000000", "Board decision 1", False),
        ("valuation_rate_cancelled", env.manager.user_id, "1.1000000000", "Board decision 1", True),
    ]


@pytest.mark.parametrize("change, status", [
    ({"effective_at": "2026-01-01T00:00:00Z"}, 400),
    ({"effective_at": "2099-01-01T00:00:00"}, 422),
    ({"approval_source": "  x  "}, 422),
    ({"usd_per_unit": "0"}, 422),
    ({"usd_per_unit": "0.123456789"}, 422),
    ({"currency": "USD"}, 400),
], ids=["past", "no-timezone", "no-source", "zero", "9-decimals", "base-currency"])
def test_invalid_rates_are_refused(market, api, change, status):  # noqa: F811
    change = dict(change)
    code = change.pop("currency", "ILS")
    response = add_rate(market, api, code, change.pop("usd_per_unit", "1"), **change)
    assert response.status_code == status, response.text
    assert market.rate_count() == 0


def test_only_a_branch_manager_changes_rates(market, api):  # noqa: F811
    env = market
    grants = ", ".join(f"{field} = true" for field in PERMISSION_FIELDS.values())
    env.execute(f"UPDATE users SET {grants} WHERE user_id = :u", u=env.colleague_id)
    employee = env.user(env.colleague_id)
    assert add_rate(env, api, "ILS", "0.27", user=employee).status_code == 403
    # The function refuses even if the API check were skipped.
    with env.Session() as db, pytest.raises(Exception, match="Not authorized"):
        db.execute(text("""SELECT finex_api_add_valuation_rate(
                               :u, :c, 0.27, NULL, 'source', NULL)"""),
                   {"u": env.colleague_id, "c": env.currencies["ILS"]})
    assert env.rate_count() == 0
    # A manager needs no extra grant for the own branch.
    assert env.scalar("SELECT can_manage_exchange_rates FROM users WHERE user_id = :u",
                      u=env.receiver.user_id) is False
    assert add_rate(env, api, "ILS", "0.27", user=env.other).status_code == 201


def test_rates_are_immutable_even_for_the_owner(market, api):  # noqa: F811
    env = market
    rate = add_rate(env, api, "JOD", "1.41").json()["rates"][0]["valuation_id"]
    for sql in ("UPDATE accounting_valuation_rates SET usd_per_unit = 2 WHERE valuation_id = :r",
                "UPDATE accounting_valuation_rates SET notes = 'x' WHERE valuation_id = :r",
                "DELETE FROM accounting_valuation_rates WHERE valuation_id = :r"):
        with pytest.raises(Exception, match="cannot be updated or deleted"):
            env.execute(sql, r=rate)


def test_the_journal_itself_refuses_a_currency_without_a_rate(market, api, engine):  # noqa: F811
    """Covers any future posting path, not only today's functions."""
    env = market
    assert add_rate(env, api, "JOD", "1.41", user=env.other).status_code == 201
    refused = "No accounting valuation rate for currency JOD"
    cases = [  # branch, currency, entry date, error
        (env.sender.branch_id, "USD", None, None),
        (env.sender.branch_id, "JOD", None, refused),  # only the other branch has a rate
        (env.receiver.branch_id, "JOD", None, None),
        (env.receiver.branch_id, "JOD", "2026-01-02T00:00:00Z", refused),  # before the rate
    ]
    for branch, code, entry_date, error in cases:
        with engine.connect() as conn:
            entry = conn.scalar(
                text("""INSERT INTO journal_entries (entry_number, branch_id, created_by,
                                                     entry_date)
                        VALUES (:n, :b, :u, coalesce(CAST(:d AS timestamptz), now()))
                        RETURNING entry_id"""),
                {"n": f"CBX-{uuid4().hex.upper()}", "b": branch,
                 "u": env.sender.user_id, "d": entry_date})
            conn.execute(
                text("""INSERT INTO journal_entry_lines
                            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
                             debit_usd, credit_usd)
                        SELECT :e, account_id, :c, CASE WHEN account_code = '1100' THEN 5 ELSE 0 END,
                               CASE WHEN account_code = '1100' THEN 0 ELSE 5 END, 1,
                               CASE WHEN account_code = '1100' THEN 5 ELSE 0 END,
                               CASE WHEN account_code = '1100' THEN 0 ELSE 5 END
                        FROM accounts WHERE account_code IN ('1100', '3100')"""),
                {"e": entry, "c": env.currencies[code]})
            post = text("UPDATE journal_entries SET entry_status = 'posted' WHERE entry_id = :e")
            if error is None:
                conn.execute(post, {"e": entry})
            else:
                with pytest.raises(Exception, match=error):
                    conn.execute(post, {"e": entry})
            conn.rollback()


def test_branches_never_see_each_others_rates(market, api):  # noqa: F811
    env = market
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert add_rate(env, api, "ILS", "0.25").status_code == 201
    scheduled = add_rate(env, api, "ILS", "0.26", effective_at=tomorrow).json()["rates"][0]
    assert {r["branch_id"] for r in api.get("/valuation-rates", env.manager).json()["rates"]} \
        == {env.sender.branch_id}

    other = api.get("/valuation-rates", env.other).json()
    assert other["rates"] == []
    assert {c["currency_code"]: c["enabled"] for c in other["currencies"]} == {
        c: c == "USD" for c in CURRENCIES}
    # Cancelling another branch's rate: "not found", and the rate stays.
    cancel = f"/valuation-rates/{scheduled['valuation_id']}/cancel"
    assert api(cancel, None, env.other, None).status_code == 404
    # The same moment is free in another branch, with its own value.
    mine = add_rate(env, api, "ILS", "0.31", user=env.other, effective_at=tomorrow).json()
    assert [(r["usd_per_unit"], r["status"]) for r in mine["rates"]] == [
        ("0.3100000000", "scheduled")]
    assert [r["status"] for r in api.get("/valuation-rates", env.manager).json()["rates"]] == [
        "scheduled", "current"]

    # An employee reads the rates the own branch uses now, and changes nothing.
    employee = env.user(env.colleague_id)
    seen = api.get("/valuation-rates", employee).json()
    assert [(r["usd_per_unit"], r["status"]) for r in seen["rates"]] == [
        ("0.2500000000", "current")]
    assert {c["currency_code"]: c["enabled"] for c in seen["currencies"]}["ILS"] is True
    assert api(cancel, None, employee, None).status_code == 403
    assert env.scalar(
        """SELECT array_agg(DISTINCT new_values->>'branch_id') FROM audit_logs
           WHERE entity_type = 'accounting_valuation_rate' AND user_id = :u""",
        u=env.receiver.user_id) == [str(env.receiver.branch_id)]


def test_a_transfer_is_paid_where_the_branch_has_its_own_rate(market, api):  # noqa: F811
    """Issued and collected in a branch with a rate, paid in one that registers its own
    later. The refused payout leaves no trace; the retry pays once."""
    env = market
    assert add_rate(env, api, "ILS", "0.25").status_code == 201
    transfer = issue(env, api, env.manager, "ILS")  # the receiving branch has no rate
    tx = transfer["transaction_id"]
    path = f"/transfers/{tx}"
    assert api(f"{path}/collect", {"cashbox_id": env.boxes(env.manager.user_id)["ILS"]},
               env.manager, uuid4()).status_code == 200
    payer_box = env.boxes(env.receiver.user_id)["ILS"]
    env.execute("UPDATE cashboxes SET balance = 500 WHERE cashbox_id = :b", b=payer_box)

    def effects():
        return (
            env.rows("""SELECT t.transaction_status, d.payout_status, d.payout_branch_id,
                               d.paid_at, t.usd_conversion_rate
                        FROM transactions t JOIN transfer_details d USING (transaction_id)
                        WHERE transaction_id = :t""", t=tx),
            env.rows("SELECT entry_id FROM journal_entries WHERE transaction_id = :t", t=tx),
            env.rows("SELECT cashbox_transaction_id FROM cashbox_transactions"
                     " WHERE transaction_id = :t", t=tx),
            env.rows("SELECT operation_type FROM idempotency_records WHERE resource_id = :t"
                     " ORDER BY created_at", t=tx),
            env.balances(env.receiver.user_id),
        )

    before = effects()
    key = uuid4()
    message = "The paying branch has no official valuation rate for currency ILS"
    for _ in range(2):  # the same request sent again is refused the same way
        refused = api(f"{path}/payout", {"cashbox_id": payer_box}, env.other, key)
        assert (refused.status_code, refused.json()["detail"]) == (400, message)
    assert effects() == before
    assert before[0][0][1] != "paid" and before[0][0][3] is None
    assert before[3] == [("create_transfer",), ("collect_transfer",)]

    assert add_rate(env, api, "ILS", "0.31", user=env.other).status_code == 201
    with ThreadPoolExecutor(4) as pool:  # a retry sent four times pays once
        results = list(pool.map(
            lambda _: api(f"{path}/payout", {"cashbox_id": payer_box}, env.other, key),
            range(4)))
    assert [r.status_code for r in results] == [200] * 4, [r.text for r in results]
    assert len({r.json()["journal_entry_id"] for r in results}) == 1
    again = api(f"{path}/payout", {"cashbox_id": payer_box}, env.other, uuid4())
    assert again.status_code == 400  # already paid: a new key cannot pay twice

    status, entries, movements, records, balances = effects()
    assert status[0][:2] == ("completed", "paid")
    assert status[0][4] == Decimal("0.25")  # the rate frozen at issue is unchanged
    assert len(entries) == 2 and len(movements) == 2
    assert records == [("create_transfer",), ("collect_transfer",), ("payout_transfer",)]
    assert balances["ILS"] == 400
    # Paid at the rate frozen at issue, every entry balances and the liability closes.
    assert env.rows(
        """SELECT DISTINCT l.exchange_rate FROM journal_entries e
           JOIN journal_entry_lines l USING (entry_id) WHERE e.transaction_id = :t""",
        t=tx) == [(Decimal("0.25"),)]
    assert env.rows(
        """SELECT e.entry_status, sum(debit) = sum(credit), sum(debit_usd) = sum(credit_usd)
           FROM journal_entries e JOIN journal_entry_lines l USING (entry_id)
           WHERE e.transaction_id = :t GROUP BY e.entry_id""", t=tx,
    ) == [("posted", True, True)] * 2
    assert env.scalar(
        """SELECT sum(credit_usd - debit_usd) FROM journal_entries e
           JOIN journal_entry_lines l USING (entry_id) JOIN accounts a USING (account_id)
           WHERE e.transaction_id = :t AND a.account_code = '2100'""",
        t=tx) == 0


def test_the_database_isolates_cashboxes_by_branch(staff):  # noqa: F811
    """Calls the functions with the API's own account and the proof of the actor, without
    any API check."""
    env = staff

    def listed(actor, branch):
        with env.Session() as db:
            act_as(db, actor)
            return set(db.scalars(
                text("SELECT DISTINCT user_id FROM finex_api_list_cashboxes(:a, :b)"),
                {"a": actor, "b": branch}))

    def statement(actor, user):
        with env.Session() as db:
            act_as(db, actor)
            return db.execute(
                text("""SELECT currencies FROM finex_api_cashbox_statement(
                            :a, :u, NULL, NULL, NULL, 0, 50)"""),
                {"a": actor, "u": user}).scalar_one()

    manager, other, employee = env.sender.user_id, env.receiver.user_id, env.colleague_id
    assert listed(manager, True) == {manager, employee}
    assert listed(other, True) == {other}
    assert listed(employee, False) == {employee}
    assert len(statement(manager, employee)) == 4
    assert statement(other, employee) is None
    assert statement(manager, other) is None

    for call in (lambda: listed(employee, True), lambda: statement(employee, manager)):
        with pytest.raises(Exception, match="Not authorized"):
            call()
    env.execute("UPDATE users SET is_active = false WHERE user_id = :u", u=manager)
    for call in (lambda: listed(manager, True), lambda: statement(manager, employee)):
        with pytest.raises(Exception, match="Not authorized"):
            call()
