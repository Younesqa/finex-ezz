"""PostgreSQL tests of payouts at another branch than the receiving one (FIN-02).

A sends to B, whose manager may let C pay; D has nothing to do with it. Over HTTP, and
with SQL as the login of the API.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    overtake,
    sqlstates,
    wait_for_blocked,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import attacker  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    OPENING_BALANCE,
    app_engine,
    approved_transfer,
    create,
    engine,
    env,
    pytestmark,
)

PATH = "/api/payout-authorizations"
REASON = "المستفيد موجود في مدينة أخرى"
DECISION = re.compile("finex_api_decide_payout_authorization")
PAYMENT = re.compile("finex_api_payout_transfer")
REQUEST = re.compile("finex_api_request_payout_authorization")


@pytest.fixture
def desk(world, engine):  # noqa: F811
    """The four branches, one collected transfer from A to B, and the calls of the app."""
    def person(branch_id, role="employee", can_pay=True):
        name = f"pay-{uuid4().hex[:10]}"
        user_id = world.owner(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                  can_payout_transfers)
               VALUES (:b, :n, :n, 'x', :r, :p) RETURNING user_id""",
            b=branch_id, n=name, r=role, p=can_pay)
        box = world.owner(
            """UPDATE cashboxes SET balance = :m WHERE user_id = :u AND currency_id = :c
               RETURNING cashbox_id""",
            m=OPENING_BALANCE, u=user_id, c=world.payload["currency_id"])
        found = SimpleNamespace(user_id=user_id, branch_id=branch_id, cashbox_id=box,
                                name=name)
        world.headers(found)
        return found

    def branch(name):
        branch_id = world.owner(
            """INSERT INTO branches (branch_name, location, phone)
               VALUES (:n, 'x', '0') RETURNING branch_id""", n=f"{name}-{uuid4().hex[:8]}")
        return SimpleNamespace(branch_id=branch_id, manager=person(branch_id, "manager"),
                               clerk=person(branch_id))

    def side(manager):
        world.headers(manager)
        return SimpleNamespace(branch_id=manager.branch_id, manager=manager,
                               clerk=person(manager.branch_id))

    def call(actor, method, path, body=None, key=None):
        headers = world.headers(actor)
        if key:
            headers = {**headers, "Idempotency-Key": str(key)}
        return world.http.request(method, path, json=body, headers=headers)

    def reference(transaction_id):
        return world.owner("SELECT transfer_reference FROM transactions"
                            " WHERE transaction_id = :t", t=transaction_id)

    def ask(actor, transaction_id=None, reason=REASON):
        return call(actor, "POST", PATH, {
            "transfer_reference": reference(transaction_id or d.transfer), "reason": reason})

    def approve(actor, authorization):
        return call(actor, "POST", f"{PATH}/{authorization}/approve")

    def reject(actor, authorization, reason="لا نوافق على الصرف"):
        return call(actor, "POST", f"{PATH}/{authorization}/reject", {"reason": reason})

    def pay(actor, transaction_id=None, key=None, box=None):
        return call(actor, "POST", f"/transfers/{transaction_id or d.transfer}/payout",
                    {"cashbox_id": box or actor.cashbox_id}, key or uuid4())

    def requested(actor=None, transaction_id=None):
        response = ask(actor or d.c.clerk, transaction_id)
        assert response.status_code == 201, response.text
        return response.json()["authorization_id"]

    def approved(actor=None, transaction_id=None):
        authorization = requested(actor, transaction_id)
        response = approve(d.b.manager, authorization)
        assert response.status_code == 200, response.text
        return authorization

    def row(authorization):
        with engine.connect() as conn:
            return conn.execute(text("SELECT * FROM payout_authorizations"
                                     " WHERE authorization_id = :a"),
                                {"a": authorization}).one()

    def events(authorization):
        with engine.connect() as conn:
            return conn.execute(text(
                """SELECT * FROM payout_authorization_events WHERE authorization_id = :a
                   ORDER BY event_id"""), {"a": authorization}).all()

    def as_superuser(sql, **params):
        """Past the triggers, to bring about what otherwise takes a day."""
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text(sql), params)

    def expire_in(authorization, seconds):
        as_superuser(
            """UPDATE payout_authorizations SET
                   decided_at = x.t - interval '24 hours', expires_at = x.t
               FROM (SELECT clock_timestamp() + make_interval(secs => :s) AS t) x
               WHERE authorization_id = :a""", a=authorization, s=seconds)

    def cancel(transaction_id=None):
        """The application cannot cancel yet, so the owner of the database does."""
        with engine.begin() as conn:
            for sql in ("UPDATE transactions SET transaction_status = 'cancelled'",
                        "UPDATE transfer_details SET payout_status = 'cancelled'"):
                conn.execute(text(f"{sql} WHERE transaction_id = :t"),
                             {"t": transaction_id or d.transfer})

    def money(transaction_id=None):
        """Everything that a payout writes."""
        with engine.connect() as conn:
            t = {"t": transaction_id or d.transfer}
            return [conn.execute(text(sql), t).all() for sql in (
                "SELECT * FROM transactions WHERE transaction_id = :t",
                "SELECT * FROM transfer_details WHERE transaction_id = :t",
                "SELECT * FROM cashbox_transactions WHERE transaction_id = :t ORDER BY 1",
                """SELECT l.* FROM journal_entries e JOIN journal_entry_lines l
                   USING (entry_id) WHERE e.transaction_id = :t ORDER BY l.line_id""",
                "SELECT cashbox_id, balance FROM cashboxes ORDER BY 1",
                "SELECT count(*) FROM idempotency_records WHERE resource_id = :t",
            )]

    d = SimpleNamespace(
        a=side(world.manager), b=side(world.other_manager), c=branch("c"), d=branch("d"),
        person=person, call=call, ask=ask, approve=approve, reject=reject, pay=pay,
        requested=requested, approved=approved, row=row, events=events, money=money,
        expire_in=expire_in, cancel=cancel, reference=reference, world=world,
        as_superuser=as_superuser, owner_engine=engine, new=lambda: approved_transfer(world))
    d.transfer = d.new()
    return d


