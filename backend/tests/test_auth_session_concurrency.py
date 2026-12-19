"""PostgreSQL-only auth locking tests.

These tests are disabled unless FINEX_AUTH_TEST_DATABASE_URL points to an
empty, disposable database whose name starts with ``finex_auth_test_``.
They create/drop only the ORM tables in that explicitly named test database;
they never use DATABASE_URL or run Alembic migrations.
"""

import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import app.models  # noqa: F401
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.db_retry import run_with_deadlock_retry
from app.core.tokens import (
    RefreshTokenReuseError,
    create_auth_session,
    create_refresh_token,
    rotate_refresh_token,
)
from app.db.base import Base
from app.models.auth_session import AuthSession
from app.models.branch import Branch
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services.token_service import revoke_refresh_token


TEST_DATABASE_URL = os.environ.get("FINEX_AUTH_TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE_URL, "requires explicit disposable PostgreSQL auth test DB")
class AuthSessionConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = make_url(TEST_DATABASE_URL)
        if url.get_backend_name() != "postgresql":
            raise RuntimeError(
                "FINEX_AUTH_TEST_DATABASE_URL must use the PostgreSQL backend"
            )
        if not url.database or not url.database.startswith("finex_auth_test_"):
            raise RuntimeError(
                "FINEX_AUTH_TEST_DATABASE_URL database name must start with finex_auth_test_"
            )

        cls.engine = create_engine(TEST_DATABASE_URL, pool_size=5, max_overflow=5)
        existing_tables = inspect(cls.engine).get_table_names()
        if existing_tables:
            cls.engine.dispose()
            raise RuntimeError(
                "Auth concurrency tests require an empty disposable database"
            )

        Base.metadata.create_all(cls.engine)
        cls.SessionLocal = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "engine"):
            Base.metadata.drop_all(cls.engine)
            cls.engine.dispose()

    def make_session_and_token(self):
        with self.SessionLocal() as db:
            branch = Branch(
                branch_name="Auth test branch",
                location="Test address",
                phone="000000",
            )
            db.add(branch)
            db.flush()
            user = User(
                branch_id=branch.branch_id,
                full_name="Concurrency Test User",
                username=f"concurrent-{uuid4().hex}",
                password_hash="test-hash",
                role="employee",
                is_active=True,
            )
            db.add(user)
            db.flush()
            session = create_auth_session(db, user)
            raw = create_refresh_token(db, user, session.session_id)
            db.commit()
            return user.user_id, session.session_id, raw

    def run_pair(self, first_operation, second_operation):
        barrier = threading.Barrier(2)

        def run(operation):
            with self.SessionLocal() as db:
                barrier.wait(timeout=10)

                def transaction():
                    result = operation(db)
                    db.commit()
                    return result

                try:
                    return run_with_deadlock_retry(db, transaction)
                except (ValueError, RefreshTokenReuseError) as error:
                    db.rollback()
                    return type(error).__name__

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(run, first_operation)
            second = pool.submit(run, second_operation)
            return first.result(timeout=30), second.result(timeout=30)

    def test_concurrent_refresh_and_logout_leave_session_revoked(self):
        _user_id, session_id, raw = self.make_session_and_token()

        def refresh(db):
            _user, _new_token, _session_id = rotate_refresh_token(db, raw)
            return "refreshed"

        def logout(db):
            revoke_refresh_token(db, raw)
            return "logged_out"

        results = self.run_pair(refresh, logout)
        self.assertIn("logged_out", results)
        with self.SessionLocal() as db:
            session = db.get(AuthSession, session_id)
            self.assertIsNotNone(session.revoked_at)
            self.assertTrue(
                all(token.revoked_at is not None for token in db.scalars(
                    select(RefreshToken).where(RefreshToken.session_id == session_id)
                ))
            )

    def test_concurrent_reuse_detection_and_current_refresh_revoke_session(self):
        _user_id, session_id, old_raw = self.make_session_and_token()
        with self.SessionLocal() as db:
            _user, current_raw, _sid = rotate_refresh_token(db, old_raw)
            db.commit()

        def replay_old(db):
            try:
                rotate_refresh_token(db, old_raw)
            except RefreshTokenReuseError:
                db.commit()
                return "reuse_detected"

        def refresh_current(db):
            rotate_refresh_token(db, current_raw)
            return "refreshed"

        results = self.run_pair(replay_old, refresh_current)
        self.assertIn("reuse_detected", results)
        with self.SessionLocal() as db:
            session = db.get(AuthSession, session_id)
            self.assertIsNotNone(session.revoked_at)
            self.assertTrue(
                all(token.revoked_at is not None for token in db.scalars(
                    select(RefreshToken).where(RefreshToken.session_id == session_id)
                ))
            )


if __name__ == "__main__":
    unittest.main()
