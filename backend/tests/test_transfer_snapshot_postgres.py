"""PostgreSQL tests: a transfer keeps the beneficiary data of the moment it was collected.

The races use independent connections. Where the order matters, one side is held inside its
transaction until pg_stat_activity shows the other one waiting for a row lock.
"""

import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from app.core.db_actor import act_as
from app.schemas.customer import BeneficiaryUpdate, CustomerUpdate
from app.services import customer_service, transfer_service
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    OPENING_BALANCE,
    api,
    app_engine,
    collect,
    create,
    engine,
    env,
    payout,
    pytestmark,
    run_together,
)

FIRST = {"full_name_ar": "مستفيد أول", "phone": "0591111111", "city": "الخليل",
         "document_type": "passport", "document_number": "AB1234567"}
SECOND = {"full_name_ar": "مستفيد ثان", "phone": "0592222222", "city": "نابلس",
          "document_type": "other", "document_number": "XY-7654321"}
SNAPSHOT = """SELECT beneficiary_name, beneficiary_phone, beneficiary_city, document_type,
                     document_number
              FROM transfer_beneficiary_snapshots WHERE transaction_id = :t"""
FULL = ("beneficiary_name", "beneficiary_phone", "beneficiary_city",
        "beneficiary_document_type", "beneficiary_document_last4")


def shown(data):
    return (*list(data.values())[:4], data["document_number"][-4:])


@pytest.fixture
def desk(env, engine):  # noqa: F811
    def owner(sql, **params):
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.all() if result.returns_rows else None

    def edit(data, beneficiary_id=None):
        with env.Session() as db:
            return customer_service.update_beneficiary(
                db, env.payload["customer_id"], beneficiary_id or env.payload["beneficiary_id"],
                BeneficiaryUpdate(**data), actor_user_id=env.sender.user_id,
                branch_id=env.sender.branch_id)

    def view(transaction_id, side):
        with env.Session() as db:
            found = transfer_service.get_transfer_view(db, transaction_id, side.user_id)
            return tuple(found[name] for name in FULL)

    env.owner, env.edit, env.view = owner, edit, view
    env.issue = lambda: create(env, uuid4())["transaction_id"]
    env.snapshot = lambda t: [tuple(r) for r in owner(SNAPSHOT, t=t)]
    env.entries = lambda t: owner(
        "SELECT entry_number FROM journal_entries WHERE transaction_id = :t", t=t)
    edit(FIRST)
    return env


# --- what is kept -----------------------------------------------------------


def test_the_collection_keeps_exactly_the_data_of_that_moment(desk):
    transaction_id = desk.issue()
    assert desk.snapshot(transaction_id) == []
    desk.edit(SECOND)    # still allowed, and it counts
    before = desk.owner("SELECT clock_timestamp()")[0][0]
    collect(desk, transaction_id, uuid4())
    row = desk.owner("SELECT * FROM transfer_beneficiary_snapshots WHERE transaction_id = :t",
                     t=transaction_id)[0]
    assert row._asdict() == {
        "transaction_id": transaction_id, "sender_name": "Test",
        "beneficiary_name": SECOND["full_name_ar"], "beneficiary_phone": SECOND["phone"],
        "beneficiary_city": SECOND["city"], "document_type": SECOND["document_type"],
        "document_number": SECOND["document_number"], "origin": "collection",
        "captured_at": row.captured_at}
    assert before <= row.captured_at <= desk.owner("SELECT clock_timestamp()")[0][0]


def test_later_edits_change_the_customers_record_but_not_the_transfer(desk):
    collected, waiting = desk.issue(), desk.issue()
    collect(desk, collected, uuid4())
    desk.edit(SECOND)
    with desk.Session() as db:
        customer_service.update_customer(
            db, desk.payload["customer_id"], CustomerUpdate(full_name_ar="اسم جديد"),
            actor_user_id=desk.sender.user_id, branch_id=desk.sender.branch_id)
    for side in (desk.sender, desk.receiver):
        assert desk.view(collected, side) == shown(FIRST)
    assert desk.view(waiting, desk.sender) == shown(SECOND)
    collect(desk, waiting, uuid4())
    assert desk.snapshot(collected) == [tuple(FIRST.values())]
    assert desk.snapshot(waiting) == [tuple(SECOND.values())]
    names = desk.owner("""SELECT sender_name FROM transfer_beneficiary_snapshots
                          WHERE transaction_id IN (:a, :b) ORDER BY transaction_id""",
                       a=collected, b=waiting)
    assert [n for n, in names] == ["Test", "اسم جديد"]

    payout(desk, collected, uuid4())
    assert desk.snapshot(collected) == [tuple(FIRST.values())]
    assert desk.view(collected, desk.receiver) == shown(FIRST)