def refused(response, *statuses):
    assert response.status_code in statuses, response.text
    assert "authorization_" not in response.text and "SELECT" not in response.text
    return response.json()["detail"]


# The workflow


def test_the_receiving_branch_pays_without_authorization(desk):
    assert desk.pay(desk.b.clerk).status_code == 200
    assert desk.pay(desk.b.manager, desk.new()).status_code == 200
    assert desk.world.owner("SELECT count(*) FROM payout_authorizations"
                             " WHERE transaction_id = :t", t=desk.transfer) == 0


def test_no_other_branch_pays_without_authorization(desk):
    before = desk.money()
    for side in (desk.a, desk.c, desk.d):
        for actor in (side.clerk, side.manager):
            refused(desk.pay(actor), 403)
    assert desk.money() == before
    # Nor does the answer tell which transfers exist.
    unknown = desk.pay(desk.c.clerk, 2**31 - 1)
    assert (unknown.status_code, unknown.json()) == (
        403, desk.pay(desk.c.clerk).json())


def test_approved_branch_pays_once(desk):
    asked = desk.ask(desk.c.clerk)
    assert asked.status_code == 201, asked.text
    body = asked.json()
    authorization = body["authorization_id"]
    assert (body["status"], body["receiving_branch_id"], body["payout_branch_id"],
            body["requested_by_user_id"], body["transaction_id"], body["expires_at"]) == (
        "pending", desk.b.branch_id, desk.c.branch_id, desk.c.clerk.user_id,
        desk.transfer, None)

    done = desk.approve(desk.b.manager, authorization)
    assert done.status_code == 200 and done.json()["status"] == "approved", done.text
    row = desk.row(authorization)
    assert (row.expires_at - row.decided_at).total_seconds() == 24 * 3600
    assert row.decided_by_user_id == desk.b.manager.user_id

    # Not by whoever asked, but by the branch: another employee of C pays.
    key = uuid4()
    paid = desk.pay(desk.c.manager, key=key)
    assert paid.status_code == 200, paid.text
    entry = paid.json()["journal_entry_id"]
    row = desk.row(authorization)
    assert (row.status, row.used_by_user_id, row.payout_entry_id) == (
        "used", desk.c.manager.user_id, entry)
    assert row.decided_at < row.used_at < row.expires_at
    world = desk.world  # noqa: F811
    assert world.owner("SELECT balance FROM cashboxes WHERE cashbox_id = :c",
                        c=desk.c.manager.cashbox_id) == OPENING_BALANCE - 100
    assert world.owner("""SELECT ARRAY[receiving_branch_id, payout_branch_id, payout_user_id]
                           FROM transfer_details WHERE transaction_id = :t""",
                        t=desk.transfer) == [
        desk.b.branch_id, desk.c.branch_id, desk.c.manager.user_id]
    assert world.owner(
        """SELECT sum(debit) = sum(credit) AND sum(debit_usd) = sum(credit_usd)
                  AND bool_and(e.entry_status = 'posted' AND e.branch_id = :b)
           FROM journal_entries e JOIN journal_entry_lines USING (entry_id)
           WHERE entry_id = :e""", e=entry, b=desk.c.branch_id) is True

    # The same request is answered again; a new one finds the authorization used.
    before = desk.money()
    replay = desk.pay(desk.c.manager, key=key)
    assert (replay.status_code, replay.json()["journal_entry_id"]) == (200, entry)
    refused(desk.pay(desk.c.manager), 409)
    refused(desk.pay(desk.b.clerk), 400)
    assert desk.money() == before


