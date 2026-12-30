import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.branch import Branch
from app.models.user import User
from app.models.user_wage_history import UserWageHistory
from app.services.attendance_qr_service import (
    authentic_window,
    current_code,
    qr_window,
)


class AttendanceApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        cls.SessionLocal = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.create_all(self.engine)
        self.db = self.SessionLocal()
        self.branch = Branch(
            branch_name="North",
            location="Main Street",
            phone="0590000001",
        )
        self.other_branch = Branch(
            branch_name="South",
            location="Market Street",
            phone="0590000002",
        )
        self.db.add_all([self.branch, self.other_branch])
        self.db.flush()
        self.manager = User(
            branch_id=self.branch.branch_id,
            full_name="مدير النظام",
            username="manager",
            password_hash="not-used",
            role="manager",
            is_active=True,
        )
        self.employee = User(
            branch_id=self.branch.branch_id,
            full_name="موظف الدوام",
            username="attendance.employee",
            password_hash="not-used",
            role="employee",
            is_active=True,
            hourly_wage_ils=Decimal("10.00"),
        )
        self.db.add_all([self.manager, self.employee])
        self.db.flush()
        self.db.add(
            UserWageHistory(
                user_id=self.employee.user_id,
                old_wage_ils=None,
                new_wage_ils=Decimal("10.00"),
                effective_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        )
        self.db.commit()
        self.actor = self.employee

        def override_get_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: self.actor
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        self.db.close()
        Base.metadata.drop_all(self.engine)

    def _scan(self, payload):
        return self.client.post(
            "/api/attendance/scan",
            json={"qr_payload": payload, "client_request_id": str(uuid4())},
        )

    def test_employee_scans_but_cannot_review(self):
        code = current_code(datetime.now(timezone.utc))["qr_payload"]
        started = self._scan(code)
        self.assertEqual(started.status_code, 200, started.text)
        self.assertEqual(started.json()["event_type"], "check_in")
        record = started.json()["attendance"]
        self.assertEqual(record["branch_id"], self.branch.branch_id)
        self.assertEqual(record["hourly_wage_ils"], "10.00")

        path = f"/api/attendance/{record['attendance_id']}"
        for response in (
            self.client.get("/api/attendance"),
            self.client.patch(f"{path}/approval", json={"approved_hours": "1.00"}),
            self.client.patch(
                f"{path}/correction",
                json={"checked_out_at": "2026-01-01T00:00:00Z", "reason": "reason"},
            ),
            self.client.get("/api/attendance/display-devices"),
        ):
            self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(len(self.client.get("/api/attendance/me").json()), 1)

    def test_manager_does_not_scan_and_sees_only_own_branch(self):
        self.actor = self.manager
        code = current_code(datetime.now(timezone.utc))["qr_payload"]
        self.assertEqual(self._scan(code).status_code, 403)
        self.assertEqual(self.client.get("/api/attendance").json(), [])
        self.assertEqual(
            self.client.get(
                f"/api/attendance?branch_id={self.other_branch.branch_id}"
            ).status_code,
            403,
        )

    def test_check_out_without_a_code_no_longer_exists(self):
        for path in ("check-in", "check-out", "qr-code"):
            response = self.client.post(f"/api/attendance/{path}", json={})
            self.assertIn(response.status_code, (404, 405), path)

    def test_code_is_authentic_only_as_issued(self):
        now = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
        code = current_code(now)["qr_payload"]
        self.assertEqual(authentic_window(code), qr_window(now))
        self.assertNotIn(settings.SECRET_KEY, code)
        self.assertIsNone(authentic_window(code[:-1] + "!"))
        self.assertIsNone(authentic_window("finex-attendance:" + "a" * 43))


if __name__ == "__main__":
    unittest.main()
