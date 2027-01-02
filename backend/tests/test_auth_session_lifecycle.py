import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register all ORM tables with Base.metadata
from app.core.security import create_access_token
from app.core.tokens import (
    RefreshTokenReuseError,
    create_auth_session,
    create_refresh_token,
    hash_refresh_token,
    rotate_refresh_token,
)
from app.core.dependencies import get_current_user
from app.api.auth import refresh_access_token
from app.db.base import Base
from app.models.auth_session import AuthSession
from app.models.branch import Branch
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.services.auth_service import authenticate_user
from app.services.employee_service import set_user_status
from app.services.token_service import revoke_refresh_token
from app.schemas.refresh import RefreshRequest


class _PostgresDeadlock(Exception):
    sqlstate = "40P01"


class AuthSessionLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(cls.engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls.SessionLocal = sessionmaker(bind=cls.engine, expire_on_commit=False)
        Base.metadata.create_all(cls.engine)
        cls._next_auth_id = 1000

        @event.listens_for(cls.SessionLocal.class_, "before_flush")
        def assign_sqlite_bigint_ids(db, _context, _instances):
            # SQLite does not auto-generate IDs for BIGINT primary keys like
            # PostgreSQL does. Keep this test-only adapter out of production.
            for obj in db.new:
                if isinstance(obj, (AuthSession, RefreshToken)):
                    key = "session_id" if isinstance(obj, AuthSession) else "token_id"
                    if getattr(obj, key) is None:
                        cls._next_auth_id += 1
                        setattr(obj, key, cls._next_auth_id)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        self.db = self.SessionLocal()
        self.db.add(
            Branch(
                branch_id=1,
                branch_name="Test branch",
                location="Test address",
                phone="000000",
            )
        )
        self.db.flush()
        self.user = User(
            branch_id=1,
            full_name="Auth Test User",
            username=f"auth-test-{id(self)}",
            password_hash="test-hash",
            role="employee",
            is_active=True,
            can_manage_exchange_rates=False,
        )
        self.db.add(self.user)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        with self.SessionLocal() as cleanup:
            cleanup.query(RefreshToken).delete()
            cleanup.query(AuthSession).delete()
            cleanup.query(UserAuditEvent).delete()
            cleanup.query(User).delete()
            cleanup.query(Branch).delete()
            cleanup.commit()

    def login(self):
        with patch("app.services.auth_service.verify_password", return_value=True):
            result = authenticate_user(
                self.db,
                username=self.user.username,
                password="ignored-by-test-double",
            )
        return result

    def tokens_for_session(self, session_id):
        return self.db.execute(
            select(RefreshToken).where(RefreshToken.session_id == session_id)
        ).scalars().all()

    def test_login_creates_independent_session_per_login(self):
        first = self.login()
        second = self.login()

        first_session = self.db.execute(
            select(AuthSession).where(AuthSession.user_id == self.user.user_id)
            .order_by(AuthSession.session_id)
        ).scalars().all()
        first_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(first["refresh_token"])
            )
        )
        second_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(second["refresh_token"])
            )
        )

        self.assertEqual(len(first_session), 2)
        self.assertNotEqual(first_token.session_id, second_token.session_id)
        self.assertEqual(first_token.user_id, self.user.user_id)
        self.assertEqual(second_token.user_id, self.user.user_id)

    def test_refresh_rotates_token_and_preserves_session(self):
        login = self.login()
        old_hash = hash_refresh_token(login["refresh_token"])

        _user, new_raw_token, session_id = rotate_refresh_token(
            self.db, login["refresh_token"]
        )
        self.db.commit()

        old_token = self.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == old_hash)
        )
        new_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(new_raw_token)
            )
        )
        self.assertEqual(new_token.session_id, session_id)
        self.assertEqual(new_token.user_id, self.user.user_id)
        self.assertIsNotNone(old_token.revoked_at)
        self.assertEqual(old_token.replaced_by_token_id, new_token.token_id)
        self.assertIsNone(new_token.revoked_at)

    def test_reuse_of_rotated_token_revokes_session_and_all_tokens(self):
        login = self.login()
        _user, latest, session_id = rotate_refresh_token(
            self.db, login["refresh_token"]
        )
        self.db.commit()

        with self.assertRaises(RefreshTokenReuseError):
            rotate_refresh_token(self.db, login["refresh_token"])
        # The API deliberately commits the revocation before returning 401.
        self.db.commit()

        session = self.db.get(AuthSession, session_id)
        self.assertIsNotNone(session.revoked_at)
        self.assertTrue(all(t.revoked_at is not None for t in self.tokens_for_session(session_id)))
        with self.assertRaises(ValueError):
            rotate_refresh_token(self.db, latest)
        self.db.rollback()

    def test_reuse_commit_deadlock_retries_detection_and_persists_revocation(self):
        login = self.login()
        _user, _latest, session_id = rotate_refresh_token(
            self.db, login["refresh_token"]
        )
        self.db.commit()

        real_commit = self.db.commit
        commit_attempts = 0

        def deadlock_first_commit():
            nonlocal commit_attempts
            commit_attempts += 1
            if commit_attempts == 1:
                raise DBAPIError("COMMIT", None, _PostgresDeadlock())
            real_commit()

        with patch.object(self.db, "rollback", wraps=self.db.rollback) as rollback:
            with patch.object(self.db, "commit", side_effect=deadlock_first_commit):
                with patch(
                    "app.api.auth.rotate_refresh_token", wraps=rotate_refresh_token
                ) as rotate:
                    with self.assertRaises(HTTPException) as response:
                        refresh_access_token(
                            RefreshRequest(refresh_token=login["refresh_token"]),
                            self.db,
                        )

        self.assertEqual(response.exception.status_code, 401)
        self.assertEqual(commit_attempts, 2)
        self.assertEqual(rotate.call_count, 2)
        rollback.assert_called_once()

        session = self.db.get(AuthSession, session_id)
        self.assertIsNotNone(session.revoked_at)
        self.assertTrue(
            all(
                token.revoked_at is not None
                for token in self.tokens_for_session(session_id)
            )
        )

    def test_reuse_commit_deadlocks_exhaust_retries_without_false_success(self):
        login = self.login()
        _user, _latest, session_id = rotate_refresh_token(
            self.db, login["refresh_token"]
        )
        self.db.commit()

        commit_attempts = 0

        def always_deadlock():
            nonlocal commit_attempts
            commit_attempts += 1
            raise DBAPIError("COMMIT", None, _PostgresDeadlock())

        with patch.object(self.db, "rollback", wraps=self.db.rollback) as rollback:
            with patch.object(self.db, "commit", side_effect=always_deadlock):
                with patch(
                    "app.api.auth.rotate_refresh_token", wraps=rotate_refresh_token
                ) as rotate:
                    with self.assertRaises(DBAPIError):
                        refresh_access_token(
                            RefreshRequest(refresh_token=login["refresh_token"]),
                            self.db,
                        )

        self.assertEqual(commit_attempts, 2)
        self.assertEqual(rotate.call_count, 2)
        self.assertGreaterEqual(rollback.call_count, 2)
        session = self.db.get(AuthSession, session_id)
        self.assertIsNone(session.revoked_at)
        self.assertTrue(
            any(
                token.revoked_at is None
                for token in self.tokens_for_session(session_id)
            )
        )

    def test_logout_revokes_only_the_presented_session(self):
        first = self.login()
        second = self.login()
        first_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(first["refresh_token"])
            )
        )
        second_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(second["refresh_token"])
            )
        )

        self.assertTrue(revoke_refresh_token(self.db, first["refresh_token"]))
        self.db.commit()

        self.assertIsNotNone(self.db.get(AuthSession, first_token.session_id).revoked_at)
        self.assertIsNone(self.db.get(AuthSession, second_token.session_id).revoked_at)
        self.assertTrue(all(t.revoked_at is not None for t in self.tokens_for_session(first_token.session_id)))
        self.assertTrue(all(t.revoked_at is None for t in self.tokens_for_session(second_token.session_id)))

    def test_deactivation_revokes_sessions_and_reactivation_cannot_restore_tokens(self):
        first = self.login()
        second = self.login()
        access = create_access_token(
            self.user.user_id, self.user.role, self.user.branch_id,
            self.db.scalar(select(AuthSession.session_id).where(AuthSession.user_id == self.user.user_id)),
        )

        manager = User(
            branch_id=1,
            full_name="Manager",
            username=f"manager-{id(self)}",
            password_hash="test-hash",
            role="manager",
            is_active=True,
        )
        self.db.add(manager)
        self.db.commit()

        set_user_status(
            self.db,
            user_id=self.user.user_id,
            is_active=False,
            actor=manager,
            ip_address=None,
        )
        self.assertFalse(self.db.get(User, self.user.user_id).is_active)
        self.assertTrue(
            all(s.revoked_at is not None for s in self.db.scalars(
                select(AuthSession).where(AuthSession.user_id == self.user.user_id)
            ))
        )
        self.assertTrue(
            all(t.revoked_at is not None for t in self.db.scalars(
                select(RefreshToken).where(RefreshToken.user_id == self.user.user_id)
            ))
        )

        user = self.db.get(User, self.user.user_id)
        user.is_active = True
        self.db.commit()

        for old_token in (first["refresh_token"], second["refresh_token"]):
            with self.assertRaises(ValueError):
                rotate_refresh_token(self.db, old_token)
            self.db.rollback()

        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access)
        with self.assertRaises(HTTPException):
            get_current_user(credentials, self.db)

    def test_expired_and_revoked_sessions_reject_access_and_refresh(self):
        login = self.login()
        token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(login["refresh_token"])
            )
        )
        session = self.db.get(AuthSession, token.session_id)
        access = create_access_token(
            self.user.user_id, self.user.role, self.user.branch_id, session.session_id
        )
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access)

        expired_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.created_at = expired_at - timedelta(days=1)
        session.expires_at = expired_at
        self.db.commit()
        with self.assertRaises(HTTPException):
            get_current_user(credentials, self.db)
        with self.assertRaises(ValueError):
            rotate_refresh_token(self.db, login["refresh_token"])
        self.db.rollback()

        session = self.db.get(AuthSession, token.session_id)
        session.expires_at = datetime.now(timezone.utc) + timedelta(days=1)
        session.revoked_at = datetime.now(timezone.utc)
        self.db.commit()
        with self.assertRaises(HTTPException):
            get_current_user(credentials, self.db)
        with self.assertRaises(ValueError):
            rotate_refresh_token(self.db, login["refresh_token"])

    def test_creation_rejects_session_owned_by_another_user(self):
        login = self.login()
        session_id = self.db.scalar(
            select(AuthSession.session_id).where(AuthSession.user_id == self.user.user_id)
        )
        other = User(
            branch_id=1,
            full_name="Other User",
            username=f"other-{id(self)}",
            password_hash="test-hash",
            role="employee",
            is_active=True,
        )
        self.db.add(other)
        self.db.commit()

        with self.assertRaises(ValueError):
            create_refresh_token(self.db, other, session_id)
        self.db.rollback()

        # The composite database FK independently rejects a token whose
        # user_id and session_id belong to different users.
        old_token = self.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(login["refresh_token"])
            )
        )
        self.assertEqual(old_token.user_id, self.user.user_id)
        mismatched = RefreshToken(
            user_id=other.user_id,
            session_id=old_token.session_id,
            token_hash="f" * 64,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        self.db.add(mismatched)
        with self.assertRaises(IntegrityError):
            self.db.flush()
        self.db.rollback()


if __name__ == "__main__":
    unittest.main()