def test_audit_names_everybody(desk):
    authorization = desk.approved()
    entry = desk.pay(desk.c.clerk).json()["journal_entry_id"]
    rejected = desk.requested(transaction_id=desk.new())
    assert desk.reject(desk.b.manager, rejected).status_code == 200
    asked, approved, used = desk.events(authorization)
    for event in (asked, approved, used):
        assert (event.transaction_id, event.receiving_branch_id, event.payout_branch_id,
                event.requested_by_user_id) == (
            desk.transfer, desk.b.branch_id, desk.c.branch_id, desk.c.clerk.user_id)
    assert (asked.action, asked.actor_user_id, asked.reason, asked.decided_by_user_id) == (
        "requested", desk.c.clerk.user_id, REASON, None)
    assert (approved.action, approved.actor_user_id, approved.decided_by_user_id) == (
        "approved", desk.b.manager.user_id, desk.b.manager.user_id)
    assert (used.action, used.actor_user_id, used.decided_by_user_id,
            used.payout_entry_id) == (
        "used", desk.c.clerk.user_id, desk.b.manager.user_id, entry)
    last = desk.events(rejected)[-1]
    assert (last.action, last.reason) == ("rejected", "لا نوافق على الصرف")


def test_who_sees_a_request(desk):
    authorization = desk.requested()
    path = f"{PATH}/{authorization}"

    def seen(actor):
        listed = desk.call(actor, "GET", PATH).json()
        one = desk.call(actor, "GET", path).status_code
        assert (one == 200) == (authorization in [r["authorization_id"] for r in listed])
        return one

    assert [seen(a) for a in (desk.c.clerk, desk.c.manager, desk.b.manager)] == [200] * 3
    # B's employees do not decide; A and D have no part in it.
    assert [seen(a) for a in (desk.b.clerk, desk.a.manager, desk.a.clerk,
                              desk.d.manager, desk.d.clerk)] == [404] * 5
    nobody = desk.person(desk.c.branch_id, can_pay=False)
    refused(desk.call(nobody, "GET", path), 403)
    # Nothing about the customer, the beneficiary or the amount.
    body = desk.call(desk.c.clerk, "GET", path).json()
    assert not [k for k in body if re.search("customer|beneficiary|sender|amount|phone", k)]
    listed = desk.call(desk.b.manager, "GET", f"{PATH}?status=approved").json()
    assert authorization not in [r["authorization_id"] for r in listed]


