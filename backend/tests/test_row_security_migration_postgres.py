"""PostgreSQL tests of migration a4d8e2c6b193 with existing customers and transfers.

They run on copies of the test database, which start at the previous revision.
"""

import pytest

from tests.test_attendance_postgres import _alembic
from tests.test_customer_rules_migration_postgres import (  # noqa: F401
    REVISION as RULES,
    app_engine,
    engine,
    env,
    old,
    pytestmark,
    unbalanced,
)

REVISION = "a4d8e2c6b193"
STATE = {
    "policies": "SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies"
                " ORDER BY 1, 2",
    "tables": """SELECT relname, relrowsecurity, relforcerowsecurity, relacl::text
                 FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
                 ORDER BY 1""",
    "columns": """SELECT attrelid::regclass::text, attname, attacl::text FROM pg_attribute
                  WHERE attacl IS NOT NULL ORDER BY 1, 2""",
    "constraints": """SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
                      FROM pg_constraint ORDER BY 1, 2, 3""",
    "triggers": "SELECT pg_get_triggerdef(oid), tgenabled FROM pg_trigger"
                " WHERE NOT tgisinternal ORDER BY 1",
    # As a set: the order of grants within a list has no meaning.
    "functions": """SELECT p.oid::regprocedure::text, md5(pg_get_functiondef(p.oid)),
                           ARRAY(SELECT x::text FROM unnest(proacl) x ORDER BY 1)
                    FROM pg_proc p WHERE prokind = 'f' AND pronamespace IN (
                        'public'::regnamespace, 'finex_private'::regnamespace) ORDER BY 1""",
}


def schema(old):  # noqa: F811
    return {name: old.owner(sql) for name, sql in STATE.items()}


def move(old, command, target, version=None, fails=None):  # noqa: F811
    _alembic(old.url, command, target, fails=fails)
    assert old.owner("SELECT version_num FROM alembic_version") == [(version or target,)]


def test_up_down_and_up_again_keeps_every_row_and_the_first_phase(old):  # noqa: F811
    snapshots = "SELECT * FROM transfer_beneficiary_snapshots ORDER BY 1"
    rows, kept, before = old.contents(), old.owner(snapshots), schema(old)
    assert kept

    move(old, "upgrade", REVISION)
    assert old.contents() == rows and old.owner(snapshots) == kept
    assert unbalanced(old) == []
    secured = schema(old)
    assert {(t, on, forced) for t, on, forced, _ in secured["tables"] if on or forced} == {
        ("customers", True, True), ("beneficiaries", True, True),
        ("customer_audit_events", True, True)}
    assert [(table, command) for table, _, command, _, _ in secured["policies"]] == [
        ("beneficiaries", "INSERT"), ("beneficiaries", "SELECT"), ("beneficiaries", "UPDATE"),
        ("customer_audit_events", "SELECT"),
        ("customers", "INSERT"), ("customers", "SELECT"), ("customers", "UPDATE")]

    move(old, "downgrade", RULES)
    assert schema(old) == before
    assert old.contents() == rows and old.owner(snapshots) == kept
    # Everything of the first phase still holds.
    for statement in ("DELETE FROM transfer_beneficiary_snapshots",
                      "UPDATE transfer_beneficiary_snapshots SET sender_name = 'x'"):
        with pytest.raises(Exception, match="is final"):
            old.owner(statement)
    with pytest.raises(Exception, match="branch_id"):
        old.owner("UPDATE customers SET branch_id = NULL")

    move(old, "upgrade", REVISION)
    assert schema(old) == secured
    assert old.contents() == rows and old.owner(snapshots) == kept


OPENINGS = (
    ("GRANT DELETE ON customers TO PUBLIC", "REVOKE DELETE ON customers FROM PUBLIC",
     "holds beneficiaries:SELECT,customers:DELETE"),
    ("GRANT UPDATE (branch_id) ON customers TO PUBLIC",
     "REVOKE UPDATE (branch_id) ON customers FROM PUBLIC",
     "may write customers.branch_id:UPDATE"),
    ("GRANT INSERT (changes) ON customer_audit_events TO PUBLIC",
     "REVOKE INSERT (changes) ON customer_audit_events FROM PUBLIC",
     "may write customer_audit_events.changes:INSERT"),
    ("GRANT INSERT ON transfer_beneficiary_snapshots TO finex_app",
     "REVOKE INSERT ON transfer_beneficiary_snapshots FROM finex_app",
     "transfer_beneficiary_snapshots:INSERT"),
    ("GRANT EXECUTE ON FUNCTION api_post_exchange(integer, integer) TO PUBLIC",
     "REVOKE EXECUTE ON FUNCTION api_post_exchange(integer, integer) FROM PUBLIC",
     "may execute public.api_post_exchange"),
    ("CREATE POLICY everyone ON customers USING (true)", "DROP POLICY everyone ON customers",
     "unexpected policies"),
)


def test_the_upgrade_stops_when_something_else_opens_the_tables(old):  # noqa: F811
    rows = old.contents()
    for opening, closing, message in OPENINGS:
        old.owner(opening)
        before = schema(old)
        move(old, "upgrade", REVISION, version=RULES, fails=message)
        assert schema(old) == before and old.contents() == rows
        old.owner(closing)
    move(old, "upgrade", REVISION)
