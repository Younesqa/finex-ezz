"""PostgreSQL tests for revision c4a7e2b95d18: journals and cash movements agree.

Uses the database settings described in test_transfer_idempotency_postgres.
"""

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.services import transfer_service as service
from app.services.cashbox_service import deposit_owner_capital
from test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)


@pytest.fixture
def money(env, engine):  # noqa: F811
    """Adds ILS cashboxes and helpers to the shared two-branch environment."""
    with engine.begin() as conn:
        currencies = dict(
            conn.execute(text("SELECT currency_code, currency_id FROM currencies")).all()
        )
        conn.execute(
            text("""INSERT INTO accounting_valuation_rates
                        (branch_id, currency_id, usd_per_unit, approval_source, created_by)
                    SELECT b, :c, 0.27, 'test rate', :u FROM unnest(ARRAY[:s, :r]) b"""),
            {"c": currencies["ILS"], "u": env.sender.user_id,
             "s": env.sender.branch_id, "r": env.receiver.branch_id},
        )
        for side in (env.sender, env.receiver):
            side.boxes = {"USD": side.cashbox_id}
            side.boxes["ILS"] = conn.scalar(
                text("""UPDATE cashboxes SET balance = 10000
                        WHERE user_id = :u AND currency_id = :c RETURNING cashbox_id"""),
                {"u": side.user_id, "c": currencies["ILS"]},
            )
            side.is_active = True
    env.currencies = currencies

    def rows(sql, **params):
        with engine.connect() as conn:
            return [tuple(r) for r in conn.execute(text(sql), params)]

    def execute(sql, **params):
        with engine.begin() as conn:
            return conn.execute(text(sql), params).scalar()

    env.rows, env.execute, env.engine = rows, execute, engine
    return env


def create(env, code="USD", amount="100.00", fee="2.50"):
    data = SimpleNamespace(**{
        **env.payload,
        "currency_id": env.currencies[code],
        "amount": amount,
        "fee_amount": fee,
    })
    with env.Session() as db:
        return service.create_transfer(
            db, data, env.sender.user_id, env.sender.branch_id,
            env.receiver.branch_id, uuid4(),
        )["transaction_id"]


def collect(env, transaction_id, code="USD"):
    with env.Session() as db:
        return service.collect_transfer(
            db, transaction_id, env.sender.boxes[code], env.sender.user_id, uuid4()
        )


def payout(env, transaction_id, code="USD"):
    with env.Session() as db:
        return service.payout_transfer(
            db, transaction_id, env.receiver.boxes[code], env.receiver.user_id, uuid4()
        )


def movements(env, entry_id):
    """(type, amount, currency, cashbox branch, journal branch, status) per movement."""
    return env.rows(
        """SELECT ct.transaction_type, ct.amount, cb.currency_id, cb.branch_id,
                  je.branch_id, je.entry_status
           FROM cashbox_journal_links l
           JOIN cashbox_transactions ct USING (cashbox_transaction_id)
           JOIN cashboxes cb USING (cashbox_id)
           JOIN journal_entries je ON je.entry_id = l.journal_entry_id
           WHERE je.entry_id = :e ORDER BY 1""",
        e=entry_id,
    )


def currency_totals(env, entry_id):
    return env.rows(
        """SELECT currency_id, sum(debit), sum(credit) FROM journal_entry_lines
           WHERE entry_id = :e GROUP BY 1 ORDER BY 1""",
        e=entry_id,
    )


def assert_usd_balanced(env, entry_id):
    [(debit, credit)] = env.rows(
        "SELECT sum(debit_usd), sum(credit_usd) FROM journal_entry_lines WHERE entry_id = :e",
        e=entry_id,
    )
    assert debit == credit > 0


@pytest.mark.parametrize(
    "code, amount, fee",
    [("USD", "100.00", "2.50"), ("USD", "50.00", "0"), ("ILS", "1234.57", "7.33")],
)
def test_transfer_entries_balance_and_match_cash(money, code, amount, fee):
    env = money
    currency, amount, fee = env.currencies[code], Decimal(amount), Decimal(fee)
    transaction_id = create(env, code, amount, fee)
    collected = collect(env, transaction_id, code)
    paid = payout(env, transaction_id, code)

    send, recv = env.sender.branch_id, env.receiver.branch_id
    assert movements(env, collected) == [
        ("deposit", amount + fee, currency, send, send, "posted")
    ]
    assert movements(env, paid) == [
        ("withdrawal", amount, currency, recv, recv, "posted")
    ]
    assert currency_totals(env, collected) == [(currency, amount + fee, amount + fee)]
    assert currency_totals(env, paid) == [(currency, amount, amount)]
    assert_usd_balanced(env, collected)
    assert_usd_balanced(env, paid)

    for repeat in (collect, payout):
        with pytest.raises(Exception, match="not pending|not approved"):
            repeat(env, transaction_id, code)
    assert env.rows(
        "SELECT entry_id FROM journal_entries WHERE transaction_id = :t ORDER BY 1",
        t=transaction_id,
    ) == [(collected,), (paid,)]
    [(payable,)] = env.rows(
        """SELECT sum(credit - debit) FROM journal_entry_lines
           JOIN journal_entries USING (entry_id) JOIN accounts USING (account_id)
           WHERE transaction_id = :t AND account_code = '2100'""",
        t=transaction_id,
    )
    assert payable == 0


