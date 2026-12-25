import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.auth import get_auth_audit_log, list_password_reset_requests
from app.core.dependencies import get_authenticated_user
from app.core.security import hash_password, verify_password
from app.core.tokens import create_auth_session, create_refresh_token
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.auth_audit_event import AuthAuditEvent
from app.models.auth_session import AuthSession
from app.models.branch import Branch
from app.models.password_reset_request import PasswordResetRequest
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services.auth_service import (
    AuthenticationError,
    LoginRateLimitError,
    authenticate_user,
)
from app.services.password_reset_service import (
    InvalidCurrentPassword,
    ResetRequestForbidden,
    ResetRequestNotFound,
    change_forced_password,
    complete_manager_password_reset,
    submit_password_reset_request,
)


class AuthSecurityWorkflowTests(unittest.TestCase):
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
        cls.next_bigint_id = 10000

        @event.listens_for(cls.SessionLocal.class_, "before_flush")
        def assign_sqlite_bigint_ids(db, _context, _instances):
            for obj in db.new:
                if isinstance(obj, (AuthSession, RefreshToken)):
                    key = "session_id" if isinstance(obj, AuthSession) else "token_id"
                    if getattr(obj, key) is None:
                        cls.next_bigint_id += 1
                        setattr(obj, key, cls.next_bigint_id)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        self.db = self.SessionLocal()
        self.db.add_all(
            [
                Branch(
                    branch_id=1,
                    branch_name="Test branch 1",
                    location="Test address",
                    phone="000000",
                ),
                Branch(
                    branch_id=2,
                    branch_name="Test branch 2",
                    location="Test address",
                    phone="000000",
                ),
            ]
        )
        self.db.flush()
        self.manager = User(
            branch_id=1,
            full_name="Branch Manager",
            username=f"manager-{id(self)}",
            password_hash="unused-manager-hash",
            role="manager",
            is_active=True,
        )
        self.other_manager = User(
            branch_id=2,
            full_name="Other Branch Manager",
            username=f"other-manager-{id(self)}",
            password_hash="unused-manager-hash",
            role="manager",
            is_active=True,
        )
        self.employee = User(
            branch_id=1,
            full_name="Test Employee",
            username=f"employee-{id(self)}",
            password_hash="unused-employee-hash",
            role="employee",
            is_active=True,
        )
        self.db.add_all([self.manager, self.other_manager, self.employee])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        with self.SessionLocal() as cleanup:
            cleanup.query(AuthAuditEvent).delete()
            cleanup.query(PasswordResetRequest).delete()
            cleanup.query(RefreshToken).delete()
            cleanup.query(AuthSession).delete()
            cleanup.query(User).delete()
            cleanup.query(Branch).delete()
            cleanup.commit()

    def test_failed_logins_are_audited_and_rate_limited(self):
        with patch("app.services.auth_service.verify_password", return_value=False):
            for _ in range(5):
                with self.assertRaises(AuthenticationError):
                    authenticate_user(
                        self.db,
                        self.employee.username,
                        "wrong password",
                        ip_address="192.0.2.10",
                    )

        with self.assertRaises(LoginRateLimitError):
            authenticate_user(
                self.db,
                self.employee.username,
                "wrong password",
                ip_address="192.0.2.10",
            )

        events = self.db.scalars(
            select(AuthAuditEvent).where(
                AuthAuditEvent.target_user_id == self.employee.user_id
            )
        ).all()
        self.assertEqual(
            sum(event.event_type == "login_failed" for event in events),
            5,
        )
        self.assertEqual(
            sum(event.event_type == "login_rate_limited" for event in events),
            1,
        )
        self.assertTrue(all(event.username_hash for event in events))

    def test_inactive_employee_login_is_rejected_and_audited(self):
        self.employee.is_active = False
        self.db.commit()

        with patch("app.services.auth_service.verify_password", return_value=True):
            with self.assertRaises(AuthenticationError):
                authenticate_user(
                    self.db,
                    self.employee.username,
                    "any password",
                    ip_address="192.0.2.14",
                )

        event = self.db.scalar(
            select(AuthAuditEvent).where(
                AuthAuditEvent.target_user_id == self.employee.user_id
            )
        )
        self.assertEqual(event.event_type, "login_failed")

    def test_reset_request_is_branch_scoped_and_duplicate_requests_are_coalesced(self):
        submit_password_reset_request(
            self.db,
            username=self.employee.username,
            ip_address="192.0.2.11",
        )
        submit_password_reset_request(
            self.db,
            username=self.employee.username,
            ip_address="192.0.2.11",
        )
        submit_password_reset_request(
            self.db,
            username="missing-user",
            ip_address="192.0.2.11",
        )

        requests = self.db.scalars(select(PasswordResetRequest)).all()
        events = self.db.scalars(
            select(AuthAuditEvent).where(
                AuthAuditEvent.event_type == "password_reset_requested"
            )
        ).all()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].branch_id, 1)
        self.assertEqual(len(events), 3)
        self.assertEqual(
            sum(event.target_user_id == self.employee.user_id for event in events),
            2,
        )
        self.assertEqual(
            len(list_password_reset_requests(self.manager, self.db)),
            1,
        )
        self.assertEqual(
            list_password_reset_requests(self.other_manager, self.db),
            [],
        )
        audit_events = get_auth_audit_log(self.manager, self.db)
        self.assertTrue(
            any(
                event["event_type"] == "password_reset_requested"
                and event["target_username"] == self.employee.username
                for event in audit_events
            )
        )

    def test_manager_reset_revokes_sessions_and_requires_password_change(self):
        session = create_auth_session(self.db, self.employee)
        create_refresh_token(self.db, self.employee, session.session_id)
        self.db.commit()
        submit_password_reset_request(
            self.db,
            username=self.employee.username,
            ip_address="192.0.2.12",
        )
        reset_request = self.db.scalar(select(PasswordResetRequest))

        temporary_password = complete_manager_password_reset(
            self.db,
            request_id=reset_request.request_id,
            manager=self.manager,
        )

        self.db.refresh(self.employee)
        self.db.refresh(session)
        token = self.db.scalar(select(RefreshToken))
        self.assertTrue(self.employee.must_change_password)
        self.assertTrue(verify_password(temporary_password, self.employee.password_hash))
        self.assertIsNotNone(session.revoked_at)
        self.assertIsNotNone(token.revoked_at)
        self.assertEqual(reset_request.status, "completed")

        change_forced_password(
            self.db,
            user_id=self.employee.user_id,
            current_password=temporary_password,
            new_password="A new long employee password!",
            ip_address="192.0.2.12",
        )

        self.db.refresh(self.employee)
        self.assertFalse(self.employee.must_change_password)
        self.assertTrue(
            verify_password(
                "A new long employee password!",
                self.employee.password_hash,
            )
        )
        self.assertEqual(
            self.db.scalar(
                select(AuthAuditEvent.event_type)
                .where(AuthAuditEvent.event_type == "password_change_completed")
            ),
            "password_change_completed",
        )

    def test_change_password_api_accepts_mobile_json_payload(self):
        temporary_password = "TemporaryPassword123!"
        self.employee.password_hash = hash_password(temporary_password)
        self.employee.must_change_password = True
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_authenticated_user] = lambda: self.employee
        try:
            with TestClient(app) as client:
                response = client.post(
                    "/auth/change-password",
                    json={
                        "current_password": temporary_password,
                        "new_password": "NewEmployeePassword123!",
                    },
                )
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_authenticated_user, None)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {"message": "Password changed successfully"},
        )
        self.db.refresh(self.employee)
        self.assertFalse(self.employee.must_change_password)
        self.assertTrue(
            verify_password(
                "NewEmployeePassword123!",
                self.employee.password_hash,
            )
        )

    def test_change_password_api_accepts_json_encoded_object(self):
        temporary_password = "TemporaryPassword123!"
        self.employee.password_hash = hash_password(temporary_password)
        self.employee.must_change_password = True
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_authenticated_user] = lambda: self.employee
        try:
            with TestClient(app) as client:
                response = client.post(
                    "/auth/change-password",
                    json=json.dumps(
                        {
                            "current_password": temporary_password,
                            "new_password": "NewEmployeePassword123!",
                        }
                    ),
                )
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_authenticated_user, None)

        self.assertEqual(response.status_code, 200, response.text)
        self.db.refresh(self.employee)
        self.assertFalse(self.employee.must_change_password)
        self.assertTrue(
            verify_password(
                "NewEmployeePassword123!",
                self.employee.password_hash,
            )
        )

    def test_change_password_api_rejects_malformed_and_short_payloads(self):
        temporary_password = "TemporaryPassword123!"
        self.employee.password_hash = hash_password(temporary_password)
        self.employee.must_change_password = True
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_authenticated_user] = lambda: self.employee
        try:
            with TestClient(app) as client:
                malformed = client.post(
                    "/auth/change-password",
                    json="not a JSON object",
                )
                short_password = client.post(
                    "/auth/change-password",
                    json={
                        "current_password": temporary_password,
                        "new_password": "short",
                    },
                )
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_authenticated_user, None)

        self.assertEqual(malformed.status_code, 422)
        self.assertEqual(short_password.status_code, 422)
        self.db.refresh(self.employee)
        self.assertTrue(self.employee.must_change_password)
        self.assertTrue(
            verify_password(temporary_password, self.employee.password_hash)
        )

    def test_manager_cannot_reset_employee_from_another_branch(self):
        submit_password_reset_request(
            self.db,
            username=self.employee.username,
            ip_address="192.0.2.15",
        )
        reset_request = self.db.scalar(select(PasswordResetRequest))
        original_hash = self.employee.password_hash

        with self.assertRaises(ResetRequestForbidden):
            complete_manager_password_reset(
                self.db,
                request_id=reset_request.request_id,
                manager=self.other_manager,
            )

        self.db.refresh(self.employee)
        self.db.refresh(reset_request)
        self.assertEqual(self.employee.password_hash, original_hash)
        self.assertEqual(reset_request.status, "pending")

    def test_wrong_temporary_password_is_logged_and_rejected(self):
        submit_password_reset_request(
            self.db,
            username=self.employee.username,
            ip_address="192.0.2.13",
        )
        reset_request = self.db.scalar(select(PasswordResetRequest))
        complete_manager_password_reset(
            self.db,
            request_id=reset_request.request_id,
            manager=self.manager,
        )

        with self.assertRaises(InvalidCurrentPassword):
            change_forced_password(
                self.db,
                user_id=self.employee.user_id,
                current_password="incorrect temporary password",
                new_password="A different long password!",
                ip_address="192.0.2.13",
            )

        self.assertEqual(
            self.db.scalar(
                select(AuthAuditEvent.event_type)
                .where(AuthAuditEvent.event_type == "password_change_failed")
            ),
            "password_change_failed",
        )


if __name__ == "__main__":
    unittest.main()