def test_payout_and_collection_answer_with_the_snapshot(desk, api):  # noqa: F811
    transaction_id = desk.issue()
    path = f"/transfers/{transaction_id}"
    key = uuid4()
    body = {"cashbox_id": desk.sender.cashbox_id}
    first = api(f"{path}/collect", body, desk.sender, key).json()
    desk.edit(SECOND)
    assert api(f"{path}/collect", body, desk.sender, key).json() == first
    paid = api(f"{path}/payout", {"cashbox_id": desk.receiver.cashbox_id}, desk.receiver,
               uuid4())
    for response in (first, paid.json()):
        assert tuple(response["transfer"][name] for name in FULL) == shown(FIRST)
        assert response["transfer"]["beneficiary_data"] == "snapshot"
        assert FIRST["document_number"] not in str(response)
        assert not [name for name in response["transfer"]
                    if name in ("customer_id", "beneficiary_id", "document_number")]


def test_a_committed_operation_is_reported_although_the_account_was_just_disabled(
    desk, api, monkeypatch  # noqa: F811
):
    real = transfer_service.get_transfer_view

    def after_disabling(*args):
        desk.owner("UPDATE users SET is_active = false WHERE user_id = :u",
                   u=desk.sender.user_id)
        return real(*args)

    monkeypatch.setattr(transfer_service, "get_transfer_view", after_disabling)
    response = api("/transfers", desk.payload, desk.sender, uuid4())
    assert (response.status_code, desk.transfer_count()) == (201, 1), response.text
    seen = response.json()["transfer"]
    assert (seen["cashbox_ids"], seen["beneficiary_name"]) == ([], None)


def test_a_short_document_number_is_never_shown_whole(desk):
    desk.edit({"document_type": "other", "document_number": "A7"})
    assert desk.view(desk.issue(), desk.sender)[-1] == "7"
    desk.edit({"document_number": "9"})
    assert desk.view(desk.issue(), desk.sender)[-1] is None


# --- who sees it ------------------------------------------------------------


def test_other_branches_see_names_only_after_the_collection(desk, api, engine):  # noqa: F811
    transaction_id = desk.issue()
    third = SimpleNamespace(role="manager", branch_id=desk.owner(
        """INSERT INTO branches (branch_name, location, phone)
           VALUES (:n, 'x', '0') RETURNING branch_id""", n=f"third-{uuid4().hex[:8]}")[0][0])
    third.user_id = desk.owner(
        """INSERT INTO users (branch_id, full_name, username, password_hash, role)
           VALUES (:b, :n, :n, 'x', 'manager') RETURNING user_id""",
        b=third.branch_id, n=f"third-{uuid4().hex[:8]}")[0][0]
    reference = desk.owner("SELECT transfer_reference FROM transactions"
                           " WHERE transaction_id = :t", t=transaction_id)[0][0]

    def by_reference(side):
        found = api.get(f"/transfers/reference/{reference}", side).json()
        return tuple(found[name] for name in FULL), found["sender_name"]

    def hits(side, name):
        return len(api.get("/transfers", side, search=name).json())

    nothing = ((None,) * 5, None)
    assert by_reference(desk.sender) == (shown(FIRST), "Test")
    assert by_reference(desk.receiver) == by_reference(third) == nothing
    # A hit in a search would reveal the name as well.
    assert (hits(desk.sender, "مستفيد أول"), hits(desk.receiver, "مستفيد أول")) == (1, 0)
    assert hits(desk.receiver, reference) == 1

    collect(desk, transaction_id, uuid4())
    assert by_reference(desk.receiver) == (shown(FIRST), "Test")
    assert hits(desk.receiver, "مستفيد أول") == 1
    assert by_reference(third) == nothing
    assert api.get("/transfers", third).json() == []

    # An approved authorization to pay shows the names, and only while it is valid.
    path = "/api/payout-authorizations"

    def approved():
        asked = api(path, {"transfer_reference": reference, "reason": "المستفيد هنا"}, third, None)
        assert asked.status_code == 201, asked.text
        assert by_reference(third) == nothing
        number = asked.json()["authorization_id"]
        answer = api(f"{path}/{number}/approve", None, desk.receiver, None)
        assert answer.status_code == 200, answer.text
        assert by_reference(third) == (shown(FIRST), "Test")
        return number

    expiring = approved()
    with engine.begin() as conn:    # past the triggers, instead of waiting for a day
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text(
            """UPDATE payout_authorizations SET decided_at = x.t - interval '24 hours',
                   expires_at = x.t
               FROM (SELECT clock_timestamp() - interval '1 second' AS t) x
               WHERE authorization_id = :a"""), {"a": expiring})
    assert by_reference(third) == nothing

    approved()
    box = desk.owner("""UPDATE cashboxes SET balance = 1000
                        WHERE user_id = :u AND currency_id = :c RETURNING cashbox_id""",
                     u=third.user_id, c=desk.payload["currency_id"])[0][0]
    paid = api(f"/transfers/{transaction_id}/payout", {"cashbox_id": box}, third, uuid4())
    assert paid.status_code == 200, paid.text
    # Used up: the branch that paid keeps no access to the names.
    assert paid.json()["transfer"]["beneficiary_name"] is None
    assert by_reference(third) == nothing
    assert by_reference(desk.receiver) == (shown(FIRST), "Test")