def test_exchange_posts_once_with_two_movements(money):
    env = money
    usd, ils = env.currencies["USD"], env.currencies["ILS"]
    transaction_id = env.execute(
        """INSERT INTO transactions
             (branch_id, user_id, customer_id, transaction_type, transaction_category,
              from_currency_id, to_currency_id, amount, exchange_rate, converted_amount,
              amount_usd, usd_conversion_rate, transaction_status)
           VALUES (:b, :u, :c, 'exchange', 'quick', :usd, :ils, 100, 3.8, 380, 100, 1,
                   'approved') RETURNING transaction_id""",
        b=env.sender.branch_id, u=env.sender.user_id, c=env.payload["customer_id"],
        usd=usd, ils=ils,
    )
    env.execute(
        """INSERT INTO transaction_items (transaction_id, currency_id, item_type, amount)
           VALUES (:t, :usd, 'out', 100), (:t, :ils, 'in', 380) RETURNING 1""",
        t=transaction_id, usd=usd, ils=ils,
    )

    def post():
        # Only finex_api_create_exchange() posts for the API; this older way is closed to it.
        call = "SELECT api_post_exchange(:u, :t)"
        who = {"u": env.sender.user_id, "t": transaction_id}
        with env.Session() as db, pytest.raises(Exception, match="permission denied"):
            db.scalar(text(call), who)
        return env.execute(call, **who)

    entry_id = post()
    assert post() == entry_id
    branch = env.sender.branch_id
    assert movements(env, entry_id) == [
        ("deposit", Decimal(380), ils, branch, branch, "posted"),
        ("withdrawal", Decimal(100), usd, branch, branch, "posted"),
    ]
    # Two currencies change hands, so an exchange balances in USD value only.
    assert_usd_balanced(env, entry_id)


@pytest.mark.parametrize("code", ["USD", "ILS"])
def test_owner_capital_deposit(money, code):
    env, key = money, uuid4()
    entries = []
    for _ in range(2):
        with env.Session() as db:
            entries.append(deposit_owner_capital(
                db, env.sender, env.sender.boxes[code], Decimal("10.00"), key
            )["journal_entry_id"])
    assert entries[0] == entries[1]
    branch, currency = env.sender.branch_id, env.currencies[code]
    assert movements(env, entries[0]) == [
        ("deposit", Decimal(10), currency, branch, branch, "posted")
    ]
    assert currency_totals(env, entries[0]) == [(currency, Decimal(10), Decimal(10))]
    assert_usd_balanced(env, entries[0])


def test_customer_vouchers(money):
    """Every purpose posts. The function only runs in a database named finex_db, so
    that literal is replaced inside a transaction which is always rolled back."""
    env = money
    with env.engine.connect() as conn:
        definition = conn.scalar(text(
            "SELECT pg_get_functiondef('finex_post_customer_voucher_internal'::regproc)"
        ))
        assert definition.count("'finex_db'") == 1
        conn.exec_driver_sql(
            definition.replace("'finex_db'", "current_database()").replace("%", "%%")
        )
        for purpose, movement in [
            ("customer_deposit", "deposit"),
            ("customer_withdrawal", "withdrawal"),
            ("credit_advance", "withdrawal"),
            ("receivable_settlement", "deposit"),
        ]:
            voucher_id = conn.scalar(
                text("""SELECT finex_post_customer_voucher_internal(
                            :u, :c, :box, 25, :p, :k)"""),
                {"u": env.sender.user_id, "c": env.payload["customer_id"],
                 "box": env.sender.boxes["ILS"], "p": purpose, "k": uuid4()},
            )
            row = conn.execute(
                text("""SELECT je.entry_number, je.entry_status, ct.transaction_type,
                               ct.amount, cb.currency_id, cb.branch_id = je.branch_id,
                               (SELECT sum(debit) = sum(credit)
                                       AND sum(debit_usd) = sum(credit_usd)
                                FROM journal_entry_lines l WHERE l.entry_id = je.entry_id)
                        FROM customer_vouchers v
                        JOIN journal_entries je ON je.entry_id = v.journal_entry_id
                        JOIN cashbox_transactions ct
                          ON ct.cashbox_transaction_id = v.cashbox_movement_id
                        JOIN cashboxes cb ON cb.cashbox_id = ct.cashbox_id
                        WHERE v.voucher_id = :v"""),
                {"v": voucher_id},
            ).one()
            assert tuple(row) == (
                f"FINEX-CV-{voucher_id}", "posted", movement, Decimal(25),
                env.currencies["ILS"], True, True,
            )
        conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        conn.rollback()


