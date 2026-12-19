"""Isolated checks for access-token and session validation."""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.permissions import require_employee, require_manager
from app.core.security import ALGORITHM, create_access_token
from app.models.auth_session import AuthSession
from app.models.user import User


class FakeDB:
    def __init__(self, user, session):
        self.user = user
        self.session = session

    def get(self, model, key):
        if model is User:
            return self.user if key == self.user.user_id else None
        if model is AuthSession:
            return self.session if self.session and key == self.session.session_id else None
        raise AssertionError(f"Unexpected model lookup: {model}")


class AccessTokenSessionTests(unittest.TestCase):
    def setUp(self):
        self.user = SimpleNamespace(
            user_id=41,
            username="test-user",
            role="employee",
            branch_id=7,
            is_active=True,
        )
        self.session = SimpleNamespace(
            session_id=12,
            user_id=41,
            revoked_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        self.db = FakeDB(self.user, self.session)

    def credentials(self, claims=None):
        token = jwt.encode(
            claims or {
                "sub": "41",
                "session_id": 12,
                "type": "access",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            settings.SECRET_KEY,
            algorithm=ALGORITHM,
        )
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    def test_issued_access_token_contains_session_id_and_authenticates(self):
        token = create_access_token(41, "employee", 7, 12)
        claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
        self.assertEqual(claims["session_id"], 12)
        result = get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), self.db
        )
        self.assertIs(result, self.user)

    def test_missing_or_malformed_session_id_is_rejected(self):
        for session_id in (None, "not-an-id", True):
            claims = {
                "sub": "41",
                "type": "access",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            }
            if session_id is not None:
                claims["session_id"] = session_id
            with self.subTest(session_id=session_id), self.assertRaises(HTTPException):
                get_current_user(self.credentials(claims), self.db)

    def test_other_user_revoked_and_expired_sessions_are_rejected(self):
        cases = (
            (SimpleNamespace(**{**vars(self.session), "user_id": 99}), "other user"),
            (SimpleNamespace(**{**vars(self.session), "revoked_at": datetime.now(timezone.utc)}), "revoked"),
            (SimpleNamespace(**{**vars(self.session), "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}), "expired"),
        )
        for session, label in cases:
            with self.subTest(session=label), self.assertRaises(HTTPException):
                get_current_user(self.credentials(), FakeDB(self.user, session))

    def test_inactive_user_is_rejected(self):
        inactive = SimpleNamespace(**{**vars(self.user), "is_active": False})
        with self.assertRaises(HTTPException):
            get_current_user(self.credentials(), FakeDB(inactive, self.session))

    def test_forced_password_change_blocks_normal_api_access(self):
        forced_change = SimpleNamespace(
            **{**vars(self.user), "must_change_password": True}
        )
        with self.assertRaises(HTTPException) as response:
            get_current_user(
                self.credentials(),
                FakeDB(forced_change, self.session),
            )

        self.assertEqual(response.exception.status_code, 403)
        self.assertEqual(
            response.exception.detail,
            "Password change required",
        )

    def test_manager_and_employee_role_checks_use_database_user(self):
        self.assertIs(require_employee(current_user=self.user), self.user)
        with self.assertRaises(HTTPException):
            require_manager(current_user=self.user)

        manager = SimpleNamespace(**{**vars(self.user), "role": "manager"})
        self.assertIs(require_manager(current_user=manager), manager)
        with self.assertRaises(HTTPException):
            require_employee(current_user=manager)


if __name__ == "__main__":
    unittest.main()
