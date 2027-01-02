"""PostgreSQL tests of migration a7e2b9d5c413: the capital of a branch and the voiding of a
deposit, over HTTP and with SQL as the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from tests.test_attendance_postgres import _alembic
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
URL = "/api/capital"
REVISION, PREVIOUS = "a7e2b9d5c413", "f8c4d1a9e362"


@pytest.fixture
def owner(till, engine):  # noqa: F811
    """[till]: its cashboxes were filled with capital. Every test ends with books that agree."""
    branch = till.manager.branch_id

    def vault(code="USD", field="cashbox_id"):
        return till.scalar(f"""SELECT {field} FROM cashboxes WHERE branch_id = :b
                               AND user_id IS NULL AND currency_id = :c""",
                           b=branch, c=till.currencies[code])

    def put(amount="1000.00", code="USD", box=None):
        response = deposit(till.api, till.manager, box or vault(code), amount)
        assert response.status_code == 200, response.text
        return till.scalar("SELECT max(entry_id) FROM journal_entries WHERE branch_id = :b",
                           b=branch)

    def capital(user=None, **params):
        response = till.api.get(URL, user or till.manager, **params)
        assert response.status_code == 200, response.text
        return response.json()

    def total(code="USD"):
        return {t["currency_code"]: D(t["amount"]) for t in capital()["totals"]}[code]

    def void(entry, reason="مبلغ خطأ", user=None):
        return till.api(f"{URL}/{entry}/void", {"reason": reason}, user or till.manager, None)

    till.vault, till.put, till.capital = vault, put, capital
    till.total, till.void = total, void
    yield till
    # The capital shown is the one in the books.
    for code, currency in till.currencies.items():
        assert total(code) == till.scalar(
            """SELECT coalesce(sum(l.credit - l.debit), 0) FROM journal_entry_lines l
               JOIN accounts a USING (account_id) JOIN journal_entries j USING (entry_id)
               WHERE a.account_code = '3100' AND j.branch_id = :b AND l.currency_id = :c""",
            b=branch, c=currency)
    sheet = till.api.get("/api/reports/balance-sheet", till.manager).json()
    assert D(sheet["difference"]) == 0
    # Other tests take copies of this database back, which is refused with such rows.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM capital_voids"))


def test_the_capital_of_the_branch(owner):
    before = owner.total("ILS")
    entry = owner.put("2500.50", "ILS")
    assert owner.total("ILS") == before + D("2500.50")
    shown = owner.capital(limit=1)["deposits"]
    assert len(shown) == 1
    assert (shown[0]["entry_id"], shown[0]["cashbox_owner"], shown[0]["currency_code"],
            D(shown[0]["amount"]), shown[0]["void_reason"]) == (
        entry, None, "ILS", D("2500.50"), None)
    assert shown[0]["performed_by"] == owner.manager.full_name
    # A deposit into the cashbox of an employee names them.
    owner.put("5.00", box=owner.boxes(owner.employee.user_id)["USD"])
    assert owner.capital(limit=1)["deposits"][0]["cashbox_owner"] == owner.employee.full_name
    assert entry not in [d["entry_id"] for d in owner.capital(owner.other)["deposits"]]
    assert owner.capital(skip=1, limit=1)["deposits"][0]["entry_id"] == entry


def test_what_is_not_capital_is_not_shown(owner):
    """Never committed: with such rows, other tests could not take copies of this database
    back to versions without them."""
    owner.put("10.00")
    values = {"u": owner.manager.user_id, "c": owner.customer_id,
              "usd": owner.currencies["USD"],
              "box": owner.boxes(owner.employee.user_id)["USD"]}
    read = "SELECT totals::text, deposits::text FROM finex_api_capital(:u, NULL, 0, 100)"
    with owner.Session() as db:
        act_as(db, owner.manager.user_id)
        before = db.execute(text(read), values).one()
        db.execute(text("""SELECT finex_api_post_customer_voucher(
            :u, :c, 'customer_deposit', :usd, 70, gen_random_uuid(), NULL)"""), values)
        opening = db.scalar(text("""SELECT finex_api_post_opening_balance(
            :u, :box, NULL, NULL, 30, NULL)"""), values)
        assert db.execute(text(read), values).one() == before
        with pytest.raises(DBAPIError, match="غير موجود"):
            db.execute(text("SELECT finex_api_void_capital(:u, :e, 'reason')"),
                       {**values, "e": opening})
        db.rollback()


def test_voiding_takes_the_cash_out_of_the_vault(owner):
    start, cash = owner.total("ILS"), owner.vault("ILS", "balance")
    entry = owner.put("400.00", "ILS")
    first, again = owner.void(entry), owner.void(entry)
    assert (first.status_code, again.status_code) == (200, 200), first.text
    assert first.json() == again.json() and first.json()["void_reason"] == "مبلغ خطأ"
    assert owner.total("ILS") == start and owner.vault("ILS", "balance") == cash
    owner.refused(owner.void(entry, "سبب آخر"), 409, "من قبل")
    (undo,) = owner.vouchers(owner.manager, kind="capital_void")
    assert (undo["voids_entry_id"], undo["description"], undo["void_reason"]) == (
        entry, "مبلغ خطأ", None)
    assert undo["movements"] == [
        {"is_deposit": False, "amount": "400.00", "currency_code": "ILS"}]
    assert owner.lines(undo["entry_id"]) == [
        ("1100", D(0), D(400), D(0), D(108)), ("3100", D(400), D(0), D(108), D(0))]
    (voided,) = owner.vouchers(owner.manager, entry_id=entry)
    assert (voided["kind"], voided["void_reason"]) == ("capital", "مبلغ خطأ")
    # A voiding cannot be voided.
    owner.refused(owner.void(undo["entry_id"]), 404, "غير موجود")


def test_it_leaves_the_cashbox_that_received_it(owner):
    before = owner.balances(owner.employee.user_id)
    entry = owner.put("80.00", box=owner.boxes(owner.employee.user_id)["USD"])
    assert owner.void(entry).status_code == 200
    assert owner.balances(owner.employee.user_id) == before


def test_what_was_used_cannot_be_voided(owner):
    entry = owner.put("300.00")
    sent = owner.api("/cashboxes/vault/requests", {
        "direction": "from_vault", "currency_id": owner.currencies["USD"], "amount": "0.01"},
        owner.manager, uuid4())
    assert sent.status_code in (200, 201), sent.text
    left = owner.vault(field="balance")
    owner.refused(owner.void(entry), 409, "استُعمل جزء من المبلغ")
    assert owner.vault(field="balance") == left
    owner.put("0.01")
    assert owner.void(entry).status_code == 200


def test_who_may(owner):
    entry = owner.put()
    assert owner.api.get(URL, owner.employee).status_code == 403
    assert owner.void(entry, user=owner.employee).status_code == 403
    owner.refused(owner.void(entry, user=owner.other), 404, "غير موجود")
    assert owner.void(entry, " لا ").status_code == 422
    with owner.Session() as db:
        for statement in ("SELECT * FROM finex_api_capital(:u, NULL, 0, 10)",
                          "SELECT finex_api_void_capital(:u, 1, 'reason')"):
            for actor, claimed in ((None, owner.manager), (owner.employee, owner.manager),
                                   (owner.employee, owner.employee)):
                if actor:
                    act_as(db, actor.user_id)
                with pytest.raises(DBAPIError) as error:
                    db.execute(text(statement), {"u": claimed.user_id})
                assert error.value.orig.sqlstate == "42501"
                db.rollback()
        for forbidden in ("SELECT * FROM capital_voids",
                          "SELECT * FROM finex_private.capital_deposits(1)"):
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(forbidden))
            db.rollback()


def test_voided_once_at_the_same_time(owner):
    before = owner.vault(field="balance")
    owner.put("500.00")
    entry = owner.put("500.00")
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: owner.void(entry).status_code, range(6)))
    assert codes == [200] * 6 and owner.vault(field="balance") == before + 500


def test_the_migration_down_and_up(owner, engine, app_engine):  # noqa: F811
    assert owner.void(owner.put()).status_code == 200
    engine.dispose()
    app_engine.dispose()
    name = f"finex_capital_test_{uuid4().hex[:8]}"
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
        _alembic(url, "downgrade", PREVIOUS, fails="there are voided capital deposits")
        with copy.begin() as conn:
            conn.execute(text("DELETE FROM capital_voids"))
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "capital_void" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert functions() == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