def test_requests_are_checked(desk):
    # The branch comes from the account, never from the request.
    forged = desk.call(desk.c.clerk, "POST", PATH, {
        "transfer_reference": desk.reference(desk.transfer), "reason": REASON,
        "payout_branch_id": desk.d.branch_id})
    assert forged.status_code == 422
    assert desk.ask(desk.c.clerk, reason="  x  ").status_code == 422
    refused(desk.call(desk.c.clerk, "POST", PATH,
                      {"transfer_reference": "FX-none", "reason": REASON}), 404)
    refused(desk.ask(desk.person(desk.c.branch_id, can_pay=False)), 403)
    refused(desk.ask(desk.b.clerk), 409)       # B needs none
    uncollected = create(desk.world, uuid4())["transaction_id"]
    refused(desk.ask(desk.c.clerk, uncollected), 409)

    authorization = desk.requested()
    refused(desk.ask(desk.c.manager), 409)     # one open request for each branch
    other = desk.requested(desk.d.clerk)       # but another branch may ask as well
    assert desk.approve(desk.b.manager, authorization).status_code == 200
    refused(desk.ask(desk.c.manager), 409)
    refused(desk.approve(desk.b.manager, other), 409)   # one approval for each transfer
    assert desk.row(other).status == "pending"
    assert desk.reject(desk.b.manager, other).status_code == 200


# Who decides


def test_only_a_manager_of_the_receiving_branch_decides(desk):
    authorization = desk.requested(desk.c.manager)
    before = desk.row(authorization)
    for actor, status in ((desk.a.manager, 404), (desk.d.manager, 404),   # sender, third
                          (desk.c.manager, 403),                          # whoever asked
                          (desk.b.clerk, 403), (desk.c.clerk, 403)):      # employees
        refused(desk.approve(actor, authorization), status)
        refused(desk.reject(actor, authorization), status)
    assert desk.row(authorization) == before
    assert len(desk.events(authorization)) == 1


@pytest.mark.parametrize("change, status", [
    ("is_active = false", 401), ("must_change_password = true", 403),
    ("role = 'employee'", 401),     # a demotion ends the sessions
])
def test_a_manager_without_standing_cannot_approve(desk, attacker, change, status):  # noqa: F811
    authorization = desk.requested()
    former = desk.person(desk.b.branch_id, "manager")
    desk.world.owner(f"UPDATE users SET {change} WHERE user_id = :u", u=former.user_id)
    assert desk.approve(former, authorization).status_code == status
    attacker.refused("42501", (
        "SELECT finex_api_decide_payout_authorization(:a, true, NULL)",
        {"a": authorization}), actor=former)
    assert desk.row(authorization).status == "pending"


@pytest.mark.parametrize("change", [
    "is_active = false", "role = 'employee'", "branch_id = :other"])
def test_an_approval_falls_with_its_manager(desk, change):
    gone = desk.person(desk.b.branch_id, "manager")
    authorization = desk.requested()
    assert desk.approve(gone, authorization).status_code == 200
    desk.world.owner("UPDATE cashboxes SET balance = 0 WHERE user_id = :u", u=gone.user_id)
    params = {"other": desk.d.branch_id} if ":other" in change else {}
    desk.world.owner(f"UPDATE users SET {change} WHERE user_id = :u", u=gone.user_id, **params)
    before = desk.money()
    refused(desk.pay(desk.c.clerk), 409)
    assert desk.money() == before
    # It does not block a new one.
    again = desk.approved()
    assert desk.row(authorization).status == "invalid"
    assert desk.pay(desk.c.clerk).status_code == 200
    assert desk.row(again).status == "used"


# What an authorization is good for


def test_pending_and_rejected_requests_allow_nothing(desk):
    authorization = desk.requested()
    before = desk.money()
    refused(desk.pay(desk.c.clerk), 403)
    assert desk.call(desk.b.manager, "POST", f"{PATH}/{authorization}/reject",
                     {}).status_code == 422
    assert desk.reject(desk.b.manager, authorization).status_code == 200
    refused(desk.pay(desk.c.clerk), 403)
    refused(desk.approve(desk.b.manager, authorization), 409)   # a decision is final
    assert desk.money() == before
    assert desk.requested() != authorization


