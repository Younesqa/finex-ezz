"""PostgreSQL tests: each employee has one cashbox with four independent balances.

Uses the databases and fixtures of test_transfer_idempotency_postgres.py.
"""

import base64
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.permissions import PERMISSION_FIELDS
from app.models.user import User
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    OPENING_BALANCE,
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)

CURRENCIES = ("USD", "ILS", "JOD", "EUR")
RATES = {"ILS": "0.27", "JOD": "1.41", "EUR": "1.10"}


@pytest.fixture
def staff(env, engine):  # noqa: F811
    """sender and receiver are managers; colleague is an employee in sender's branch."""
    def execute(sql, **params):
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def rows(sql, **params):
        with engine.connect() as conn:
            return [tuple(r) for r in conn.execute(text(sql), params)]

    def user(user_id):
        """A detached copy, as the API gets it from the session."""
        with env.Session() as db:
            found = db.get(User, user_id)
            db.expunge(found)
            return found

    def add_employee(branch_id):
        name = f"emp-{uuid4().hex[:10]}"
        return execute(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                  can_issue_transfers, can_payout_transfers)
               VALUES (:b, :n, :n, 'x', 'employee', true, true) RETURNING user_id""",
            b=branch_id, n=name,
        )

    def boxes(user_id):
        return dict(rows(
            """SELECT currency_code, cashbox_id FROM cashboxes JOIN currencies USING (currency_id)
               WHERE user_id = :u AND cashboxes.is_active""", u=user_id))

    def balances(user_id):
        return dict(rows(
            """SELECT currency_code, balance FROM cashboxes JOIN currencies USING (currency_id)
               WHERE user_id = :u AND cashboxes.is_active""", u=user_id))

    env.execute, env.rows, env.user = execute, rows, user
    env.add_employee, env.boxes, env.balances = add_employee, boxes, balances
    env.currencies = dict(rows("SELECT currency_code, currency_id FROM currencies"))
    env.colleague_id = add_employee(env.sender.branch_id)
    return env


@pytest.fixture
def rates(staff):
    for code, rate in RATES.items():
        for side in (staff.sender, staff.receiver):
            staff.execute(
                """INSERT INTO accounting_valuation_rates
                       (branch_id, currency_id, usd_per_unit, approval_source, created_by)
                   VALUES (:b, :c, :r, 'test rate', :u)""",
                b=side.branch_id, c=staff.currencies[code], r=Decimal(rate), u=side.user_id,
            )
    return staff


def deposit(api, user, box, amount="1000.00", key=None):  # noqa: F811
    return api(
        "/cashboxes/deposits/owner-capital",
        {"cashbox_id": box, "amount": amount, "idempotency_key": str(key or uuid4())},
        user, None,
    )


def issue(env, api, user, code="USD", to=None):  # noqa: F811
    """To the branch of env.receiver, or [to]: only the receiving branch may pay."""
    response = api(
        "/transfers",
        {**env.payload, "currency_id": env.currencies[code],
         "receiving_branch_id": to or env.receiver.branch_id},
        user, uuid4(),
    )
    assert response.status_code == 201, response.text
    return response.json()["transfer"]


def test_every_user_has_exactly_one_cashbox_with_four_currencies(staff):
    assert staff.rows(
        """SELECT u.user_id FROM users u
           LEFT JOIN cashboxes c ON c.user_id = u.user_id AND c.is_active
                                AND c.branch_id = u.branch_id
           LEFT JOIN currencies cur USING (currency_id)
           GROUP BY u.user_id
           HAVING count(*) <> 4 OR array_agg(cur.currency_code::text ORDER BY cur.currency_code)
                  IS DISTINCT FROM ARRAY['EUR', 'ILS', 'JOD', 'USD']"""
    ) == []
    assert staff.balances(staff.colleague_id) == dict.fromkeys(CURRENCIES, Decimal(0))
    with pytest.raises(Exception, match="uq_employee"):
        staff.execute(
            "INSERT INTO cashboxes (branch_id, currency_id, user_id) VALUES (:b, :c, :u)",
            b=staff.sender.branch_id, c=staff.currencies["USD"], u=staff.colleague_id,
        )


def test_creating_an_employee_through_the_api_creates_the_cashbox(staff, api, tmp_path,  # noqa: F811
                                                                  monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "EMPLOYEE_ID_IMAGE_STORAGE_DIR", tmp_path)
    digits = str(uuid4().int)[:9]
    response = api("/api/users", {
        "full_name_ar": "موظف جديد", "full_name_en": "New Employee",
        "identity_number": digits, "phone": "0599123456", "address": "Hebron",
        "branch_id": staff.sender.branch_id, "role": "employee",
        "username": f"new-{uuid4().hex[:8]}", "initial_password": "Employee-Initial-1!",
        "hourly_wage_ils": "20.00", "is_active": True,
        "id_image_base64": base64.b64encode(b"\xff\xd8\xff\xe0employee-image").decode(),
    }, staff.user(staff.sender.user_id), None)
    assert response.status_code == 201, response.text
    assert staff.balances(response.json()["user_id"]) == dict.fromkeys(CURRENCIES, Decimal(0))


def test_four_currencies_are_shown_without_any_rate(staff, api):  # noqa: F811
    # Rates belong to branches, and the branch is new: it has none.
    employee_id = staff.add_employee(staff.sender.branch_id)
    body = api.get("/cashboxes/balances", staff.user(employee_id)).json()
    assert body["user_id"] == employee_id
    assert {b["currency_code"]: b["balance"] for b in body["balances"]} == dict.fromkeys(
        CURRENCIES, "0.00")


@pytest.mark.parametrize("code", CURRENCIES)
def test_collect_and_payout_touch_one_currency_of_the_performing_employee(rates, api, code):  # noqa: F811
    env = rates
    payer_id = env.add_employee(env.receiver.branch_id)
    collector, payer = env.user(env.colleague_id), env.user(payer_id)
    opening = deposit(api, env.user(env.receiver.user_id), env.boxes(payer_id)[code], "500.00")
    assert opening.status_code == 200, opening.text
    managers = [env.balances(s.user_id) for s in (env.sender, env.receiver)]

    transfer = issue(env, api, collector, code)
    assert transfer["cashbox_ids"] == [env.boxes(collector.user_id)[code]]
    path = f"/transfers/{transfer['transaction_id']}"
    key = uuid4()
    body = {"cashbox_id": transfer["cashbox_ids"][0]}
    with ThreadPoolExecutor(4) as pool:  # one key sent four times moves money once
        results = list(pool.map(lambda _: api(f"{path}/collect", body, collector, key), range(4)))
    assert [r.status_code for r in results] == [200] * 4
    paid = api(f"{path}/payout", {"cashbox_id": env.boxes(payer_id)[code]}, payer, uuid4())
    assert paid.status_code == 200, paid.text

    zero = dict.fromkeys(CURRENCIES, Decimal(0))
    assert env.balances(collector.user_id) == {**zero, code: Decimal("102.50")}
    assert env.balances(payer_id) == {**zero, code: Decimal("400.00")}
    assert [env.balances(s.user_id) for s in (env.sender, env.receiver)] == managers

    assert env.rows(
        """SELECT ct.transaction_type, ct.user_id, cb.user_id, cur.currency_code, je.entry_status,
                  count(*) OVER (PARTITION BY ct.transaction_type),
                  (SELECT sum(debit) = sum(credit) AND sum(debit_usd) = sum(credit_usd)
                   FROM journal_entry_lines l WHERE l.entry_id = je.entry_id)
           FROM cashbox_transactions ct
           JOIN cashboxes cb USING (cashbox_id) JOIN currencies cur USING (currency_id)
           JOIN cashbox_journal_links k USING (cashbox_transaction_id)
           JOIN journal_entries je ON je.entry_id = k.journal_entry_id
           WHERE ct.transaction_id = :t ORDER BY ct.cashbox_transaction_id""",
        t=transfer["transaction_id"],
    ) == [
        ("deposit", collector.user_id, collector.user_id, code, "posted", 1, True),
        ("withdrawal", payer_id, payer_id, code, "posted", 1, True),
    ]


def test_one_currency_never_covers_a_shortage_in_another(rates, api):  # noqa: F811
    env = rates
    payer_id = env.add_employee(env.receiver.branch_id)
    boxes = env.boxes(payer_id)
    assert deposit(api, env.user(env.receiver.user_id), boxes["USD"], "9000").status_code == 200
    collector = env.user(env.colleague_id)
    transfer = issue(env, api, collector, "ILS")
    path = f"/transfers/{transfer['transaction_id']}"
    assert api(f"{path}/collect", {"cashbox_id": transfer["cashbox_ids"][0]},
               collector, uuid4()).status_code == 200
    for box in (boxes["ILS"], boxes["USD"]):
        refused = api(f"{path}/payout", {"cashbox_id": box}, env.user(payer_id), uuid4())
        assert refused.status_code == 400
    assert env.balances(payer_id) == {
        **dict.fromkeys(CURRENCIES, Decimal(0)), "USD": Decimal("9000.00")}


def test_nobody_can_collect_or_pay_with_another_cashbox(staff, api):  # noqa: F811
    env = staff
    colleague, manager = env.user(env.colleague_id), env.user(env.sender.user_id)
    branch_box = env.execute(
        """UPDATE cashboxes SET balance = 5000
           WHERE branch_id = :b AND currency_id = :c AND user_id IS NULL
           RETURNING cashbox_id""",
        b=env.sender.branch_id, c=env.currencies["USD"])
    transfer = issue(env, api, colleague)
    path = f"/transfers/{transfer['transaction_id']}"
    own = env.boxes(env.colleague_id)["USD"]

    for user, box in ((colleague, env.sender.cashbox_id), (colleague, branch_box), (manager, own)):
        response = api(f"{path}/collect", {"cashbox_id": box}, user, uuid4())
        assert response.status_code == 403, response.text
    assert api(f"{path}/collect", {"cashbox_id": own}, colleague, uuid4()).status_code == 200
    for box in (env.sender.cashbox_id, branch_box):
        response = api(f"{path}/payout", {"cashbox_id": box}, colleague, uuid4())
        assert response.status_code == 403, response.text

    assert env.balance(env.sender) == OPENING_BALANCE
    assert env.balances(env.colleague_id)["USD"] == Decimal("102.50")
    assert env.scalar("SELECT balance FROM cashboxes WHERE cashbox_id = :c", c=branch_box) == 5000
    assert env.scalar("SELECT count(*) FROM cashbox_transactions WHERE transaction_id = :t",
                      t=transfer["transaction_id"]) == 1


def test_only_a_manager_deposits_into_another_cashbox(staff, api):  # noqa: F811
    env = staff
    env.execute("UPDATE users SET can_manage_cashboxes = true WHERE user_id = :u",
                u=env.colleague_id)
    colleague = env.user(env.colleague_id)
    own = env.boxes(env.colleague_id)["USD"]
    assert deposit(api, colleague, env.sender.cashbox_id).status_code == 403
    assert deposit(api, colleague, own, "10").status_code == 200
    key = uuid4()
    manager = env.user(env.sender.user_id)
    statuses = [deposit(api, manager, own, "20", key).json()["status"] for _ in range(2)]
    assert statuses == ["posted", "already_processed"]
    assert deposit(api, env.user(env.receiver.user_id), own).status_code == 404
    assert env.balances(env.colleague_id)["USD"] == Decimal("30.00")
    assert env.balance(env.sender) == OPENING_BALANCE


def test_who_can_read_which_cashbox(staff, api):  # noqa: F811
    env = staff
    # Even with every permission an employee stays limited to the own cashbox.
    grants = ", ".join(f"{field} = true" for field in PERMISSION_FIELDS.values())
    env.execute(f"UPDATE users SET {grants} WHERE user_id = :u", u=env.colleague_id)
    colleague = env.user(env.colleague_id)
    manager, other = env.user(env.sender.user_id), env.user(env.receiver.user_id)

    assert api.get("/cashboxes/employees", colleague).status_code == 403
    assert api.get("/cashboxes/statement", colleague,
                   user_id=env.sender.user_id).status_code == 403
    assert api.get("/cashboxes/statement", colleague).json()["user_id"] == env.colleague_id

    listed = api.get("/cashboxes/employees", manager).json()
    assert {c["user_id"] for c in listed} == {env.sender.user_id, env.colleague_id}
    assert all(len(c["balances"]) == 4 for c in listed)
    assert api.get("/cashboxes/statement", manager,
                   user_id=env.colleague_id).status_code == 200
    assert {c["user_id"] for c in api.get("/cashboxes/employees", other).json()} == {
        env.receiver.user_id}
    assert api.get("/cashboxes/statement", other, user_id=env.colleague_id).status_code == 404


def test_statement_totals_agree_with_the_movements(rates, api):  # noqa: F811
    env = rates
    collector = env.user(env.colleague_id)
    boxes = env.boxes(env.colleague_id)
    manager = env.user(env.sender.user_id)
    deposit(api, manager, boxes["USD"], "50.00")
    deposit(api, manager, boxes["EUR"], "70.00")
    middle = env.rows("SELECT clock_timestamp()")[0][0].isoformat()
    transfer = issue(env, api, collector, to=collector.branch_id)
    path = f"/transfers/{transfer['transaction_id']}"
    api(f"{path}/collect", {"cashbox_id": boxes["USD"]}, collector, uuid4())
    api(f"{path}/payout", {"cashbox_id": boxes["USD"]}, collector, uuid4())

    def totals(**params):
        body = api.get("/cashboxes/statement", collector, **params).json()
        return {c["currency_code"]: (c["opening_balance"], c["total_in"], c["total_out"],
                                     c["closing_balance"], c["movement_count"])
                for c in body["currencies"]}, body

    everything, body = totals()
    assert everything == {
        "USD": ("0.00", "152.50", "100.00", "52.50", 3),
        "EUR": ("0.00", "70.00", "0.00", "70.00", 1),
        "ILS": ("0.00", "0.00", "0.00", "0.00", 0),
        "JOD": ("0.00", "0.00", "0.00", "0.00", 0),
    }
    assert body["movement_count"] == len(body["movements"]) == 4
    newest = body["movements"][0]
    assert (newest["transaction_type"], newest["amount"], newest["balance_after"]) == (
        "withdrawal", "100.00", "52.50")
    assert newest["transfer_reference"] == transfer["transfer_reference"]
    assert newest["journal_entry_number"].startswith("FINEX-TRANSFER-PAYOUT-")

    assert totals(currency_code="USD", created_from=middle)[0] == {
        "USD": ("50.00", "102.50", "100.00", "52.50", 2)}
    before, body = totals(currency_code="USD", created_to=middle)
    assert before == {"USD": ("0.00", "50.00", "0.00", "50.00", 1)}
    assert body["movements"][0]["performed_by"] == manager.full_name
    page = totals(limit=1, skip=1)[1]
    assert (len(page["movements"]), page["movement_count"]) == (1, 4)


def test_changing_branch_needs_an_empty_cashbox_and_keeps_history(staff, api):  # noqa: F811
    env = staff
    manager = env.user(env.sender.user_id)
    old = env.boxes(env.colleague_id)
    deposit(api, manager, old["USD"], "102.50")

    from app.services import employee_transfer_service as transfers

    def request(sender, receiver):
        with env.Session() as db:
            return transfers.request_transfer(
                db, actor=db.get(User, sender.user_id), user_id=env.colleague_id,
                to_branch_id=receiver.branch_id, reason="branch needs staff",
                ip_address=None)["request_id"]

    def approve(request_id, receiver):
        with env.Session() as db:
            return transfers.decide_transfer(
                db, actor=db.get(User, receiver.user_id), request_id=request_id,
                approve=True, ip_address=None)

    pending = request(env.sender, env.receiver)
    with pytest.raises(transfers.TransferRequestConflict, match="صندوقه"):
        approve(pending, env.receiver)
    assert env.user(env.colleague_id).branch_id == env.sender.branch_id
    assert env.boxes(env.colleague_id) == old

    # Empty the cashbox the way the business does: pay out a transfer.
    transfer = issue(env, api, manager, to=manager.branch_id)
    path = f"/transfers/{transfer['transaction_id']}"
    api(f"{path}/collect", {"cashbox_id": env.sender.cashbox_id}, manager, uuid4())
    api(f"{path}/payout", {"cashbox_id": old["USD"]}, env.user(env.colleague_id), uuid4())
    env.execute("UPDATE cashboxes SET balance = 0 WHERE cashbox_id = :c", c=old["USD"])

    approve(pending, env.receiver)      # the refusal left the request open
    new = env.boxes(env.colleague_id)
    assert set(new) == set(CURRENCIES) and not set(new.values()) & set(old.values())
    moved = env.user(env.colleague_id)
    assert api.get("/cashboxes/statement", moved).json()["movement_count"] == 2
    # The old branch keeps its history; the new branch does not see it.
    assert api.get("/cashboxes/statement", manager,
                   user_id=env.colleague_id).json()["movement_count"] == 2
    assert api.get("/cashboxes/statement", env.user(env.receiver.user_id),
                   user_id=env.colleague_id).json()["movement_count"] == 0
    assert env.rows(
        """SELECT 1 FROM v_cashbox_accounting_audit JOIN cashboxes USING (cashbox_id)
           WHERE user_id = :u AND accounting_status <> 'LINKED'""", u=env.colleague_id) == []

    # Only the manager of the present branch can send the employee back.
    approve(request(env.receiver, env.sender), env.sender)
    assert env.boxes(env.colleague_id) == old


def test_exchange_uses_only_the_cashbox_of_the_employee(rates):
    """The colleague in the same branch also holds both currencies."""
    env = rates
    env.execute("UPDATE cashboxes SET balance = 1000 WHERE user_id = :u", u=env.colleague_id)
    env.execute("UPDATE cashboxes SET balance = 1000 WHERE user_id = :u", u=env.sender.user_id)
    transaction_id = env.execute(
        """INSERT INTO transactions
             (branch_id, user_id, customer_id, transaction_type, transaction_category,
              from_currency_id, to_currency_id, amount, exchange_rate, converted_amount,
              amount_usd, usd_conversion_rate, transaction_status)
           VALUES (:b, :u, :c, 'exchange', 'quick', :usd, :ils, 100, 3.8, 380, 100, 1,
                   'approved') RETURNING transaction_id""",
        b=env.sender.branch_id, u=env.colleague_id, c=env.payload["customer_id"],
        usd=env.currencies["USD"], ils=env.currencies["ILS"])
    env.execute(
        """INSERT INTO transaction_items (transaction_id, item_type, currency_id, amount)
           VALUES (:t, 'out', :usd, 100), (:t, 'in', :ils, 380)""",
        t=transaction_id, usd=env.currencies["USD"], ils=env.currencies["ILS"])
    # Closed to the API account since a4d8e2c6b193; the posting itself is tested here.
    env.execute("SELECT api_post_exchange(:u, :t)", u=env.colleague_id, t=transaction_id)
    assert env.balances(env.colleague_id) == {
        "USD": Decimal(900), "ILS": Decimal(1380), "JOD": Decimal(1000), "EUR": Decimal(1000)}
    assert env.balances(env.sender.user_id) == dict.fromkeys(CURRENCIES, Decimal(1000))


def test_the_api_account_cannot_reach_the_tables_directly(staff):
    if staff.Session.kw["bind"].url.username == "postgres":
        pytest.skip("FINEX_TEST_APP_DB_URL does not name a restricted account")
    for sql in ("SELECT 1 FROM cashboxes", "SELECT 1 FROM cashbox_transactions",
                "SELECT 1 FROM journal_entries", "SELECT 1 FROM journal_entry_lines",
                "SELECT 1 FROM cashbox_journal_links", "SELECT 1 FROM v_cashbox_accounting_audit",
                "SELECT 1 FROM accounting_valuation_rates", "SELECT 1 FROM audit_logs",
                "UPDATE accounting_valuation_rates SET usd_per_unit = 1",
                "UPDATE cashboxes SET balance = 1",
                "INSERT INTO cashboxes (branch_id, currency_id) VALUES (1, 1)"):
        with staff.Session() as db, pytest.raises(Exception, match="permission denied"):
            db.execute(text(sql))
