import base64
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.config import settings
from app.core.dependencies import get_authenticated_user, get_current_user
from app.core.permissions import has_permission
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.branch import Branch
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.models.user_branch_history import UserBranchHistory
from app.models.user_wage_history import UserWageHistory
from app.core.security import verify_password


_PNG_BYTES = b"\x89PNG\r\n\x1a\nfinex-test-image"


class UsersApiTests(unittest.TestCase):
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
        self.storage = tempfile.TemporaryDirectory()
        self.previous_storage = settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR
        settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR = Path(self.storage.name)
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
        self.db.add(self.manager)
        self.db.commit()
        self.actor = self.manager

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
        settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR = self.previous_storage
        self.storage.cleanup()

    def _create_employee(self, **overrides):
        payload = {
            "full_name_ar": "عز الموظف",
            "full_name_en": "Ezz Employee",
            "identity_number": "123456789",
            "id_image_base64": base64.b64encode(_PNG_BYTES).decode("ascii"),
            "phone": "0590000003",
            "address": "Ramallah",
            "branch_id": self.branch.branch_id,
            "role": "employee",
            "is_active": True,
            "username": "ezz.employee",
            "initial_password": "SecureInitialPass123",
            "hourly_wage_ils": "10.00",
        }
        payload.update(overrides)
        return self.client.post("/api/users", json=payload)

    def test_create_user_hashes_password_records_history_and_protects_image(self):
        response = self._create_employee()

        self.assertEqual(response.status_code, 201, response.text)
        employee = response.json()
        self.assertEqual(employee["employee_number"], employee["user_id"])
        self.assertTrue(employee["must_change_password"])
        self.assertTrue(employee["has_id_image"])
        self.assertEqual(employee["hourly_wage_ils"], "10.00")
        self.assertTrue(employee["can_issue_transfers"])
        self.assertTrue(employee["can_payout_transfers"])

        stored = self.db.get(User, employee["user_id"])
        self.assertNotEqual(stored.password_hash, "SecureInitialPass123")
        self.assertTrue(verify_password("SecureInitialPass123", stored.password_hash))
        self.assertEqual(stored.created_by_user_id, self.manager.user_id)
        self.assertTrue(
            (Path(self.storage.name) / stored.id_image_key).is_file()
        )

        history = self.db.scalars(
            select(UserBranchHistory).where(
                UserBranchHistory.user_id == employee["user_id"]
            )
        ).all()
        self.assertEqual(len(history), 1)
        wage_history = self.db.scalars(
            select(UserWageHistory).where(
                UserWageHistory.user_id == employee["user_id"]
            )
        ).all()
        self.assertEqual(len(wage_history), 1)

        image = self.client.get(f"/api/users/{employee['user_id']}/id-image")
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.content, _PNG_BYTES)
        self.assertEqual(image.headers["cache-control"], "no-store")

        events = self.db.scalars(
            select(UserAuditEvent).where(
                UserAuditEvent.target_user_id == employee["user_id"]
            )
        ).all()
        self.assertEqual([event.event_type for event in events], ["user_created"])
        self.assertNotIn("initial_password", str(events[0].changes))
        self.assertNotIn("password_hash", str(events[0].changes))

    def test_transfer_permissions_can_be_disabled_explicitly(self):
        response = self._create_employee(
            username="no.transfers",
            identity_number="987654321",
            can_issue_transfers=False,
            can_payout_transfers=False,
        )

        self.assertEqual(response.status_code, 201, response.text)
        self.assertFalse(response.json()["can_issue_transfers"])
        self.assertFalse(response.json()["can_payout_transfers"])

    def test_create_rejects_invalid_identity_inactive_branch_and_duplicate(self):
        invalid_identity = self._create_employee(identity_number="١٢٣٤٥٦٧٨٩")
        self.assertEqual(invalid_identity.status_code, 422)

        inactive_branch = Branch(
            branch_name="Inactive",
            location="Old Road",
            phone="0590000004",
            is_active=False,
        )
        self.db.add(inactive_branch)
        self.db.commit()
        inactive = self._create_employee(
            username="inactive.branch",
            identity_number="987654321",
            branch_id=inactive_branch.branch_id,
        )
        self.assertEqual(inactive.status_code, 422)

        created = self._create_employee()
        self.assertEqual(created.status_code, 201, created.text)
        duplicate = self._create_employee(
            username="another.username",
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_patch_rejects_null_username_and_permission_values(self):
        created = self._create_employee()
        self.assertEqual(created.status_code, 201, created.text)
        user_id = created.json()["user_id"]

        null_username = self.client.patch(
            f"/api/users/{user_id}",
            json={"username": None},
        )
        self.assertEqual(null_username.status_code, 422)

        null_permission = self.client.patch(
            f"/api/users/{user_id}/permissions",
            json={"can_manage_users": None},
        )
        self.assertEqual(null_permission.status_code, 422)

    def test_search_branch_change_wage_history_status_and_admin_reset(self):
        created = self._create_employee()
        self.assertEqual(created.status_code, 201, created.text)
        user_id = created.json()["user_id"]

        search = self.client.get("/api/users?search=North")
        self.assertEqual(search.status_code, 200, search.text)
        self.assertIn(
            user_id,
            {user["user_id"] for user in search.json()},
        )

        moved = self.client.patch(
            f"/api/users/{user_id}",
            json={"branch_id": self.other_branch.branch_id},
        )
        self.assertEqual(moved.status_code, 403, moved.text)
        # Approved transfers are tested on PostgreSQL, whose functions make them.
        self.db.get(User, user_id).branch_id = self.other_branch.branch_id
        self.db.add(
            UserBranchHistory(
                user_id=user_id,
                old_branch_id=self.branch.branch_id,
                new_branch_id=self.other_branch.branch_id,
                effective_at=datetime.now(timezone.utc),
            )
        )
        self.db.commit()
        history_path = f"/api/users/{user_id}/branch-history"
        self.assertEqual(self.client.get(history_path).status_code, 403)

        # The account now belongs to the managers of the new branch.
        refused = self.client.patch(
            f"/api/users/{user_id}/hourly-wage",
            json={"hourly_wage_ils": "12.50"},
        )
        self.assertEqual(refused.status_code, 403, refused.text)
        other_manager = User(
            branch_id=self.other_branch.branch_id,
            full_name="مدير الجنوب",
            username="south.manager",
            password_hash="not-used",
            role="manager",
            is_active=True,
        )
        self.db.add(other_manager)
        self.db.commit()
        self.actor = other_manager
        branch_history = self.client.get(history_path)
        self.assertEqual(branch_history.status_code, 200)
        self.assertEqual(len(branch_history.json()), 2)
        self.assertEqual(branch_history.json()[-1]["old_branch_id"], self.branch.branch_id)
        self.assertEqual(
            branch_history.json()[-1]["new_branch_id"],
            self.other_branch.branch_id,
        )
        wage = self.client.patch(
            f"/api/users/{user_id}/hourly-wage",
            json={"hourly_wage_ils": "12.50"},
        )
        self.assertEqual(wage.status_code, 200, wage.text)
        self.assertEqual(wage.json()["hourly_wage_ils"], "12.50")
        wage_history = self.client.get(f"/api/users/{user_id}/wage-history")
        self.assertEqual(len(wage_history.json()), 2)
        self.assertEqual(wage_history.json()[-1]["old_wage_ils"], "10.00")

        reset = self.client.post(f"/api/users/{user_id}/reset-password")
        self.assertEqual(reset.status_code, 200, reset.text)
        temporary_password = reset.json()["temporary_password"]
        stored = self.db.get(User, user_id)
        self.assertTrue(stored.must_change_password)
        self.assertTrue(verify_password(temporary_password, stored.password_hash))

        disabled = self.client.patch(
            f"/api/users/{user_id}/status",
            json={"is_active": False},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertFalse(disabled.json()["is_active"])

    def test_employee_permissions_are_enforced_and_images_are_private(self):
        created = self._create_employee()
        self.assertEqual(created.status_code, 201, created.text)
        employee_id = created.json()["user_id"]
        employee = self.db.get(User, employee_id)
        self.assertTrue(has_permission(employee, "issue_transfers"))
        self.assertTrue(has_permission(employee, "payout_transfers"))

        self.actor = employee
        app.dependency_overrides[get_authenticated_user] = lambda: self.actor
        try:
            profile = self.client.get("/auth/me")
        finally:
            app.dependency_overrides.pop(get_authenticated_user, None)
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertTrue(profile.json()["can_issue_transfers"])
        self.assertTrue(profile.json()["can_payout_transfers"])
        self.assertEqual(self.client.get("/api/users").status_code, 403)
        self.assertEqual(
            self.client.get(f"/api/users/{self.manager.user_id}/id-image").status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/users/{employee_id}/id-image").status_code,
            200,
        )

        self.actor = self.manager
        permission_update = self.client.patch(
            f"/api/users/{employee_id}/permissions",
            json={"can_manage_users": True, "can_issue_transfers": True},
        )
        self.assertEqual(permission_update.status_code, 200, permission_update.text)
        self.assertTrue(permission_update.json()["can_manage_users"])
        self.assertTrue(permission_update.json()["can_issue_transfers"])
        self.db.refresh(employee)
        self.actor = self.db.get(User, employee_id)
        self.assertEqual(self.client.get("/api/users").status_code, 200)

    def test_user_management_permission_does_not_grant_wage_or_password_admin(self):
        created = self._create_employee()
        self.assertEqual(created.status_code, 201, created.text)
        employee_id = created.json()["user_id"]
        delegate = User(
            branch_id=self.branch.branch_id,
            full_name="مفوض إدارة المستخدمين",
            username="user.manager",
            password_hash="not-used",
            role="employee",
            is_active=True,
            can_manage_users=True,
        )
        self.db.add(delegate)
        self.db.commit()
        self.actor = delegate

        wage = self.client.patch(
            f"/api/users/{employee_id}/hourly-wage",
            json={"hourly_wage_ils": "12.50"},
        )
        reset = self.client.post(f"/api/users/{employee_id}/reset-password")

        self.assertEqual(wage.status_code, 403)
        self.assertEqual(reset.status_code, 403)


if __name__ == "__main__":
    unittest.main()
