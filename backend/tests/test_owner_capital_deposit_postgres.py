"""PostgreSQL tests for finex_api_deposit_owner_capital (revision e5b9c1f04a37).

Uses the database settings described in test_transfer_idempotency_postgres.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.cashbox_service import deposit_owner_capital
from test_journal_integrity_postgres import money  # noqa: F401
from test_transfer_idempotency_postgres import (  # noqa: F401
    OPENING_BALANCE,
    app_engine,
    engine,
    env,
    pytestmark,
)


def deposit(env, *, user=None, box=None, amount="10.00", key=None):  # noqa: F811
    with env.Session() as db:
        return deposit_owner_capital(
            db, user or env.sender, box or env.sender.cashbox_id, Decimal(amount),
            key or uuid4(), "note",
        )


def test_concurrent_deposits_with_one_key_post_once(money):  # noqa: F811
    key = uuid4()
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda _: deposit(money, key=key), range(5)))
    assert sorted(r["status"] for r in results) == ["already_processed"] * 4 + ["posted"]
    assert len({(r["cashbox_transaction_id"], r["journal_entry_id"]) for r in results}) == 1
    assert money.balance(money.sender) == OPENING_BALANCE + 10


@pytest.mark.parametrize("change", ["amount", "box", "user"])
def test_key_reuse_with_different_data_conflicts(money, change):  # noqa: F811
    key = uuid4()
    deposit(money, key=key)
    other = {
        "amount": {"amount": "11.00"},
        "box": {"box": money.sender.boxes["ILS"]},
        "user": {"user": money.receiver, "box": money.receiver.cashbox_id},
    }[change]
    with pytest.raises(HTTPException) as error:
        deposit(money, key=key, **other)
    assert error.value.status_code == 409


def test_cashbox_of_another_branch_is_not_found(money):  # noqa: F811
    with pytest.raises(HTTPException) as error:
        deposit(money, box=money.receiver.cashbox_id)
    assert error.value.status_code == 404


def test_database_checks_the_actor_itself(money):  # noqa: F811
    """The function refuses even if the API permission check were skipped."""
    user_id = money.sender.user_id
    money.execute("UPDATE users SET role = 'employee' WHERE user_id = :u RETURNING 1", u=user_id)
    with pytest.raises(HTTPException) as error:
        deposit(money)
    assert error.value.status_code == 403

    money.execute(
        "UPDATE users SET can_manage_cashboxes = true WHERE user_id = :u RETURNING 1", u=user_id
    )
    assert deposit(money)["status"] == "posted"

    money.execute("UPDATE users SET is_active = false WHERE user_id = :u RETURNING 1", u=user_id)
    with pytest.raises(HTTPException) as error:
        deposit(money)
    assert error.value.status_code == 403