def test_without_a_proven_user_the_function_shows_nothing(desk):
    transaction_id = desk.issue()
    collect(desk, transaction_id, uuid4())
    call = text("SELECT count(*) FROM finex_api_transfer_parties(ARRAY[CAST(:t AS integer)])")
    with desk.Session() as db:
        assert db.scalar(call, {"t": transaction_id}) == 0
        db.execute(text("SELECT set_config('finex.actor', :p, true)"),
                   {"p": f"{desk.sender.user_id}:{'0' * 64}"})
        assert db.scalar(call, {"t": transaction_id}) == 0
        act_as(db, desk.sender.user_id)
        assert db.scalar(call, {"t": transaction_id}) == 1


# --- final and all or nothing -----------------------------------------------


@pytest.mark.parametrize("sql", [
    "SELECT * FROM transfer_beneficiary_snapshots",
    """INSERT INTO transfer_beneficiary_snapshots
           (transaction_id, sender_name, beneficiary_name, origin)
       VALUES (:t, 'x', 'x', 'collection')""",
    "UPDATE transfer_beneficiary_snapshots SET beneficiary_name = 'x' WHERE transaction_id = :t",
    "DELETE FROM transfer_beneficiary_snapshots WHERE transaction_id = :t",
    "TRUNCATE transfer_beneficiary_snapshots",
    "UPDATE transactions SET beneficiary_id = NULL WHERE transaction_id = :t",
    "SELECT finex_private.capture_transfer_beneficiary()",
])
def test_the_api_account_cannot_touch_snapshots(desk, sql):
    if desk.Session.kw["bind"].url.username == "postgres":
        pytest.skip("needs FINEX_TEST_APP_DB_URL")
    transaction_id = desk.issue()
    collect(desk, transaction_id, uuid4())
    with desk.Session() as db:
        act_as(db, desk.sender.user_id)
        with pytest.raises(Exception) as refused:
            db.execute(text(sql), {"t": transaction_id} if ":t" in sql else {})
        assert refused.value.orig.sqlstate == "42501"


