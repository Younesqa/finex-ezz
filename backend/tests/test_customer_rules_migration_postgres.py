"""PostgreSQL tests of migration 79b934a63d3e with existing customers and transfers.

It runs on copies of the test database, which are dropped again.
"""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from tests.test_attendance_postgres import _alembic
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    approved_transfer,
    create,
    engine,
    env,
    payout,
    pytestmark,
)

PREVIOUS, REVISION = "e9a3c5f7d182", "79b934a63d3e"
KEPT = ("branches", "users", "customers", "beneficiaries", "customer_audit_events",
        "transactions", "transfer_details", "transaction_items", "cashboxes",
        "cashbox_transactions", "cashbox_journal_links", "journal_entries",
        "journal_entry_lines", "idempotency_records", "payout_authorizations")


@pytest.fixture
def old(env, engine, app_engine):  # noqa: F811
    """A copy of the database with one pending, one collected and one paid transfer."""
    pending = create(env, uuid4())["transaction_id"]
    collected = approved_transfer(env)
    paid = approved_transfer(env)
    payout(env, paid, uuid4())

    name = f"finex_rules_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    engine.dispose()    # CREATE DATABASE needs the source without connections.
    app_engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    copy = create_engine(url, poolclass=NullPool)

    def owner(sql, **params):
        with copy.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.all() if result.returns_rows else None

    def migrate(command, target, fails=None):
        _alembic(url, command, target, fails=fails)
        expected = target if not fails else PREVIOUS if command == "upgrade" else REVISION
        assert owner("SELECT version_num FROM alembic_version") == [(expected,)]

    def contents():
        """Every row of the tables that the migration must leave alone."""
        return {table: owner(f"SELECT md5(string_agg(x::text, '|' ORDER BY x::text))"
                             f" FROM {table} x")[0][0] for table in KEPT}

    def forget_snapshots():
        """Only in the copy, to get back to a database of the previous version. What other
        tests left behind would be refused, too: edits after a collection, and identities
        of several branches."""
        owner("ALTER TABLE transfer_beneficiary_snapshots DISABLE TRIGGER USER")
        owner("DELETE FROM transfer_beneficiary_snapshots")
        owner("DELETE FROM customer_audit_events WHERE event_type LIKE '%_updated'")
        owner("""UPDATE customers c SET document_type = 'other',
                     document_number = document_number || '-' || customer_id
                 WHERE EXISTS (SELECT 1 FROM customers o
                               WHERE o.branch_id <> c.branch_id
                                 AND o.document_type = c.document_type
                                 AND upper(trim(o.document_number))
                                     = upper(trim(c.document_number)))""")

    # From the newest version, whose own migration has its own tests.
    migrate("downgrade", REVISION)
    yield SimpleNamespace(env=env, url=url, owner=owner, migrate=migrate, contents=contents,
                          forget_snapshots=forget_snapshots, pending=pending,
                          collected=collected, paid=paid)
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


def unbalanced(old):
    return old.owner("""SELECT entry_id FROM journal_entry_lines GROUP BY entry_id
                        HAVING sum(debit_usd) <> sum(credit_usd)""")


def add_event(old, transaction_id, kind, fields, offset):
    old.owner(
        """INSERT INTO customer_audit_events
               (customer_id, actor_user_id, branch_id, event_type, changes, created_at)
           SELECT t.customer_id, t.user_id, t.branch_id, :k, CAST(:c AS json),
                  e.created_at + CAST(:o AS interval)
           FROM transactions t JOIN journal_entries e
               ON e.entry_number = 'FINEX-TRANSFER-COLLECT-' || t.transaction_id
           WHERE t.transaction_id = :t""",
        k=kind, c=json.dumps({f: {"old": "a", "new": "b"} for f in fields}),
        o=offset, t=transaction_id)


def test_existing_transfers_survive_and_only_waiting_ones_get_a_snapshot(old):
    old.migrate("downgrade", PREVIOUS, fails="downgrade refused: it would delete the beneficiary")
    old.forget_snapshots()
    old.migrate("downgrade", PREVIOUS)
    before = old.contents()
    # Edits before the collection, or of fields that no transfer keeps, do no harm.
    add_event(old, old.collected, "beneficiary_updated", ["full_name_ar"], "-1 hour")
    add_event(old, old.collected, "beneficiary_updated", ["address"], "1 hour")
    add_event(old, old.collected, "customer_updated", ["phone"], "1 hour")
    before["customer_audit_events"] = old.contents()["customer_audit_events"]

    old.migrate("upgrade", REVISION)
    assert old.contents() == before
    assert unbalanced(old) == []
    rows = dict(old.owner("SELECT transaction_id, origin FROM transfer_beneficiary_snapshots"))
    assert rows[old.collected] == "migration"
    assert old.pending not in rows and old.paid not in rows
    # The upgraded database keeps the rules: a backfilled snapshot is as final as any.
    with pytest.raises(Exception, match="is final"):
        old.owner("DELETE FROM transfer_beneficiary_snapshots")

    # Nothing is lost while a backfilled snapshot equals the current record.
    old.migrate("downgrade", PREVIOUS)
    assert old.contents() == before
    old.migrate("upgrade", REVISION)
    assert old.contents() == before
    old.owner("UPDATE beneficiaries SET city = 'x' WHERE beneficiary_id = :b",
              b=old.env.payload["beneficiary_id"])
    old.migrate("downgrade", PREVIOUS, fails="downgrade refused: it would delete the beneficiary")