def test_legacy_transfer_functions_share_the_same_protection(money):
    env = money
    transaction_id = create(env)
    env.execute("SELECT collect_outgoing_transfer_usd(:t, :b, :u)",
                t=transaction_id, b=env.sender.cashbox_id, u=env.sender.user_id)
    with pytest.raises(Exception, match="not pending"):
        collect(env, transaction_id)
    env.execute("SELECT payout_outgoing_transfer_usd(:t, :b, :u)",
                t=transaction_id, b=env.receiver.cashbox_id, u=env.receiver.user_id)
    with pytest.raises(Exception, match="not approved"):
        payout(env, transaction_id)


def insert_entry(env, number, transaction_id, status="draft"):
    return env.execute(
        """INSERT INTO journal_entries
             (entry_number, transaction_id, branch_id, created_by, entry_status)
           VALUES (:n, :t, :b, :u, :s) RETURNING entry_id""",
        n=number, t=transaction_id, b=env.sender.branch_id, u=env.sender.user_id, s=status,
    )


@pytest.mark.parametrize(
    "number, linked, status, error",
    [
        ("FINEX-TRANSFER-COLLECT-{t}", True, "draft", "journal_entries_entry_number_key"),
        ("FINEX-TRANSFER-PAYOUT-{t}", True, "draft", "journal_entries_entry_number_key"),
        ("FINEX-TX-{t}", True, "draft", "uq_journal_entries_transaction"),
        ("MANUAL-{t}", True, "draft", "chk_journal_entry_transaction_number"),
        ("FINEX-TRANSFER-PAYOUT-{t}9", True, "draft", "chk_journal_entry_transaction_number"),
        ("FINEX-TRANSFER-PAYOUT-{t}9", False, "draft", "chk_journal_entry"),
        ("RANDOM-{t}", False, "draft", "chk_journal_entry_source"),
        ("CBX-" + "0" * 32, False, "posted", "must be created as draft"),
    ],
)
def test_unapproved_entries_are_rejected(money, number, linked, status, error):
    env = money
    transaction_id = create(env)
    collect(env, transaction_id)
    payout(env, transaction_id)
    with pytest.raises(Exception, match=error):
        insert_entry(
            env, number.format(t=transaction_id), transaction_id if linked else None, status
        )


def post_handmade(env, *, amount="102.50", movement="102.50", kind="deposit", box=None,
                  branch=None, credit=None, link=True):
    """Collect a pending transfer with raw SQL, bypassing the financial functions."""
    transaction_id = create(env)
    box = box or env.sender.boxes["USD"]
    branch = branch or env.sender.branch_id
    movement = Decimal(movement)
    with env.engine.begin() as conn:
        def run(sql, **params):
            return conn.execute(text(sql + " RETURNING 1") if "RETURNING" not in sql
                                else text(sql), params).scalar()

        entry = run(
            """INSERT INTO journal_entries (entry_number, transaction_id, branch_id, created_by)
               VALUES (:n, :t, :b, :u) RETURNING entry_id""",
            n=f"FINEX-TRANSFER-COLLECT-{transaction_id}", t=transaction_id, b=branch,
            u=env.sender.user_id,
        )
        # USD values always balance, so only the new guard can object.
        for account, debit, credited in (("1100", amount, 0), ("2100", 0, credit or amount)):
            run("""INSERT INTO journal_entry_lines
                     (entry_id, account_id, currency_id, debit, credit, exchange_rate,
                      debit_usd, credit_usd)
                   SELECT :e, account_id, :c, :d, :cr, 1,
                          CASE WHEN :d > 0 THEN 1 ELSE 0 END, CASE WHEN :d > 0 THEN 0 ELSE 1 END
                   FROM accounts WHERE account_code = :a""",
                e=entry, c=env.currencies["USD"], d=Decimal(debit), cr=Decimal(credited),
                a=account)
        if link:
            before = Decimal(1000)
            after = before + movement if kind == "deposit" else before - movement
            moved = run(
                """INSERT INTO cashbox_transactions
                     (cashbox_id, transaction_id, user_id, transaction_type, amount,
                      balance_before, balance_after, idempotency_key)
                   VALUES (:b, :t, (SELECT user_id FROM cashboxes WHERE cashbox_id = :b),
                           :k, :m, :before, :after, :key)
                   RETURNING cashbox_transaction_id""",
                b=box, t=transaction_id, k=kind, m=movement,
                before=before, after=after, key=uuid4(),
            )
            run("""INSERT INTO cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
                   VALUES (:m, :e)""", m=moved, e=entry)
        run("UPDATE journal_entries SET entry_status = 'posted' WHERE entry_id = :e", e=entry)
    return entry