def test_not_even_the_owner_changes_a_snapshot(desk):
    waiting, transaction_id = desk.issue(), desk.issue()
    collect(desk, transaction_id, uuid4())
    for paid in (False, True):
        if paid:
            payout(desk, transaction_id, uuid4())
        for prefix in ("", "SET LOCAL session_replication_role = replica; "):
            for sql in (
                f"UPDATE transfer_beneficiary_snapshots SET beneficiary_phone = '1'"
                f" WHERE transaction_id = {transaction_id}",
                f"DELETE FROM transfer_beneficiary_snapshots"
                f" WHERE transaction_id = {transaction_id}",
                "TRUNCATE transfer_beneficiary_snapshots",
                f"""INSERT INTO transfer_beneficiary_snapshots
                        (transaction_id, sender_name, beneficiary_name, origin)
                    VALUES ({waiting}, 'x', 'x', 'collection')""",
            ):
                with pytest.raises(Exception, match="is final"):
                    desk.owner(prefix + sql)
        assert desk.snapshot(transaction_id) == [tuple(FIRST.values())]


def test_a_collected_transfer_cannot_be_given_other_parties_or_amounts(desk):
    other = desk.owner("""INSERT INTO beneficiaries (customer_id, full_name_ar)
                          VALUES (:c, 'آخر') RETURNING beneficiary_id""",
                       c=desk.payload["customer_id"])[0][0]
    ils = desk.owner("SELECT currency_id FROM currencies WHERE currency_code = 'ILS'")[0][0]
    changes = {
        "transactions": {"beneficiary_id": other, "customer_id": desk.payload["customer_id"] + 1,
                         "branch_id": desk.receiver.branch_id, "amount": 1,
                         "from_currency_id": ils, "to_currency_id": ils},
        "transfer_details": {"sending_branch_id": desk.receiver.branch_id, "fee_amount": 0,
                             "fee_currency_id": ils},
    }

    def attempt(transaction_id):
        for table, columns in changes.items():
            for column, value in columns.items():
                with pytest.raises(Exception, match="collected transfer are final"):
                    desk.owner(f"UPDATE {table} SET {column} = :v WHERE transaction_id = :t",
                               v=value, t=transaction_id)
        with pytest.raises(Exception, match="receiving branch of a transfer is final"):
            desk.owner("UPDATE transfer_details SET receiving_branch_id = :v"
                       " WHERE transaction_id = :t",
                       v=desk.sender.branch_id, t=transaction_id)

    transaction_id = desk.issue()
    collect(desk, transaction_id, uuid4())
    attempt(transaction_id)
    # Setting the status back opens nothing, and it cannot be collected a second time.
    desk.owner("UPDATE transactions SET transaction_status = 'pending'"
               " WHERE transaction_id = :t", t=transaction_id)
    attempt(transaction_id)
    with pytest.raises(Exception, match="transfer_beneficiary_snapshots_pkey"):
        desk.owner("UPDATE transactions SET transaction_status = 'approved'"
                   " WHERE transaction_id = :t", t=transaction_id)


def test_a_failed_collection_leaves_nothing(desk, monkeypatch):
    transaction_id, key = desk.issue(), uuid4()

    def fail(**_):
        raise RuntimeError("storage failed")

    with monkeypatch.context() as patch:
        # The function has captured and booked everything by now.
        patch.setattr(transfer_service, "_store_idempotency_record", fail)
        with pytest.raises(RuntimeError):
            collect(desk, transaction_id, key)
    with pytest.raises(Exception, match="Wrong collection cashbox"), desk.Session() as db:
        transfer_service.collect_transfer(
            db, transaction_id, desk.receiver.cashbox_id, desk.sender.user_id, uuid4())
    assert desk.snapshot(transaction_id) == desk.entries(transaction_id) == []
    assert desk.balance(desk.sender) == OPENING_BALANCE

    desk.edit(SECOND)
    collect(desk, transaction_id, key)
    assert desk.snapshot(transaction_id) == [tuple(SECOND.values())]


def test_a_repeated_collection_adds_nothing(desk):
    transaction_id, key = desk.issue(), uuid4()
    entry = collect(desk, transaction_id, key)
    desk.edit(SECOND)
    assert collect(desk, transaction_id, key) == entry
    with pytest.raises(Exception, match="not pending"):
        collect(desk, transaction_id, uuid4())
    assert desk.snapshot(transaction_id) == [tuple(FIRST.values())]
    assert len(desk.entries(transaction_id)) == 1