def test_authorization_is_for_one_branch_and_one_transfer(desk):
    authorization, other = desk.approved(), desk.new()
    before = desk.money(), desk.money(other)
    for actor in (desk.a.clerk, desk.a.manager, desk.d.clerk, desk.d.manager):
        refused(desk.pay(actor), 403)
    refused(desk.pay(desk.c.clerk, other), 403)
    # C's right with D's or B's cashbox is no way around it either.
    for owner in (desk.d.clerk, desk.b.clerk):
        refused(desk.pay(desk.c.clerk, box=owner.cashbox_id), 400, 403)
    assert (desk.money(), desk.money(other)) == before
    assert desk.row(authorization).status == "approved"


def test_a_failed_payout_does_not_use_it_up(desk):
    authorization = desk.approved()
    row, before = desk.row(authorization), desk.money()
    refused(desk.pay(desk.c.clerk, box=desk.c.manager.cashbox_id), 403)
    assert (desk.row(authorization), desk.money()) == (row, before)
    desk.world.owner("UPDATE cashboxes SET balance = 5 WHERE cashbox_id = :c",
                     c=desk.c.clerk.cashbox_id)
    assert "Insufficient" in refused(desk.pay(desk.c.clerk), 400)
    assert desk.row(authorization) == row and len(desk.events(authorization)) == 2
    desk.world.owner("UPDATE cashboxes SET balance = 500 WHERE cashbox_id = :c",
                     c=desk.c.clerk.cashbox_id)
    assert desk.pay(desk.c.clerk).status_code == 200


def test_it_ends_after_a_day(desk):
    authorization = desk.approved()
    desk.expire_in(authorization, 60)       # 23:59 hours after the approval
    transfer, desk.transfer = desk.transfer, desk.new()
    assert desk.pay(desk.c.clerk, transfer).status_code == 200

    authorization = desk.approved()
    desk.expire_in(authorization, 0)
    before = desk.money()
    refused(desk.pay(desk.c.clerk), 409)
    assert desk.money() == before
    seen = desk.call(desk.c.clerk, "GET", f"{PATH}/{authorization}").json()
    assert seen["status"] == "expired"
    refused(desk.approve(desk.b.manager, authorization), 409)
    again = desk.approved()                 # a new approval, which records the end
    assert desk.row(authorization).status == "expired"
    assert [e.action for e in desk.events(authorization)] == [
        "requested", "approved", "expired"]
    assert desk.pay(desk.c.clerk).status_code == 200 and desk.row(again).status == "used"


def test_it_ends_with_the_transfer(desk):
    waiting, authorization = desk.requested(desk.d.clerk), desk.approved()
    assert desk.pay(desk.b.clerk).status_code == 200    # B pays after all
    for request in (waiting, authorization):
        assert desk.row(request).status == "invalid"
        assert desk.events(request)[-1].action == "invalid"
    refused(desk.pay(desk.c.clerk), 409)
    refused(desk.approve(desk.b.manager, waiting), 409)
    refused(desk.ask(desk.c.clerk), 409)

    cancelled = desk.new()
    waiting = desk.requested(desk.d.clerk, cancelled)
    authorization = desk.approved(transaction_id=cancelled)
    desk.cancel(cancelled)
    before = desk.money(cancelled)
    assert {desk.row(r).status for r in (waiting, authorization)} == {"invalid"}
    refused(desk.pay(desk.c.clerk, cancelled), 409)
    refused(desk.pay(desk.b.clerk, cancelled), 400)
    refused(desk.approve(desk.b.manager, waiting), 409)
    assert desk.money(cancelled) == before


