import unittest
from datetime import datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.branches import router as branches_router
from app.core.dependencies import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.auth_audit_event import AuthAuditEvent
from app.models.branch import Branch
from app.models.cashbox import Cashbox
from app.models.currency import Currency
from app.models.transfer_detail import TransferDetail
from app.models.user import User


class BranchesApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        # SQLite stand-in for the PostgreSQL function of the same name.
        @event.listens_for(cls.engine, "connect")
        def add_database_function(connection, _):
            connection.create_function(
                "finex_api_branch_has_cash", 1,
                lambda branch_id: connection.execute(
                    "SELECT EXISTS (SELECT 1 FROM cashboxes"
                    " WHERE branch_id = ? AND balance <> 0)", (branch_id,)
                ).fetchone()[0],
            )

        cls.SessionLocal = sessionmaker(bind=cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.create_all(self.engine)
        self.db = self.SessionLocal()
        self.branch = Branch(
            branch_name="Branch One",
            location="Main Street",
            phone="0590000001",
        )
        self.db.add(self.branch)
        self.db.flush()
        self.manager = User(
            branch_id=self.branch.branch_id,
            full_name="Branch Manager",
            username="branch-manager",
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

    def test_create_list_update_and_audit_branch(self):
        response = self.client.post(
            "/api/branches",
            json={
                "branch_name": "  Branch Two ",
                "location": "  West Road ",
                "phone": "0590000002",
                "email": "west@example.com",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        created = response.json()
        self.assertGreater(created["branch_id"], self.branch.branch_id)
        self.assertEqual(created["branch_name"], "Branch Two")
        self.assertEqual(created["created_by_user_id"], self.manager.user_id)
        self.assertTrue(created["is_active"])

        self.assertEqual(
            self.client.get("/api/branches").status_code,
            200,
        )
        active = self.client.get("/api/branches?active=true")
        self.assertEqual(active.status_code, 200, active.text)
        self.assertEqual(
            {branch["branch_id"] for branch in active.json()},
            {self.branch.branch_id, created["branch_id"]},
        )

        updated = self.client.patch(
            f"/api/branches/{created['branch_id']}",
            json={"phone": "0590000003", "email": None},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["phone"], "0590000003")
        self.assertIsNone(updated.json()["email"])

        events = self.db.scalars(
            select(AuthAuditEvent).where(
                AuthAuditEvent.branch_id == created["branch_id"]
            )
        ).all()
        self.assertEqual(
            {event.event_type for event in events},
            {"branch_created", "branch_updated"},
        )

    def test_backend_generates_branch_id_and_rejects_client_supplied_id(self):
        response = self.client.post(
            "/api/branches",
            json={
                "branch_id": 999,
                "branch_name": "Invalid",
                "location": "Somewhere",
                "phone": "0591234567",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_branch_status_change_returns_updated_branch(self):
        for is_active in (False, True):
            response = self.client.patch(
                f"/api/branches/{self.branch.branch_id}/status",
                json={"is_active": is_active},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["is_active"], is_active)

    def test_branch_cannot_be_deactivated_with_unsettled_cashbox(self):
        self.db.add(
            Currency(
                currency_id=1,
                currency_code="USD",
                currency_name="US dollar",
                is_active=True,
                created_at=datetime.now(),
            )
        )
        self.db.add(
            Cashbox(
                cashbox_id=20,
                branch_id=self.branch.branch_id,
                currency_id=1,
                balance=Decimal("10.00"),
                is_active=True,
                created_at=datetime.now(),
                updated_at=datetime.now(),
            )
        )
        self.db.commit()

        response = self.client.patch(
            f"/api/branches/{self.branch.branch_id}/status",
            json={"is_active": False},
        )
        self.assertEqual(response.status_code, 409, response.text)
        self.db.refresh(self.branch)
        self.assertTrue(self.branch.is_active)

    def test_branch_cannot_be_deactivated_with_pending_transfer(self):
        self.db.add(
            TransferDetail(
                transfer_id=30,
                transaction_id=30,
                fee_amount=Decimal("0"),
                sending_branch_id=self.branch.branch_id,
                payout_status="pending",
                created_at=datetime.now(),
            )
        )
        self.db.commit()

        response = self.client.patch(
            f"/api/branches/{self.branch.branch_id}/status",
            json={"is_active": False},
        )
        self.assertEqual(response.status_code, 409, response.text)

    def test_employee_only_sees_active_branches_and_cannot_manage_them(self):
        self.branch.is_active = False
        self.db.commit()
        self.actor = User(
            branch_id=self.branch.branch_id,
            full_name="Employee",
            username="branch-employee",
            password_hash="not-used",
            role="employee",
            is_active=True,
        )
        self.db.add(self.actor)
        self.db.commit()

        response = self.client.get("/api/branches")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [])

        response = self.client.post(
            "/api/branches",
            json={
                "branch_name": "Forbidden",
                "location": "Somewhere",
                "phone": "0591234567",
            },
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
