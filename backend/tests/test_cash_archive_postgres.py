"""PostgreSQL tests of migration b6d3f9a1e728: every cash movement of a branch in one list."""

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
    engine,
    env,
    pytestmark,
)
from tests.test_vouchers_postgres import till  # noqa: F401

D = Decimal
URL = "/api/cash-archive"


@pytest.fixture
def archive(till):  # noqa: F811
    def read(user=None, **params):
        response = till.api.get(URL, user or till.manager, **params)
        assert response.status_code == 200, response.text
        return response.json()

    def expense(amount="12.50"):
        response = till.api("/api/expenses", {
            "category_code": till.scalar(
                "SELECT category_code FROM expense_categories WHERE NOT is_tax LIMIT 1"),
            "currency_id": till.currencies["USD"], "amount": amount,
            "description": "قرطاسية"}, till.employee, uuid4())
        assert response.status_code == 201, response.text
        return response.json()["entry_id"]

    till.read, till.expense = read, expense
    till.vault_id = till.scalar(
        """SELECT cashbox_id FROM cashboxes WHERE branch_id = :b AND user_id IS NULL
           AND currency_id = :c""", b=till.manager.branch_id, c=till.currencies["USD"])
    return till


def test_everything_that_moved_cash_in_the_branch(archive):
    branch = archive.manager.branch_id
    assert deposit(archive.api, archive.manager, archive.vault_id).status_code == 200
    entry = archive.expense()
    shown = archive.read(limit=100)
    assert shown["movement_count"] == archive.scalar(
        """SELECT count(*) FROM cashbox_transactions JOIN cashboxes USING (cashbox_id)
           WHERE branch_id = :b""", b=branch)
    for total in shown["totals"]:
        for name, kind in (("total_in", "deposit"), ("total_out", "withdrawal")):
            assert D(total[name]) == archive.scalar(
                """SELECT coalesce(sum(t.amount), 0) FROM cashbox_transactions t
                   JOIN cashboxes USING (cashbox_id) JOIN currencies USING (currency_id)
                   WHERE branch_id = :b AND currency_code = :c AND t.transaction_type = :k""",
                b=branch, c=total["currency_code"], k=kind)
    paid, capital = shown["movements"][:2]
    assert (paid["entry_id"], paid["kind"], paid["is_deposit"], paid["amount"],
            paid["currency_code"], paid["cashbox_owner"], paid["performed_by"]) == (
        entry, "expense", False, "12.50", "USD",
        archive.employee.full_name, archive.employee.full_name)
    assert "قرطاسية" in paid["description"] and paid["category_name"]
    assert (capital["kind"], capital["cashbox_owner"], capital["performed_by"]) == (
        "capital", None, archive.manager.full_name)
    # It says the same as the list of vouchers.
    (voucher,) = archive.vouchers(archive.manager, entry_id=entry)
    assert {k: paid[k] for k in ("kind", "category_name", "description", "void_reason")} == {
        k: voucher[k] for k in ("kind", "category_name", "description", "void_reason")}


def test_a_voided_expense_and_its_opposite(archive):
    entry = archive.expense()
    response = archive.api(f"/api/expenses/{entry}/void", {"reason": "مبلغ خطأ"},
                           archive.manager, None)
    assert response.status_code == 200, response.text
    undo, paid = archive.read(limit=2)["movements"]
    assert (undo["kind"], undo["voids_entry_id"], undo["is_deposit"]) == (
        "expense_void", entry, True)
    assert (paid["entry_id"], paid["void_reason"]) == (entry, "مبلغ خطأ")


def test_the_filters(archive):
    archive.expense()
    assert deposit(archive.api, archive.manager, archive.vault_id, "77.00").status_code == 200
    everything = archive.read(limit=100)
    vault = archive.read(vault=True)
    assert vault["movements"] and not [m for m in vault["movements"] if m["cashbox_owner"]]
    user = archive.employee.user_id
    own = archive.read(user_id=user, limit=100)
    assert own["movement_count"] == archive.scalar(
        """SELECT count(*) FROM cashbox_transactions JOIN cashboxes USING (cashbox_id)
           WHERE cashboxes.user_id = :u""", u=user)
    assert {"user_id": user, "full_name": archive.employee.full_name} in own["owners"]
    out = archive.read(user_id=user, type="withdrawal", currency_code="USD")
    assert {(m["is_deposit"], m["currency_code"]) for m in out["movements"]} == {(False, "USD")}
    (total,) = out["totals"]
    assert D(total["total_in"]) == 0 and D(total["total_out"]) == sum(
        D(m["amount"]) for m in out["movements"])
    # Totals are of the filter, not of the page.
    page = archive.read(skip=1, limit=1)
    assert page["movements"] == everything["movements"][1:2]
    assert page["totals"] == everything["totals"]
    newest = archive.scalar("SELECT max(created_at) FROM cashbox_transactions")
    later = newest + timedelta(seconds=1)
    empty = archive.read(created_from=later.isoformat())
    assert (empty["movement_count"], empty["totals"], empty["movements"]) == (0, [], [])
    assert archive.read(created_to=later.isoformat(), limit=100) == everything
    assert archive.read(created_to=newest.isoformat())["movement_count"] < (
        everything["movement_count"])


def test_who_may(archive):
    entry = archive.expense()
    assert archive.api.get(URL, archive.employee).status_code == 403
    other = archive.read(archive.other, limit=100)
    assert entry not in [m["entry_id"] for m in other["movements"]]
    assert archive.read(archive.other, user_id=archive.employee.user_id)["movement_count"] == 0
    assert archive.api.get(URL, archive.manager, currency_code="XXX").status_code == 422
    with archive.Session() as db:
        for actor, claimed in ((None, archive.manager), (archive.employee, archive.manager),
                               (archive.employee, archive.employee)):
            if actor:
                act_as(db, actor.user_id)
            with pytest.raises(DBAPIError) as error:
                db.execute(text("""SELECT * FROM finex_api_cash_archive(
                    :u, NULL, false, NULL, NULL, NULL, NULL, 0, 10)"""),
                    {"u": claimed.user_id})
            assert error.value.orig.sqlstate == "42501"
            db.rollback()