def test_a_transfer_without_receiving_branch_is_not_guessed(desk, attacker):  # noqa: F811
    desk.as_superuser("UPDATE transfer_details SET receiving_branch_id = NULL"
                      " WHERE transaction_id = :t", t=desk.transfer)
    for actor, status in ((desk.a.clerk, 409), (desk.b.clerk, 403), (desk.c.clerk, 403)):
        refused(desk.pay(actor), status)
    refused(desk.ask(desk.c.clerk), 409)
    set_branch = "UPDATE transfer_details SET receiving_branch_id = :b WHERE transaction_id = :t"
    attacker.refused("42501", (set_branch, {"b": desk.c.branch_id, "t": desk.transfer}),
                     actor=desk.c.manager)
    desk.world.owner(set_branch, b=desk.b.branch_id, t=desk.transfer)
    assert desk.pay(desk.b.clerk).status_code == 200


# SQL as the API's login

PAY = "SELECT finex_api_payout_transfer(:u, :t, :b)"
DECIDE = "SELECT finex_api_decide_payout_authorization(:a, true, NULL)"


def test_sql_cannot_pay_without_proof_or_authorization(desk, attacker):  # noqa: F811
    nobody = desk.person(desk.b.branch_id, can_pay=False)
    before = desk.money()

    def pay(who):
        return PAY, {"u": who.user_id, "t": desk.transfer, "b": who.cashbox_id}

    attacker.refused("42501", pay(desk.b.manager))                          # no proof
    attacker.refused("42501", pay(desk.b.manager), actor=desk.c.manager)    # as another
    attacker.refused("42501", ("SELECT set_config('finex.actor', :p, true)",
                               {"p": f"{desk.b.manager.user_id}:{'0' * 64}"}),
                     pay(desk.b.manager))                                   # forged proof
    attacker.refused("FX403", pay(desk.c.manager), actor=desk.c.manager)
    attacker.refused("42501", pay(nobody), actor=nobody)
    # Rerouting the transfer first does not help.
    for branch in (desk.c.branch_id, None):
        attacker.refused("42501", (
            "UPDATE transfer_details SET receiving_branch_id = :b WHERE transaction_id = :t",
            {"b": branch, "t": desk.transfer}), pay(desk.c.manager), actor=desk.c.manager)
    attacker.refused("42501", ("SELECT finex_payout_transfer_mc(:t, :b, :u)",
                               pay(desk.c.manager)[1]), actor=desk.c.manager)
    assert desk.money() == before


def test_sql_cannot_make_an_authorization(desk, attacker):  # noqa: F811
    authorization = desk.requested()
    decide = (DECIDE, {"a": authorization})
    attacker.refused("42501", decide)
    attacker.refused("42501", ("SELECT set_config('finex.actor', :p, true)",
                               {"p": f"{desk.b.manager.user_id}:{'0' * 64}"}), decide)
    for actor in (desk.c.manager, desk.b.clerk):
        attacker.refused("42501", decide, actor=actor)
    attacker.refused("FX404", decide, actor=desk.d.manager)
    attacker.refused("42501", ("SELECT finex_api_request_payout_authorization(:r, :w)",
                               {"r": desk.reference(desk.transfer), "w": REASON}))
    attacker.refused("42501", (
        "SELECT * FROM finex_api_list_payout_authorizations(NULL, NULL, 0, 10)", {}))
    # The tables, the internal functions and the triggers are out of reach, even for the
    # manager who may approve.
    for sql in (
        "SELECT 1 FROM payout_authorizations",
        "UPDATE payout_authorizations SET status = 'approved'",
        """INSERT INTO payout_authorizations (transaction_id, receiving_branch_id,
               payout_branch_id, reason, requested_by_user_id) VALUES (1, 1, 2, 'x', 1)""",
        "DELETE FROM payout_authorizations",
        "SELECT finex_private.close_stale_payout_authorizations(1)",
        "ALTER TABLE payout_authorizations DISABLE TRIGGER ALL",
    ):
        attacker.refused("42501", (sql, {}), actor=desk.b.manager)
    assert desk.row(authorization).status == "pending"


