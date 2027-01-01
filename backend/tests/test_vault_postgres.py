"""PostgreSQL tests of the vault of a branch (migration e1a7c4d9b352), over HTTP and with SQL
as the login of the API."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import deposit, rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

REVISION, PREVIOUS = "e1a7c4d9b352", "c8f5a2e6d149"
VAULT, REQUESTS = "/cashboxes/vault", "/cashboxes/vault/requests"


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)
    env.branch = env.manager.branch_id

    def vault(user=None, field="balance"):
        answer = api.get(VAULT, user or env.manager)
        assert answer.status_code == 200, answer.text
        return {b["currency_code"]: b[field] for b in answer.json()["balances"]}

    def fund(amount="1000.00", code="USD"):
        answer = deposit(api, env.manager, vault(field="cashbox_id")[code], amount)
        assert answer.status_code == 200, answer.text

    def ask(direction="from_vault", amount="100.00", code="USD", user=None, key=None,
            notes=None):
        return api(REQUESTS, {"direction": direction, "amount": amount, "notes": notes,
                              "currency_id": env.currencies[code]},
                   user or env.employee, key or uuid4())

    def decide(request, decision="approve", reason=None, user=None):
        return api(f"{REQUESTS}/{request['request_id']}/decision",
                   {"decision": decision, "reason": reason}, user or env.manager, None)

    def listed(user, **params):
        answer = api.get(REQUESTS, user, **params)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def told(request):
        return env.rows(
            """SELECT user_id, notification_type, message, for_managers FROM notifications
               WHERE action_type = 'vault_request' AND action_id = :r
               ORDER BY notification_id""", r=request["request_id"])

    def own(user, code="USD"):
        return env.balances(user.user_id)[code]

    env.vault, env.fund, env.ask, env.decide = vault, fund, ask, decide
    env.listed, env.told, env.own, env.api = listed, told, own, api
    yield env
    # Other tests take copies of this database back to earlier versions.
    env.execute("""UPDATE vault_requests SET status = 'cancelled', decided_by = user_id,
                       decided_at = now() WHERE status = 'pending'""")


def refused(response, status, words=""):
    assert response.status_code == status, response.text
    assert words in str(response.json()["detail"])


def made(response, status=201):
    assert response.status_code == status, response.text
    return response.json()


def test_cash_goes_to_the_employee_and_back(desk):
    desk.fund("1000.00", "ILS")
    request = made(desk.ask(amount="400.00", code="ILS", notes="بداية الوردية"))
    assert (request["status"], request["journal_entry_id"]) == ("pending", None)
    assert desk.vault()["ILS"] == "1000.00" and desk.own(desk.employee, "ILS") == 0
    (row,) = desk.told(request)
    assert row[:2] == (desk.manager.user_id, "vault_request") and row[3] is True
    assert "400.00 ILS" in row[2] and "تغذية" in row[2]

    done = made(desk.decide(request), 200)
    assert done["status"] == "approved"
    assert desk.vault()["ILS"] == "600.00" and desk.own(desk.employee, "ILS") == 400
    assert desk.told(request)[1][:2] == (desk.employee.user_id, "vault_decision")

    # One balanced entry, both sides in the cash account, one movement on each side.
    lines = desk.rows("""SELECT account_code, debit, credit, debit_usd, credit_usd, entry_status
                         FROM journal_entry_lines JOIN accounts USING (account_id)
                         JOIN journal_entries USING (entry_id)
                         WHERE entry_id = :e ORDER BY line_id""", e=done["journal_entry_id"])
    assert lines == [("1100", 400, 0, 108, 0, "posted"), ("1100", 0, 400, 0, 108, "posted")]
    assert desk.rows("""SELECT count(*), sum(CASE transaction_type WHEN 'deposit' THEN amount
                                                  ELSE -amount END)
                        FROM cashbox_journal_links JOIN cashbox_transactions
                            USING (cashbox_transaction_id)
                        WHERE journal_entry_id = :e""", e=done["journal_entry_id"]) == [(2, 0)]

    back = made(desk.ask("to_vault", "150.00", "ILS"))
    made(desk.decide(back), 200)
    assert desk.vault()["ILS"] == "750.00" and desk.own(desk.employee, "ILS") == 250


def test_a_manager_moves_the_own_cash_at_once(desk):
    desk.fund()
    before = desk.own(desk.manager)
    done = made(desk.ask(user=desk.manager, amount="300.00"))
    assert done["status"] == "approved" and desk.told(done) == []
    assert desk.vault()["USD"] == "700.00" and desk.own(desk.manager) == before + 300
    made(desk.ask("to_vault", "300.00", user=desk.manager))
    assert desk.vault()["USD"] == "1000.00" and desk.own(desk.manager) == before
    refused(desk.ask(user=desk.manager, amount="1000.01"), 409, "رصيد الخزنة غير كافٍ")
    assert desk.vault()["USD"] == "1000.00"


def test_missing_cash_stops_it(desk):
    refused(desk.ask("to_vault", "0.01"), 409, "رصيد صندوقك غير كافٍ")
    desk.fund("50.00")
    request = made(desk.ask(amount="50.01"))    # the employee does not learn what is there
    refused(desk.decide(request), 409, "المتاح: 50.00 USD")
    assert desk.listed(desk.manager, status="pending")[0]["request_id"] == request["request_id"]
    refused(desk.ask(amount="1.00"), 409, "لديك طلب مماثل")
    rejected = made(desk.decide(request, "reject", "لا يوجد رصيد كافٍ"), 200)
    assert (rejected["status"], rejected["journal_entry_id"]) == ("rejected", None)
    assert "رفض" in desk.told(request)[1][2]
    refused(desk.decide(request), 409, "مسبقاً")
    made(desk.ask(amount="1.00"))

    # What was in the cashbox when it was asked may be gone.
    desk.execute("UPDATE vault_requests SET status = 'cancelled', decided_by = user_id,"
                 " decided_at = now() WHERE status = 'pending' AND user_id = :u",
                 u=desk.employee.user_id)
    made(desk.decide(made(desk.ask(amount="40.00"))), 200)
    back = made(desk.ask("to_vault", "40.00"))
    made(desk.api("/api/expenses", {"category_code": "rent", "amount": "1.00",
                                    "currency_id": desk.currencies["USD"]},
                  desk.employee, uuid4()))
    refused(desk.decide(back), 409, "رصيد الصندوق غير كافٍ")
    assert desk.own(desk.employee) == 39


def test_who_sees_and_does_what(desk):
    desk.fund()
    request = made(desk.ask())
    for path in (VAULT, f"{VAULT}/statement"):
        refused(desk.api.get(path, desk.employee), 403)
    refused(desk.decide(request, user=desk.employee), 403)
    refused(desk.decide(request, user=desk.other), 404)
    refused(desk.decide(request, "reject"), 400, "السبب مطلوب")
    assert desk.listed(desk.other) == []
    colleague = desk.user(desk.add_employee(desk.branch))
    assert desk.listed(colleague) == []
    cancel = f"{REQUESTS}/{request['request_id']}/cancel"
    for user in (colleague, desk.manager, desk.other):
        refused(desk.api(cancel, {}, user, None), 404)
    assert [r["request_id"] for r in desk.listed(desk.employee)] == [request["request_id"]]
    assert made(desk.api(cancel, {}, desk.employee, None), 200)["status"] == "cancelled"
    refused(desk.decide(request), 409, "مسبقاً")
    assert desk.vault()["USD"] == "1000.00"
    assert set(desk.vault(desk.other).values()) == {"0.00"}

    # Whoever may manage cashboxes reads the vault, but does not decide.
    desk.execute("UPDATE users SET can_manage_cashboxes = true WHERE user_id = :u",
                 u=colleague.user_id)
    colleague = desk.user(colleague.user_id)
    assert desk.vault(colleague)["USD"] == "1000.00"
    refused(desk.decide(made(desk.ask()), user=colleague), 403)


@pytest.mark.parametrize("change", [
    {"amount": "0"}, {"amount": "-1"}, {"amount": "1.001"}, {"amount": "NaN"},
    {"direction": "sideways"}, {"extra": 1}, {"notes": "x" * 501}, {"currency_id": 0},
])
def test_wrong_input(desk, change):
    payload = {"direction": "from_vault", "amount": "1.00",
               "currency_id": desk.currencies["USD"], **change}
    assert desk.api(REQUESTS, payload, desk.employee, uuid4()).status_code == 422


def test_sql_alone_gets_no_further(desk):
    """Past the API, as its login."""
    desk.fund()
    request = made(desk.ask())
    usd = desk.currencies["USD"]
    ask = "SELECT finex_api_request_vault_movement(:d, :c, CAST(:a AS numeric), :k, NULL)"
    decide = "SELECT finex_api_decide_vault_request(:r, true, NULL)"
    for user, sql, values in (
        (desk.employee, ask, {"d": "from_vault", "c": usd, "a": "NaN", "k": uuid4()}),
        (desk.employee, ask, {"d": "from_vault", "c": usd, "a": "Infinity", "k": uuid4()}),
        (desk.employee, ask, {"d": None, "c": usd, "a": "1", "k": uuid4()}),
        (desk.employee, ask, {"d": "from_vault", "c": usd, "a": "1", "k": None}),
        (desk.employee, ask, {"d": "from_vault", "c": None, "a": "1", "k": uuid4()}),
        (desk.employee, decide, {"r": request["request_id"]}),
        (desk.other, decide, {"r": request["request_id"]}),
        (None, decide, {"r": request["request_id"]}),
        (None, "SELECT * FROM finex_api_vault()", {}),
        (None, "SELECT * FROM finex_api_list_vault_requests(NULL, NULL, NULL, 9)", {}),
        (desk.employee, "SELECT * FROM finex_api_vault()", {}),
    ):
        with desk.Session() as db, pytest.raises(DBAPIError) as error:
            if user:
                act_as(db, user.user_id)
            db.execute(text(sql), values).all()
        assert error.value.orig.sqlstate in ("42501", "FX400", "FX404"), (sql, values)
    with desk.Session() as db:
        if db.get_bind().url.username != "postgres":
            for sql in ("SELECT * FROM vault_requests", "DELETE FROM vault_requests",
                        "SELECT finex_private.post_vault_movement(1, 1, NULL)"):
                with pytest.raises(DBAPIError, match="permission denied"):
                    db.execute(text(sql))
                db.rollback()
    assert desk.vault()["USD"] == "1000.00"


def test_the_key_and_simultaneous_calls_move_it_once(desk):
    desk.fund()
    key = uuid4()
    first = made(desk.ask(user=desk.manager, key=key))
    again = made(desk.ask(user=desk.manager, key=key), 200)
    assert again == first and desk.vault()["USD"] == "900.00"
    conflict = desk.ask(user=desk.manager, key=key, amount="100.01")
    refused(conflict, 409)
    assert conflict.headers["Idempotency-Status"] == "conflict"
    refused(desk.ask(key=key), 409)    # somebody else's

    def together(call, count=4):
        barrier = Barrier(count)

        def run(_):
            barrier.wait()
            with desk.Session() as db:
                try:
                    act_as(db, desk.manager.user_id)
                    db.execute(text(call[0]), call[1])
                    db.commit()
                    return "ok"
                except DBAPIError as error:
                    return error.orig.sqlstate
        with ThreadPoolExecutor(count) as pool:
            return sorted(pool.map(run, range(count)))

    request = made(desk.ask())
    assert together(("SELECT finex_api_decide_vault_request(:r, true, NULL)",
                     {"r": request["request_id"]})) == ["FX409"] * 3 + ["ok"]
    assert desk.vault()["USD"] == "800.00" and desk.own(desk.employee) == 100
    assert together((
        "SELECT finex_api_request_vault_movement('from_vault', :c, 50, :k, NULL)",
        {"c": desk.currencies["USD"], "k": uuid4()})) == ["ok"] * 4
    assert desk.vault()["USD"] == "750.00"


def test_opposite_movements_do_not_deadlock(desk):
    desk.fund()
    made(desk.ask(user=desk.manager, amount="500.00"))
    total = Decimal(desk.vault()["USD"]) + desk.own(desk.manager)

    def run(number):
        with desk.Session() as db:
            act_as(db, desk.manager.user_id)
            try:
                db.execute(text("SELECT finex_api_request_vault_movement(:d, :c, 1, :k, NULL)"),
                           {"d": ("from_vault", "to_vault")[number % 2],
                            "c": desk.currencies["USD"], "k": uuid4()})
                db.commit()
            except DBAPIError as error:    # the same direction at the same moment
                assert error.orig.sqlstate == "FX409"
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(run, range(24)))
    assert Decimal(desk.vault()["USD"]) + desk.own(desk.manager) == total


def test_an_employee_who_left_the_branch(desk):
    desk.fund()
    request = made(desk.ask())
    desk.execute("UPDATE users SET branch_id = :b WHERE user_id = :u",
                 b=desk.other.branch_id, u=desk.employee.user_id)
    refused(desk.decide(request), 409, "لم يعد نشطاً")
    made(desk.decide(request, "reject", "انتقل الموظف"), 200)
    assert desk.vault()["USD"] == "1000.00"


def test_statement_vouchers_and_reports(desk):
    desk.fund()
    done = made(desk.decide(made(desk.ask(amount="250.00", notes="وردية"))), 200)
    statement = made(desk.api.get(f"{VAULT}/statement", desk.manager, currency_code="USD"), 200)
    (total,) = statement["currencies"]
    assert [total[k] for k in ("opening_balance", "total_in", "total_out", "closing_balance")
            ] == ["0.00", "1000.00", "250.00", "750.00"]
    assert statement["movement_count"] == 2
    assert [m["transaction_type"] for m in statement["movements"]] == ["withdrawal", "deposit"]
    assert "تغذية من الخزنة" in statement["movements"][0]["notes"]
    everything = made(desk.api.get(f"{VAULT}/statement", desk.manager), 200)
    assert len(everything["currencies"]) == 4

    own = made(desk.api.get("/cashboxes/statement", desk.employee, currency_code="USD"), 200)
    assert own["currencies"][0]["closing_balance"] == "250.00"
    for user in (desk.manager, desk.employee):    # the voucher, for both of them
        (voucher,) = made(desk.api.get("/api/vouchers", user, kind="vault"), 200)
        assert voucher["entry_id"] == done["journal_entry_id"]
        assert "وردية" in voucher["description"]
        assert [m["is_deposit"] for m in voucher["movements"]] == [False, True]
    # Cash that changes its place changes no balance sheet.
    assert desk.rows("""SELECT sum(debit_usd - credit_usd) FROM journal_entry_lines
                        JOIN journal_entries USING (entry_id) JOIN accounts USING (account_id)
                        WHERE branch_id = :b AND account_code = '1100'""",
                     b=desk.branch) == [(1000,)]


def test_a_new_branch_gets_its_vault(desk):
    branch = desk.execute("INSERT INTO branches (branch_name, location, phone)"
                          " VALUES (:n, 'x', '022345678') RETURNING branch_id",
                          n=f"vault-{uuid4().hex[:8]}")
    assert desk.rows("SELECT count(*), sum(balance) FROM cashboxes WHERE branch_id = :b"
                     " AND user_id IS NULL", b=branch) == [(4, 0)]


def test_the_migration_down_and_up(desk, engine, app_engine):  # noqa: F811
    desk.fund()
    made(desk.decide(made(desk.ask())), 200)
    made(desk.ask())
    engine.dispose()
    app_engine.dispose()
    name = f"finex_vault_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def read(sql):
        with copy.connect() as conn:
            return [tuple(row) for row in conn.execute(text(sql))]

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
        _alembic(url, "downgrade", PREVIOUS, fails="Decide the pending vault requests")
        with copy.begin() as conn:
            conn.execute(text("""UPDATE vault_requests SET status = 'cancelled',
                                     decided_by = user_id, decided_at = now()
                                 WHERE status = 'pending'"""))
        _alembic(url, "downgrade", PREVIOUS)
        assert not [f for f in functions() if "vault" in f[1]]
        # Branches from before the migration, one of them without a vault.
        with copy.begin() as conn:
            conn.execute(text("INSERT INTO branches (branch_name, location, phone)"
                              " VALUES ('old branch', 'x', '022345678')"))
        _alembic(url, "upgrade", REVISION)
        assert functions() == now
        assert read(money)[:len(balances)] == balances
        assert read("""SELECT count(*) FROM branches b WHERE 4 <> (
                           SELECT count(*) FROM cashboxes c
                           WHERE c.branch_id = b.branch_id AND c.user_id IS NULL)""") == [(0,)]
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