def test_a_failed_payout_leaves_the_snapshot_and_can_be_repeated(desk):
    transaction_id = desk.issue()
    collect(desk, transaction_id, uuid4())
    desk.owner("UPDATE cashboxes SET balance = 1 WHERE cashbox_id = :c",
               c=desk.receiver.cashbox_id)
    with pytest.raises(Exception, match="Insufficient"):
        payout(desk, transaction_id, uuid4())
    assert desk.snapshot(transaction_id) == [tuple(FIRST.values())]
    desk.owner("UPDATE cashboxes SET balance = 1000 WHERE cashbox_id = :c",
               c=desk.receiver.cashbox_id)
    assert payout(desk, transaction_id, uuid4())


def test_nothing_is_paid_without_a_snapshot(desk, api, engine):  # noqa: F811
    transaction_id = desk.issue()
    collect(desk, transaction_id, uuid4())
    with engine.begin() as conn:    # only by switching the protection off
        conn.execute(text("ALTER TABLE transfer_beneficiary_snapshots DISABLE TRIGGER USER"))
        conn.execute(text("DELETE FROM transfer_beneficiary_snapshots WHERE transaction_id = :t"),
                     {"t": transaction_id})
        for name in ("trg_protect_transfer_snapshot", "trg_keep_transfer_snapshots"):
            conn.execute(text(
                f"ALTER TABLE transfer_beneficiary_snapshots ENABLE ALWAYS TRIGGER {name}"))
    refused = api(f"/transfers/{transaction_id}/payout",
                  {"cashbox_id": desk.receiver.cashbox_id}, desk.receiver, uuid4())
    assert refused.status_code == 409, refused.text
    assert desk.balance(desk.receiver) == OPENING_BALANCE
    # The record of today is not passed off as that of the collection.
    assert desk.view(transaction_id, desk.receiver) == (None,) * 5
    with desk.Session() as db:
        found = transfer_service.get_transfer_view(db, transaction_id, desk.sender.user_id)
    assert found["beneficiary_data"] == "not_recorded"


# --- edits against collections ----------------------------------------------


def waiting_for_a_lock(desk):
    return desk.owner("""SELECT count(*) FROM pg_stat_activity
                         WHERE datname = current_database() AND wait_event_type = 'Lock'""")[0][0]


def in_order(desk, first, second):
    """Run [first] up to its commit, start [second], and see it wait before both finish."""
    ready, go = threading.Event(), threading.Event()
    bind = desk.Session.kw["bind"]
    results = {}

    def hold(conn):
        if threading.current_thread().name == "first":
            ready.set()
            assert go.wait(20)

    def run(name, call):
        try:
            results[name] = call()
        except Exception as error:    # noqa: BLE001
            results[name] = error
            ready.set()

    event.listen(bind, "commit", hold)
    try:
        threads = [threading.Thread(target=run, args=("first", first), name="first"),
                   threading.Thread(target=run, args=("second", second), name="second")]
        threads[0].start()
        assert ready.wait(20)
        threads[1].start()
        deadline = time.monotonic() + 10
        while not (waited := waiting_for_a_lock(desk)) and time.monotonic() < deadline:
            time.sleep(0.02)
        go.set()
        for thread in threads:
            thread.join(30)
            assert not thread.is_alive()
    finally:
        go.set()
        event.remove(bind, "commit", hold)
    assert waited, "the second operation did not wait for the first"
    assert not [r for r in results.values() if isinstance(r, Exception)], results


def test_an_edit_that_locks_first_is_captured_whole(desk):
    transaction_id = desk.issue()
    in_order(desk, lambda: desk.edit(SECOND), lambda: collect(desk, transaction_id, uuid4()))
    assert desk.snapshot(transaction_id) == [tuple(SECOND.values())]


def test_an_edit_that_comes_second_misses_the_transfer(desk):
    transaction_id = desk.issue()
    in_order(desk, lambda: collect(desk, transaction_id, uuid4()), lambda: desk.edit(SECOND))
    assert desk.snapshot(transaction_id) == [tuple(FIRST.values())]
    live = desk.owner("SELECT full_name_ar, city FROM beneficiaries WHERE beneficiary_id = :b",
                      b=desk.payload["beneficiary_id"])[0]
    assert tuple(live) == (SECOND["full_name_ar"], SECOND["city"])