def test_even_the_owner_needs_a_verified_manager(desk):
    """The triggers hold for the owner of the tables too."""
    authorization = desk.requested()

    def fails(state, sql, **params):
        with pytest.raises(DBAPIError) as error:
            desk.world.owner(sql, **params)
        assert error.value.orig.sqlstate == state, error.value

    fails("42501", """UPDATE payout_authorizations SET status = 'approved',
              decided_by_user_id = :m, decided_at = now(),
              expires_at = now() + interval '24 hours' WHERE authorization_id = :a""",
          m=desk.b.manager.user_id, a=authorization)
    fails("42501", """INSERT INTO payout_authorizations (transaction_id, receiving_branch_id,
              payout_branch_id, reason, requested_by_user_id, status, decided_by_user_id,
              decided_at, expires_at)
          VALUES (:t, :b, :c, 'forged', :u, 'approved', :m, now(),
                  now() + interval '24 hours')""",
          t=desk.transfer, b=desk.b.branch_id, c=desk.d.branch_id, u=desk.d.manager.user_id,
          m=desk.b.manager.user_id)
    # A payout by the internal function needs the authorization all the same.
    fails("FX403", "SELECT finex_payout_transfer_mc(:t, :b, :u)", t=desk.transfer,
          b=desk.c.clerk.cashbox_id, u=desk.c.clerk.user_id)
    assert desk.approve(desk.b.manager, authorization).status_code == 200
    for change in ("payout_branch_id = 1", "transaction_id = 1",
                   "expires_at = expires_at + interval '1 day'", "status = 'pending'",
                   "status = 'expired'", "status = 'used'"):
        fails("FX409", f"UPDATE payout_authorizations SET {change} WHERE authorization_id = :a",
              a=authorization)
    fails("FX409", "DELETE FROM payout_authorizations WHERE authorization_id = :a",
          a=authorization)


def test_audit_events_are_final(desk, attacker):  # noqa: F811
    authorization = desk.approved()
    before = desk.events(authorization)
    for sql in ("UPDATE payout_authorization_events SET reason = 'x'",
                "DELETE FROM payout_authorization_events",
                "TRUNCATE payout_authorization_events",
                """INSERT INTO payout_authorization_events (authorization_id, transaction_id,
                       receiving_branch_id, payout_branch_id, requested_by_user_id, action)
                   VALUES (1, 1, 1, 1, 1, 'approved')"""):
        attacker.refused("42501", (sql, {}), actor=desk.b.manager)
        if not sql.startswith("INSERT"):
            with pytest.raises(DBAPIError) as error:
                desk.world.owner(sql)
            assert error.value.orig.sqlstate == "FX409"
    assert desk.events(authorization) == before


# Races


def test_an_authorization_pays_once_however_many_try(desk, sqlstates):  # noqa: F811
    authorization = desk.approved()
    crowd = [desk.c.clerk, desk.c.manager, desk.b.clerk, desk.b.manager, desk.c.clerk]
    results = run_together([lambda a=a: desk.pay(a) for a in crowd])
    assert sorted(r.status_code for r in results)[0] == 200
    assert sum(r.status_code == 200 for r in results) == 1, [r.text for r in results]
    assert desk.world.owner("""SELECT count(*) FROM cashbox_transactions WHERE
        transaction_id = :t AND transaction_type = 'withdrawal'""", t=desk.transfer) == 1
    by_c = next(r for r in results if r.status_code == 200) in (
        results[0], results[1], results[4])
    assert desk.row(authorization).status == ("used" if by_c else "invalid")
    assert not sqlstates["40P01"]


def test_two_payouts_with_one_authorization(desk, overtake):  # noqa: F811
    authorization = desk.approved()
    first, second = overtake(lambda: desk.pay(desk.c.clerk), lambda: desk.pay(desk.c.manager),
                             after=PAYMENT)
    assert first.status_code == 200, first.text
    refused(second, 409)
    assert desk.row(authorization).used_by_user_id == desk.c.clerk.user_id