def test_handmade_entry_with_matching_cash_is_accepted(money):
    """Control: proves the rejections below come from the mismatch being tested."""
    assert post_handmade(money)


@pytest.mark.parametrize(
    "change, error",
    [
        (lambda env: {"link": False}, "exactly one matching cashbox movement"),
        (lambda env: {"movement": "1.00"}, "exactly one matching cashbox movement"),
        (lambda env: {"kind": "withdrawal"}, "exactly one matching cashbox movement"),
        (lambda env: {"box": env.sender.boxes["ILS"]}, "exactly one matching cashbox movement"),
        (lambda env: {"box": env.receiver.boxes["USD"], "branch": env.receiver.branch_id},
         "collected at its sending branch"),
        (lambda env: {"box": env.receiver.boxes["USD"]}, "different branches"),
        (lambda env: {"credit": "50.00"}, "balance in the transfer currency"),
        (lambda env: {"amount": "10.00"}, "cash line does not match"),
    ],
    ids=["no-movement", "amount", "type", "currency", "branch", "cashbox-branch",
         "unbalanced-currency", "cash-line"],
)
def test_transfer_entry_must_match_its_cash_movement(money, change, error):
    with pytest.raises(Exception, match=error):
        post_handmade(money, **change(money))


def test_second_cash_movement_of_same_type_is_rejected(money):
    env = money
    transaction_id = create(env)
    collect(env, transaction_id)
    with pytest.raises(Exception, match="uq_cashbox_transactions_transaction_type"):
        env.execute(
            """INSERT INTO cashbox_transactions
                 (cashbox_id, transaction_id, user_id, transaction_type, amount,
                  balance_before, balance_after, idempotency_key)
               VALUES (:b, :t, :u, 'deposit', 5, 0, 5, :k) RETURNING 1""",
            b=env.sender.cashbox_id, t=transaction_id, u=env.sender.user_id, k=uuid4(),
        )


def test_no_posted_entry_is_unbalanced_or_detached(money):
    """Audits the whole database, including rows left by the other tests."""
    assert money.rows(
        """SELECT entry_id FROM journal_entries LEFT JOIN journal_entry_lines USING (entry_id)
           WHERE entry_status = 'posted' GROUP BY entry_id
           HAVING count(line_id) < 2 OR sum(debit_usd) <> sum(credit_usd)"""
    ) == []
    # An exchange gives one currency for another, and so does the entry that cancels it.
    assert money.rows(
        """SELECT j.entry_id, l.currency_id FROM journal_entries j
           JOIN journal_entry_lines l USING (entry_id)
           WHERE j.entry_status = 'posted' AND j.entry_number NOT LIKE 'FINEX-TX-%'
             AND NOT EXISTS (
                 SELECT 1 FROM journal_entries o WHERE o.entry_number LIKE 'FINEX-TX-%'
                   AND j.description = replace(o.entry_number, 'FINEX-TX-',
                                               'Cancels transaction '))
           GROUP BY 1, 2 HAVING sum(l.debit) <> sum(l.credit)"""
    ) == []
    # What cancels an entry takes back exactly what that entry did. They are paired by their
    # texts: the tests of cancellations delete the rows that connect them.
    assert money.rows(
        """SELECT v.entry_id, l.account_id, l.currency_id
           FROM journal_entries v
           LEFT JOIN journal_entries o
               ON v.description = regexp_replace(
                      o.entry_number, '^FINEX-(TX|TRANSFER-COLLECT)-', 'Cancels transaction ')
           JOIN journal_entry_lines l ON l.entry_id IN (v.entry_id, o.entry_id)
           WHERE v.description LIKE 'Cancels transaction %'
           GROUP BY 1, 2, 3
           HAVING sum(l.debit) <> sum(l.credit) OR sum(l.debit_usd) <> sum(l.credit_usd)"""
    ) == []
    assert money.rows(
        "SELECT * FROM v_cashbox_accounting_audit WHERE accounting_status <> 'LINKED'"
    ) == []