def test_upgrade_refuses_inconsistent_data_and_names_it(old):
    old.forget_snapshots()
    old.migrate("downgrade", PREVIOUS)
    before = old.contents()
    customer, person = (old.env.payload[k] for k in ("customer_id", "beneficiary_id"))
    receiver, sender = old.env.receiver.branch_id, old.env.sender.branch_id
    stranger = old.owner(
        """INSERT INTO customers (full_name_ar, document_type, document_number, branch_id)
           VALUES ('x', 'passport', :n, :b) RETURNING customer_id""",
        n=uuid4().hex[:12], b=sender)[0][0]

    def set_branch(value):
        old.owner("UPDATE customers SET branch_id = :b WHERE customer_id = :c",
                  b=value, c=customer)

    def set_owner(value):
        old.owner("UPDATE beneficiaries SET customer_id = :c WHERE beneficiary_id = :b",
                  c=value, b=person)

    for harm, repair, words in (
        (lambda: set_branch(None), lambda: set_branch(sender), "1 customers without a branch"),
        (lambda: set_branch(receiver), lambda: set_branch(sender),
         "3 transactions of another branch"),
        (lambda: set_owner(stranger), lambda: set_owner(customer),
         "3 transactions whose beneficiary"),
    ):
        harm()
        old.migrate("upgrade", REVISION, fails=f"upgrade refused: {words}")
        repair()
        assert old.owner("SELECT to_regclass('transfer_beneficiary_snapshots')") == [(None,)]
    old.owner("DELETE FROM customers WHERE customer_id = :c", c=stranger)
    assert old.contents() == before

    # What the beneficiary was called on the day of the collection is unknown.
    add_event(old, old.collected, "beneficiary_updated", ["document_number"], "1 hour")
    old.migrate("upgrade", REVISION, fails="upgrade refused: 1 collected transfers whose sender")
    # The advice of the message: the other transfers of that customer never stand in the way.
    old.owner("""DELETE FROM customer_audit_events WHERE event_type = 'beneficiary_updated'
                 AND customer_id = :c""", c=customer)
    add_event(old, old.paid, "beneficiary_updated", ["full_name_ar"], "-1 day")
    old.migrate("upgrade", REVISION)


def test_downgrade_refuses_an_identity_of_two_branches(old):
    old.forget_snapshots()
    number = uuid4().hex[:12]
    for branch, spelling in ((old.env.sender, number), (old.env.receiver, number.upper())):
        old.owner(
            """INSERT INTO customers (full_name_ar, document_type, document_number, branch_id)
               VALUES ('x', 'passport', :n, :b)""", n=spelling, b=branch.branch_id)
    old.migrate("downgrade", PREVIOUS, fails="downgrade refused: 1 identities")


def test_exact_protection_after_the_upgrade(old):
    assert old.owner(
        """SELECT count(*) FROM information_schema.table_privileges
           WHERE table_name = 'transfer_beneficiary_snapshots' AND grantee <> 'postgres'"""
    ) == [(0,)]
    assert dict(old.owner(
        """SELECT p.oid::regprocedure::text, has_function_privilege('finex_app', p.oid, 'EXECUTE')
           FROM pg_proc p WHERE proname IN ('finex_api_transfer_parties',
               'finex_create_transfer_mc', 'finex_collect_transfer_mc',
               'create_outgoing_transfer', 'finex_post_customer_voucher_internal',
               'capture_transfer_beneficiary')""")) == {
        "finex_api_transfer_parties(integer[])": True,
        "finex_create_transfer_mc(integer,integer,integer,integer,integer,numeric,numeric,"
        "character varying,timestamp with time zone)": False,
        "finex_collect_transfer_mc(integer,integer,integer)": False,
        "create_outgoing_transfer(integer,integer,integer,integer,integer,numeric,numeric,"
        "character varying,timestamp with time zone)": False,
        "finex_post_customer_voucher_internal(integer,integer,integer,numeric,text,uuid,text)":
            False,
        "finex_private.capture_transfer_beneficiary()": False}
    assert old.owner(
        """SELECT tgname::text, tgenabled::text FROM pg_trigger
           WHERE tgrelid = 'transfer_beneficiary_snapshots'::regclass AND NOT tgisinternal
           ORDER BY tgname""") == [
        ("trg_keep_transfer_snapshots", "A"), ("trg_protect_transfer_snapshot", "A")]
