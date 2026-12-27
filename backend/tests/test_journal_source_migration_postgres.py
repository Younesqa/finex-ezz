"""PostgreSQL tests of revision a9c4f7e1d358: chk_journal_entry_source holds for old entries.

Uses the database settings described in test_transfer_idempotency_postgres.
"""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from test_attendance_postgres import _alembic
from test_transfer_idempotency_postgres import engine, pytestmark  # noqa: F401

REVISION, PREVIOUS = "a9c4f7e1d358", "d6a2f8b4c917"
CONSTRAINT = "chk_journal_entry_source"


def test_a_new_database_has_no_unvalidated_constraint(engine):  # noqa: F811
    with engine.connect() as conn:
        assert conn.scalars(text(
            "SELECT conname FROM pg_constraint WHERE NOT convalidated")).all() == []


@pytest.fixture
def old(engine):  # noqa: F811
    """A copy at the previous revision, where the constraint was never validated."""
    engine.dispose()  # Without connections, so that the database can be copied.
    name = f"finex_source_test_{uuid4().hex[:8]}"
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(engine.url.set(database=name), poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(copy.url, "downgrade", PREVIOUS)
        yield copy
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


def state(copy):
    with copy.connect() as conn:
        return conn.execute(text(
            """SELECT version_num, convalidated, (SELECT count(*) FROM journal_entries) AS entries
               FROM alembic_version, pg_constraint WHERE conname = :c"""), {"c": CONSTRAINT}).one()


def make_unvalidated(copy, *, with_old_entry):
    with copy.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        definition = conn.scalar(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :c"),
            {"c": CONSTRAINT})
        conn.execute(text(f"ALTER TABLE journal_entries DROP CONSTRAINT {CONSTRAINT}"))
        if with_old_entry:
            conn.execute(text("INSERT INTO journal_entries (entry_number) VALUES ('OLD-DRAFT')"))
        conn.exec_driver_sql(
            f"ALTER TABLE journal_entries ADD CONSTRAINT {CONSTRAINT} {definition} NOT VALID")


def test_the_constraint_is_validated(old):
    make_unvalidated(old, with_old_entry=False)
    before = state(old)
    assert not before.convalidated
    _alembic(old.url, "upgrade", REVISION)
    assert state(old) == (REVISION, True, before.entries)


def test_an_already_validated_constraint_stays_so(old):
    before = state(old)
    assert before.convalidated
    _alembic(old.url, "upgrade", REVISION)
    _alembic(old.url, "downgrade", PREVIOUS)
    _alembic(old.url, "upgrade", REVISION)
    assert state(old) == (REVISION, True, before.entries)


def test_an_old_entry_without_a_source_stops_the_upgrade(old):
    make_unvalidated(old, with_old_entry=True)
    before = state(old)
    _alembic(old.url, "upgrade", REVISION, fails=CONSTRAINT)
    assert state(old) == before  # Nothing changed, and the entry is still there to review.

    with old.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM journal_entries WHERE entry_number = 'OLD-DRAFT'"))
    _alembic(old.url, "upgrade", REVISION)
    assert state(old) == (REVISION, True, before.entries - 1)
