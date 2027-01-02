"""PostgreSQL integration tests for transfer idempotency, including real concurrency.

Set FINEX_TEST_DB_URL to a migrated, non-production database whose name contains
"test". Each run inserts its own branches, users, customer and cashboxes.
Optionally set FINEX_TEST_APP_DB_URL to run the application code under a restricted
account while FINEX_TEST_DB_URL prepares and inspects the data.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.db_actor import install_actor_key
from app.core.dependencies import get_current_user
from app.core.permissions import PERMISSION_FIELDS
from app.db.session import get_db
from app.main import app
from app.services import transfer_service as service


TEST_DB_URL = os.environ.get("FINEX_TEST_DB_URL")
TEST_APP_DB_URL = os.environ.get("FINEX_TEST_APP_DB_URL") or TEST_DB_URL

pytestmark = pytest.mark.skipif(
    not TEST_DB_URL, reason="FINEX_TEST_DB_URL is not configured"
)

OPENING_BALANCE = Decimal("10000.00")


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(TEST_DB_URL)
    with engine.connect() as conn:
        name = conn.scalar(text("SELECT current_database()"))
    if "test" not in name.lower():
        raise RuntimeError(f"Refusing to run on non-test database: {name}")
    with engine.begin() as conn:
        if conn.scalar(text("SELECT to_regclass('finex_private.actor_key')")):
            install_actor_key(conn)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def app_engine(engine):
    app_engine = create_engine(TEST_APP_DB_URL)
    if app_engine.url.database != engine.url.database:
        raise RuntimeError("Both test URLs must name the same database")
    yield app_engine
    app_engine.dispose()


@pytest.fixture
def env(engine, app_engine):
    """A sending and a receiving branch, each with one employee and a USD cashbox."""
    tag = uuid4().hex[:10]
    with engine.begin() as conn:
        def insert(sql, **params):
            return conn.execute(text(sql), params).scalar_one()

        usd = insert("SELECT currency_id FROM currencies WHERE currency_code = 'USD'")
        sides = []
        for side in ("send", "recv"):
            branch = insert(
                "INSERT INTO branches (branch_name, location, phone) VALUES (:n, 'x', '0') RETURNING branch_id",
                n=f"{side}-{tag}",
            )
            user = insert(
                """INSERT INTO users (branch_id, full_name, username, password_hash, role)
                   VALUES (:b, :n, :n, 'x', 'manager') RETURNING user_id""",
                b=branch, n=f"{side}-{tag}",
            )
            box = insert(
                """UPDATE cashboxes SET balance = :bal
                   WHERE user_id = :u AND currency_id = :c RETURNING cashbox_id""",
                u=user, c=usd, bal=OPENING_BALANCE,
            )
            sides.append(SimpleNamespace(
                user_id=user, branch_id=branch, cashbox_id=box, role="manager",
            ))
        customer = insert(
            """INSERT INTO customers (full_name_ar, document_type, document_number,
                                      customer_status, branch_id)
               VALUES ('Test', 'passport', :n, 'regular', :b) RETURNING customer_id""",
            n=tag, b=sides[0].branch_id,
        )
        beneficiary = insert(
            """INSERT INTO beneficiaries (customer_id, full_name_ar)
               VALUES (:c, 'Test') RETURNING beneficiary_id""",
            c=customer,
        )

    env = SimpleNamespace(
        Session=sessionmaker(bind=app_engine, autoflush=False),
        sender=sides[0],
        receiver=sides[1],
        payload={
            "customer_id": customer,
            "beneficiary_id": beneficiary,
            "currency_id": usd,
            "receiving_branch_id": sides[1].branch_id,
            "amount": "100.00",
            "fee_amount": "2.50",
        },
    )

    def scalar(sql, **params):
        with engine.connect() as conn:
            return conn.scalar(text(sql), params)

    env.scalar = scalar
    env.transfer_count = lambda: scalar(
        "SELECT count(*) FROM transactions WHERE branch_id = :b",
        b=env.sender.branch_id,
    )
    env.balance = lambda side: scalar(
        "SELECT balance FROM cashboxes WHERE cashbox_id = :c", c=side.cashbox_id
    )
    return env


@pytest.fixture
def api(env):
    """POST through the real HTTP layer as a chosen user."""
    def override_db():
        db = env.Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    def post(path, body, user, key):
        app.dependency_overrides[get_current_user] = lambda: user
        headers = {"Idempotency-Key": str(key)} if key else {}
        return client.post(path, json=body, headers=headers)

    def get(path, user, **params):
        app.dependency_overrides[get_current_user] = lambda: user
        return client.get(path, params=params)

    def patch(path, body, user):
        app.dependency_overrides[get_current_user] = lambda: user
        return client.patch(path, json=body)

    post.get, post.patch = get, patch
    yield post
    client.close()
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def create(env, key, **changes):
    data = SimpleNamespace(**{**env.payload, **changes})
    with env.Session() as db:
        return service.create_transfer(
            db, data, env.sender.user_id, env.sender.branch_id,
            data.receiving_branch_id, key,
        )


def collect(env, transaction_id, key):
    with env.Session() as db:
        return service.collect_transfer(
            db, transaction_id, env.sender.cashbox_id, env.sender.user_id, key
        )


def payout(env, transaction_id, key):
    with env.Session() as db:
        return service.payout_transfer(
            db, transaction_id, env.receiver.cashbox_id, env.receiver.user_id, key
        )


def approved_transfer(env):
    transaction_id = create(env, uuid4())["transaction_id"]
    collect(env, transaction_id, uuid4())
    return transaction_id


def run_together(calls):
    """Release all calls at once; return each result or the exception it raised."""
    barrier = Barrier(len(calls))

    def run(call):
        barrier.wait(timeout=10)
        try:
            return call()
        except Exception as exc:
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def test_create_replay_returns_original_result(env):
    key = uuid4()
    first = create(env, key)
    second = create(env, key)

    assert first["already_processed"] is False
    assert second == {**first, "already_processed": True}
    assert env.transfer_count() == 1


def test_equal_amounts_written_differently_are_the_same_request(env):
    key = uuid4()
    first = create(env, key, amount="100")
    assert create(env, key, amount="100.00")["transaction_id"] == first["transaction_id"]


@pytest.mark.parametrize("change", [{"amount": "200.00"}, {"fee_amount": "3.00"}])
def test_create_key_reuse_with_different_data_conflicts(env, change):
    key = uuid4()
    create(env, key)
    with pytest.raises(service.IdempotencyConflict):
        create(env, key, **change)
    assert env.transfer_count() == 1


def test_concurrent_create_same_key_creates_once(env):
    key = uuid4()
    results = run_together([lambda: create(env, key)] * 5)

    assert not [r for r in results if isinstance(r, Exception)], results
    assert sum(not r["already_processed"] for r in results) == 1
    assert len({(r["transaction_id"], r["qr_token"]) for r in results}) == 1
    assert env.transfer_count() == 1


def test_concurrent_create_different_keys_all_succeed(env):
    results = run_together([lambda: create(env, uuid4()) for _ in range(3)])
    assert not [r for r in results if isinstance(r, Exception)], results
    assert env.transfer_count() == 3


def test_collect_replay_moves_cash_once(env):
    transaction_id = create(env, uuid4())["transaction_id"]
    key = uuid4()
    assert collect(env, transaction_id, key) == collect(env, transaction_id, key)
    assert env.balance(env.sender) == OPENING_BALANCE + Decimal("102.50")


def test_payout_replay_moves_cash_once(env):
    transaction_id = approved_transfer(env)
    key = uuid4()
    assert payout(env, transaction_id, key) == payout(env, transaction_id, key)
    assert env.balance(env.receiver) == OPENING_BALANCE - Decimal("100.00")


def test_payout_key_reuse_for_another_transfer_conflicts(env):
    first, second = approved_transfer(env), approved_transfer(env)
    key = uuid4()
    payout(env, first, key)
    with pytest.raises(service.IdempotencyConflict):
        payout(env, second, key)
    assert env.balance(env.receiver) == OPENING_BALANCE - Decimal("100.00")


def test_concurrent_payout_same_key_pays_once(env):
    transaction_id = approved_transfer(env)
    key = uuid4()
    results = run_together([lambda: payout(env, transaction_id, key)] * 5)

    assert not [r for r in results if isinstance(r, Exception)], results
    assert len(set(results)) == 1
    assert env.balance(env.receiver) == OPENING_BALANCE - Decimal("100.00")


def test_concurrent_payout_different_keys_pays_once(env):
    transaction_id = approved_transfer(env)
    results = run_together([lambda: payout(env, transaction_id, uuid4())] * 4)

    assert sum(not isinstance(r, Exception) for r in results) == 1, results
    assert env.balance(env.receiver) == OPENING_BALANCE - Decimal("100.00")


def test_failed_payout_stores_nothing_and_key_can_be_retried(env):
    transaction_id = create(env, uuid4())["transaction_id"]
    key = uuid4()
    with pytest.raises(Exception, match="not approved"):
        payout(env, transaction_id, key)
    assert env.scalar(
        "SELECT count(*) FROM idempotency_records WHERE idempotency_key = :k", k=key
    ) == 0

    collect(env, transaction_id, uuid4())
    assert payout(env, transaction_id, key)


def test_failure_to_store_record_rolls_back_payout(env, monkeypatch):
    transaction_id = approved_transfer(env)

    def fail(**kwargs):
        raise RuntimeError("storage failed")

    monkeypatch.setattr(service, "_store_idempotency_record", fail)
    with pytest.raises(RuntimeError):
        payout(env, transaction_id, uuid4())
    assert env.balance(env.receiver) == OPENING_BALANCE


def test_record_is_linked_to_user_and_operation_without_plain_qr(env):
    key = uuid4()
    result = create(env, key)
    with env.Session() as db:
        record = db.execute(
            text("SELECT * FROM idempotency_records WHERE idempotency_key = :k"),
            {"k": key},
        ).mappings().one()
    assert record["user_id"] == env.sender.user_id
    assert record["operation_type"] == "create_transfer"
    assert record["resource_id"] == result["transaction_id"]
    assert result["qr_token"] not in str(record["response_body"])


def test_replay_after_encryption_key_change_never_returns_ciphertext(env, monkeypatch):
    key = uuid4()
    first = create(env, key)
    monkeypatch.setattr(service.settings, "IDEMPOTENCY_ENCRYPTION_KEY", "rotated")
    replay = create(env, key)
    assert replay["transaction_id"] == first["transaction_id"]
    assert replay["qr_token"] is None


def test_http_create_and_payout_flow(env, api):
    key = uuid4()
    first = api("/transfers", env.payload, env.sender, key)
    replay = api("/transfers", env.payload, env.sender, key)
    assert (first.status_code, replay.status_code) == (201, 201), first.text
    assert replay.json() == {**first.json(), "already_processed": True}

    changed = {**env.payload, "amount": "101.00"}
    assert api("/transfers", changed, env.sender, key).status_code == 409
    assert api("/transfers", env.payload, env.receiver, key).status_code == 409

    transaction_id = first.json()["transaction_id"]
    collect(env, transaction_id, uuid4())
    path = f"/transfers/{transaction_id}/payout"
    body = {"cashbox_id": env.receiver.cashbox_id}
    pay_key = uuid4()
    paid = api(path, body, env.receiver, pay_key)
    paid_again = api(path, body, env.receiver, pay_key)
    assert paid.status_code == paid_again.status_code == 200, paid.text
    assert paid.json() == paid_again.json()

    other = {"cashbox_id": env.sender.cashbox_id}
    assert api(path, other, env.receiver, pay_key).status_code == 409


def test_http_requires_key(env, api):
    assert api("/transfers", env.payload, env.sender, None).status_code == 400
    for action in ("collect", "payout"):
        response = api(f"/transfers/1/{action}", {"cashbox_id": 1}, env.sender, None)
        assert response.status_code == 400
    assert env.transfer_count() == 0


def test_http_accepts_body_key_and_rejects_mismatch(env, api):
    body = {**env.payload, "idempotency_key": str(uuid4())}
    assert api("/transfers", body, env.sender, uuid4()).status_code == 400
    first = api("/transfers", body, env.sender, None)
    assert first.status_code == 201, first.text
    assert api("/transfers", body, env.sender, None).json()["already_processed"] is True
    assert env.transfer_count() == 1


def test_key_cannot_be_reused_for_another_operation(env):
    key = uuid4()
    transaction_id = create(env, key)["transaction_id"]
    with pytest.raises(service.IdempotencyConflict):
        collect(env, transaction_id, key)
    collect(env, transaction_id, uuid4())
    with pytest.raises(service.IdempotencyConflict):
        payout(env, transaction_id, key)
    assert env.balance(env.receiver) == OPENING_BALANCE


def test_concurrent_collect_and_payout_with_one_key_run_one_operation(env):
    pending = create(env, uuid4())["transaction_id"]
    approved = approved_transfer(env)
    key = uuid4()
    results = run_together([
        lambda: service_call(env, "collect_transfer", pending, key),
        lambda: service_call(env, "payout_transfer", approved, key),
    ])
    assert sum(isinstance(r, service.IdempotencyConflict) for r in results) == 1, results


def service_call(env, name, transaction_id, key):
    side = env.receiver if name == "payout_transfer" else env.sender
    with env.Session() as db:
        return getattr(service, name)(
            db, transaction_id, side.cashbox_id, side.user_id, key
        )


def staff(side, *permissions):
    flags = {field: False for field in PERMISSION_FIELDS.values()}
    flags.update({f"can_{name}": True for name in permissions})
    return SimpleNamespace(
        user_id=side.user_id, branch_id=side.branch_id, role="employee", **flags
    )


def test_http_responses_describe_the_transfer(env, api):
    created = api("/transfers", env.payload, env.sender, uuid4()).json()
    view = created["transfer"]
    assert view["transfer_reference"].startswith("FX-")
    assert (view["amount"], view["fee_amount"]) == ("100.00", "2.50")
    assert view["currency_code"] == "USD"
    assert view["transaction_status"] == "pending"
    assert view["cashbox_ids"] == [env.sender.cashbox_id]

    cashier = staff(env.receiver, "payout_transfers")
    path = f"/transfers/reference/{view['transfer_reference']}"
    seen = api.get(path, cashier)
    assert seen.status_code == 200, seen.text
    # Nobody was paid for yet: the other branch learns the amounts, but no names.
    hidden = {name: None for name in view
              if name.startswith(("sender_", "beneficiary_"))}
    assert view["sender_name"] == view["beneficiary_name"] == "Test"
    # Only the sending branch may cancel it.
    assert view["can_cancel"] is True
    assert seen.json() == {**view, **hidden, "cashbox_ids": [env.receiver.cashbox_id],
                           "can_cancel": False}
    by_qr = api("/transfers/qr/lookup", {"qr_token": created["qr_token"]}, cashier, None)
    assert by_qr.json() == seen.json()


def test_every_record_keeps_the_qr_code(env, api, engine, monkeypatch):
    created = api("/transfers", env.payload, env.sender, uuid4()).json()
    token, number = created["qr_token"], created["transaction_id"]
    assert created["transfer"]["qr_token"] == token

    def shown():
        rows = [api.get("/transfers", side).json()[0] for side in (env.sender, env.receiver)]
        scanned = api("/transfers/qr/lookup", {"qr_token": token}, env.receiver, None).json()
        return {(row["transaction_id"], row["qr_token"]) for row in (*rows, scanned)}

    assert shown() == {(number, token)}
    # A code from the time when they ended after minutes.
    with engine.begin() as conn:
        conn.execute(text("UPDATE transactions SET qr_expires_at = now() - interval '9 days'"
                          " WHERE transaction_id = :t"), {"t": number})
    for step, side in (("collect", env.sender), ("payout", env.receiver)):
        done = api(f"/transfers/{number}/{step}", {"cashbox_id": side.cashbox_id}, side, uuid4())
        assert done.status_code == 200, done.text
        assert done.json()["transfer"]["qr_token"] == token
        assert shown() == {(number, token)}
    # The code finds a paid transfer, but never pays it again.
    again = api(f"/transfers/{number}/payout", {"cashbox_id": env.receiver.cashbox_id},
                env.receiver, uuid4())
    assert again.status_code == 400

    monkeypatch.setattr(service.settings, "IDEMPOTENCY_ENCRYPTION_KEY", "rotated")
    assert api.get("/transfers", env.sender).json()[0]["qr_token"] is None


def test_http_list_is_limited_to_the_branches_of_the_transfer(env, api, engine):
    reference = api("/transfers", env.payload, env.sender, uuid4()).json()[
        "transfer"]["transfer_reference"]
    for side in (env.sender, env.receiver):
        rows = api.get("/transfers", staff(side, "payout_transfers"))
        assert [row["transfer_reference"] for row in rows.json()] == [reference]
    assert api.get("/transfers", env.sender, search=reference[3:20].upper()).json()
    assert api.get("/transfers", env.sender, search="no-such-name").json() == []
    assert api.get("/transfers", env.sender, created_to="2020-01-01T00:00:00Z").json() == []
    stranger = SimpleNamespace(user_id=0, branch_id=0, role="manager")
    assert api.get("/transfers", stranger).json() == []


def test_http_permissions_are_enforced(env, api):
    issuer = staff(env.sender, "issue_transfers")
    cashier = staff(env.receiver, "payout_transfers")
    nobody = staff(env.sender)
    assert api("/transfers", env.payload, cashier, uuid4()).status_code == 403
    created = api("/transfers", env.payload, issuer, uuid4()).json()
    base = f"/transfers/{created['transaction_id']}"
    box = {"cashbox_id": env.sender.cashbox_id}
    assert api(f"{base}/collect", box, cashier, uuid4()).status_code == 403
    assert api(f"{base}/payout", box, issuer, uuid4()).status_code == 403
    assert api("/transfers/qr/lookup", {"qr_token": "x"}, issuer, None).status_code == 403
    for path in ("/transfers", "/transfers/currencies", "/transfers/reference/x"):
        assert api.get(path, nobody).status_code == 403
    assert api.get("/transfers/currencies", issuer).status_code == 200


def test_http_branch_rules_are_enforced_and_explained(env, api):
    transaction_id = create(env, uuid4())["transaction_id"]
    # Another branch can neither collect it nor use the sending branch's cashbox.
    for box in (env.receiver, env.sender):
        response = api(
            f"/transfers/{transaction_id}/collect",
            {"cashbox_id": box.cashbox_id}, env.receiver, uuid4(),
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid collection employee"
    collect(env, transaction_id, uuid4())
    response = api(
        f"/transfers/{transaction_id}/payout",
        {"cashbox_id": env.sender.cashbox_id}, env.receiver, uuid4(),
    )
    assert response.json()["detail"] == "Employee does not belong to payout branch"


def test_http_refused_key_is_marked(env, api):
    key = uuid4()
    api("/transfers", env.payload, env.sender, key)
    refused = api("/transfers", {**env.payload, "amount": "1.00"}, env.sender, key)
    assert refused.headers["Idempotency-Status"] == "conflict"
    closed = api("/transfers", {**env.payload, "receiving_branch_id": 2**30},
                 env.sender, uuid4())
    assert closed.status_code == 409
    assert "Idempotency-Status" not in closed.headers


def test_http_concurrent_duplicates_have_one_effect(env, engine):
    """Five simultaneous HTTP requests per step, each with its own connection."""
    def override_db():
        with env.Session() as db:
            yield db

    current = {}
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    try:
        with TestClient(app) as client:
            def step(path, body, user):
                current["user"] = user
                headers = {"Idempotency-Key": str(uuid4())}
                replies = run_together(
                    [lambda: client.post(path, json=body, headers=headers)] * 5
                )
                assert {r.status_code for r in replies} <= {200, 201}, replies
                return [r.json() for r in replies]

            created = step("/transfers", env.payload, env.sender)
            assert len({r["qr_token"] for r in created}) == 1
            base = f"/transfers/{created[0]['transaction_id']}"
            collected = step(f"{base}/collect", {"cashbox_id": env.sender.cashbox_id}, env.sender)
            paid = step(f"{base}/payout", {"cashbox_id": env.receiver.cashbox_id}, env.receiver)
    finally:
        app.dependency_overrides.clear()
    assert len({r["journal_entry_id"] for r in collected}) == 1
    assert len({r["journal_entry_id"] for r in paid}) == 1
    assert env.transfer_count() == 1
    assert env.balance(env.sender) == OPENING_BALANCE + Decimal("102.50")
    assert env.balance(env.receiver) == OPENING_BALANCE - Decimal("100.00")