@pytest.mark.parametrize("edit_first", (True, False))
def test_the_senders_name_follows_the_same_order(desk, edit_first):
    transaction_id = desk.issue()

    def rename():
        with desk.Session() as db:
            customer_service.update_customer(
                db, desk.payload["customer_id"], CustomerUpdate(full_name_ar="اسم جديد"),
                actor_user_id=desk.sender.user_id, branch_id=desk.sender.branch_id)

    calls = [rename, lambda: collect(desk, transaction_id, uuid4())]
    in_order(desk, *(calls if edit_first else reversed(calls)))
    name = desk.owner("SELECT sender_name FROM transfer_beneficiary_snapshots"
                      " WHERE transaction_id = :t", t=transaction_id)[0][0]
    assert name == ("اسم جديد" if edit_first else "Test")


def test_an_edit_works_on_the_values_that_it_locked(desk):
    """The API reads the customer before the edit locks it; the later edit must not keep
    those old values, neither in the record nor in the audit log."""
    customer_id = desk.payload["customer_id"]

    def rename(name):
        with desk.Session() as db:
            # Referenced, or the session would forget it and read it again anyway.
            read_before = customer_service.get_customer(
                db, customer_id, actor_user_id=desk.sender.user_id,
                branch_id=desk.sender.branch_id)
            assert read_before.full_name_ar == "Test"
            customer_service.update_customer(
                db, customer_id, CustomerUpdate(full_name_ar=name),
                actor_user_id=desk.sender.user_id, branch_id=desk.sender.branch_id)

    in_order(desk, lambda: rename("أول"), lambda: rename("ثان"))
    changes = desk.owner("""SELECT changes->'full_name_ar' FROM customer_audit_events
                            WHERE customer_id = :c AND event_type = 'customer_updated'
                            ORDER BY event_id""", c=customer_id)
    assert [c for c, in changes] == [{"old": "Test", "new": "أول"}, {"old": "أول", "new": "ثان"}]


ROUNDS = 25


def test_races_never_mix_versions_and_never_deadlock(desk, engine):  # noqa: F811
    """Each round releases at once: the collection of two transfers to one beneficiary,
    edits of the beneficiary and of the customer, and the issue of another transfer."""
    deadlocks = "SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()"
    before = desk.owner(deadlocks)[0][0]
    allowed = {tuple(FIRST.values()), tuple(SECOND.values())}
    seen = []

    def rename(name):
        with desk.Session() as db:
            customer_service.update_customer(
                db, desk.payload["customer_id"], CustomerUpdate(full_name_ar=name),
                actor_user_id=desk.sender.user_id, branch_id=desk.sender.branch_id)

    for number in range(ROUNDS):
        first, second = desk.issue(), desk.issue()
        old, new = (FIRST, SECOND) if number % 2 == 0 else (SECOND, FIRST)
        results = run_together([
            lambda: collect(desk, first, uuid4()),
            lambda: desk.edit(new),
            lambda: rename(f"اسم {number}"),
            lambda: collect(desk, second, uuid4()),
            desk.issue,
        ])
        assert not [r for r in results if isinstance(r, Exception)], results
        for transaction_id in (first, second):
            (kept,) = desk.snapshot(transaction_id)
            assert kept in allowed
            seen.append(kept == tuple(new.values()))
            assert len(desk.entries(transaction_id)) == 1
    desk.owner("SELECT pg_stat_force_next_flush()")
    time.sleep(1)
    assert desk.owner(deadlocks)[0][0] == before
    print(f"captured the edit {sum(seen)} times, the older values {len(seen) - sum(seen)} times")


@pytest.mark.parametrize("same_key", (True, False))
def test_simultaneous_collections_book_and_capture_once(desk, same_key):
    transaction_id, key = desk.issue(), uuid4()
    results = run_together(
        [lambda: collect(desk, transaction_id, key if same_key else uuid4())] * 5)
    done = [r for r in results if not isinstance(r, Exception)]
    assert len(done) == (5 if same_key else 1) and len(set(done)) == 1, results
    assert len(desk.snapshot(transaction_id)) == len(desk.entries(transaction_id)) == 1
    assert desk.balance(desk.sender) == OPENING_BALANCE + 100 + desk.owner(
        "SELECT fee_amount FROM transfer_details WHERE transaction_id = :t",
        t=transaction_id)[0][0]