def test_conflicting_approvals(desk, overtake):  # noqa: F811
    second_manager = desk.person(desk.b.branch_id, "manager")
    for_c, for_d = desk.requested(), desk.requested(desk.d.clerk)
    first, second = overtake(lambda: desk.approve(desk.b.manager, for_c),
                             lambda: desk.approve(second_manager, for_d), after=DECISION)
    assert first.status_code == 200, first.text
    refused(second, 409)
    assert (desk.row(for_c).status, desk.row(for_d).status) == ("approved", "pending")
    refused(desk.pay(desk.d.clerk), 403)

    desk.transfer = desk.new()              # one request, two opposite decisions
    request = desk.requested()
    first, second = overtake(lambda: desk.reject(desk.b.manager, request),
                             lambda: desk.approve(second_manager, request), after=DECISION)
    assert first.status_code == 200
    refused(second, 409)
    assert desk.row(request).status == "rejected"


def test_simultaneous_requests(desk):
    results = run_together([lambda a=a: desk.ask(a) for a in (
        desk.c.clerk, desk.c.manager, desk.c.clerk, desk.c.manager)])
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]


def test_approval_against_cancellation(desk, overtake):  # noqa: F811
    request = desk.requested()              # the approval is first
    approved, _ = overtake(lambda: desk.approve(desk.b.manager, request), desk.cancel,
                           after=DECISION)
    assert approved.status_code == 200
    assert desk.row(request).status == "invalid"
    refused(desk.pay(desk.c.clerk), 409)

    desk.transfer = desk.new()              # the cancellation is first
    request = desk.requested()
    late = after_waiting(desk, "UPDATE transactions SET transaction_status = 'cancelled'"
                         " WHERE transaction_id = :t",
                         lambda: desk.approve(desk.b.manager, request))
    refused(late, 409)
    assert desk.row(request).status == "invalid"
    refused(desk.pay(desk.c.clerk), 409)


def after_waiting(desk, sql, call, meanwhile=lambda: None):
    """[call] while a transaction of the owner that ran [sql] keeps it waiting."""
    with ThreadPoolExecutor(1) as pool, desk.owner_engine.begin() as conn:
        conn.execute(text(sql), {"t": desk.transfer})
        waiting = pool.submit(call)
        assert wait_for_blocked(desk.owner_engine)
        meanwhile()
        conn.commit()
        return waiting.result(timeout=30)


def test_expiry_during_a_payout(desk):
    """The time that counts is after the locks, not when the payout began."""
    authorization = desk.approved()
    before = desk.money()
    desk.expire_in(authorization, 1.5)
    late = after_waiting(desk, "SELECT 1 FROM transactions WHERE transaction_id = :t FOR UPDATE",
                         lambda: desk.pay(desk.c.clerk), meanwhile=lambda: time.sleep(1.6))
    refused(late, 409)
    assert desk.money() == before and desk.row(authorization).status == "approved"

    # Even when only the last lock of the payout, on the cashbox, is what it waits for.
    transfer, desk.transfer = desk.transfer, desk.new()
    authorization = desk.approved()
    before = desk.money()
    desk.expire_in(authorization, 1.5)
    box = desk.c.clerk.cashbox_id
    late = after_waiting(desk, f"SELECT 1 FROM cashboxes WHERE cashbox_id = {box} FOR UPDATE",
                         lambda: desk.pay(desk.c.clerk), meanwhile=lambda: time.sleep(1.6))
    refused(late, 409)
    assert desk.money() == before


def test_payout_against_a_lost_permission(desk, overtake):  # noqa: F811
    """The right to pay is held until the commit, or gone before the payout."""
    desk.approved()
    take = lambda: desk.world.owner(  # noqa: E731
        "UPDATE users SET can_payout_transfers = false WHERE user_id = :u",
        u=desk.c.clerk.user_id)
    paid, _ = overtake(lambda: desk.pay(desk.c.clerk), take, after=PAYMENT)
    assert paid.status_code == 200
    desk.transfer = desk.new()
    desk.approved(desk.c.manager)
    other = desk.person(desk.c.branch_id)
    late = after_waiting(
        desk, f"UPDATE users SET can_payout_transfers = false WHERE user_id = {other.user_id}",
        lambda: desk.pay(other))
    refused(late, 403)
    assert desk.world.owner("SELECT balance FROM cashboxes WHERE cashbox_id = :c",
                             c=other.cashbox_id) == Decimal(OPENING_BALANCE)
