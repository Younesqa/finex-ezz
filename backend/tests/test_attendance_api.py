import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.dependencies import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.branch import Branch
from app.models.attendance_record import AttendanceRecord
from app.models.attendance_qr_token import AttendanceQrToken
from app.models.user import User
from app.models.user_wage_history import UserWageHistory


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
            phone="+970590000001",
        )
        self.other_branch = Branch(
            branch_name="South",
            location="Market Street",
            phone="+970590000002",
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

    def _issue_qr(self, branch_id=None):
        self.actor = self.manager
        response = self.client.post(
            "/api/attendance/qr-code",
            json={"branch_id": branch_id or self.branch.branch_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.actor = self.employee
        return response.json()["qr_payload"]

    def test_check_in_out_preserves_branch_and_uses_historical_wage(self):
        qr_payload = self._issue_qr()
        started = self.client.post(
            "/api/attendance/check-in",
            json={"qr_payload": qr_payload},
        )
        self.assertEqual(started.status_code, 201, started.text)
        record_id = started.json()["attendance_id"]
        self.assertEqual(started.json()["employee_number"], self.employee.user_id)
        self.assertEqual(started.json()["branch_id"], self.branch.branch_id)

        duplicate = self.client.post(
            "/api/attendance/check-in",
            json={"qr_payload": qr_payload},
        )
        self.assertEqual(duplicate.status_code, 409)

        record = self.db.get(AttendanceRecord, record_id)
        self.db.add(
            UserWageHistory(
                user_id=self.employee.user_id,
                old_wage_ils=Decimal("10.00"),
                new_wage_ils=Decimal("20.00"),
                effective_at=record.checked_in_at + timedelta(seconds=1),
            )
        )
        self.employee.hourly_wage_ils = Decimal("20.00")
        self.employee.branch_id = self.other_branch.branch_id
        self.db.commit()

        ended = self.client.post("/api/attendance/check-out")
        self.assertEqual(ended.status_code, 200, ended.text)
        self.assertEqual(ended.json()["branch_id"], self.branch.branch_id)

        self.actor = self.manager
        approved = self.client.patch(
            f"/api/attendance/{record_id}/approval",
            json={"approved_hours": "8.00"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["hourly_wage_ils"], "10.00")
        self.assertEqual(approved.json()["earned_ils"], "80.00")

        branch_records = self.client.get(
            f"/api/attendance?branch_id={self.branch.branch_id}"
        )
        self.assertEqual(branch_records.status_code, 200)
        self.assertEqual(len(branch_records.json()), 1)

    def test_employee_cannot_approve_or_list_all_attendance(self):
        started = self.client.post(
            "/api/attendance/check-in",
            json={"qr_payload": self._issue_qr()},
        )
        self.assertEqual(started.status_code, 201, started.text)
        self.assertEqual(self.client.get("/api/attendance").status_code, 403)
        self.assertEqual(
            self.client.patch(
                f"/api/attendance/{started.json()['attendance_id']}/approval",
                json={"approved_hours": "1.00"},
            ).status_code,
            403,
        )
        own_records = self.client.get("/api/attendance/me")
        self.assertEqual(own_records.status_code, 200, own_records.text)
        self.assertEqual(len(own_records.json()), 1)

        self.actor = self.manager
        manager_view = self.client.get(
            "/api/attendance?from=2099-01-01&to=2099-01-01"
        )
        self.assertEqual(manager_view.status_code, 200, manager_view.text)
        self.assertEqual(len(manager_view.json()), 1)
        self.assertIsNone(manager_view.json()[0]["checked_out_at"])

    def test_check_in_requires_a_valid_qr_for_the_employee_branch(self):
        self.assertEqual(
            self.client.post(
                "/api/attendance/check-in",
                json={"qr_payload": "not-a-valid-code"},
            ).status_code,
            409,
        )
        other_branch_qr = self._issue_qr(self.other_branch.branch_id)
        wrong_branch = self.client.post(
            "/api/attendance/check-in",
            json={"qr_payload": other_branch_qr},
        )
        self.assertEqual(wrong_branch.status_code, 409)

        self.actor = self.employee
        cannot_issue = self.client.post(
            "/api/attendance/qr-code",
            json={"branch_id": self.branch.branch_id},
        )
        self.assertEqual(cannot_issue.status_code, 403)

    def test_expired_qr_code_cannot_record_attendance(self):
        qr_payload = self._issue_qr()
        stored_token = self.db.scalar(select(AttendanceQrToken))
        expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        stored_token.created_at = expires_at - timedelta(seconds=10)
        stored_token.expires_at = expires_at
        self.db.commit()

        response = self.client.post(
            "/api/attendance/check-in",
            json={"qr_payload": qr_payload},
        )

        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
