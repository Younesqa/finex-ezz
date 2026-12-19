import base64
from io import BytesIO
import os
import unittest
from getpass import getpass
from types import SimpleNamespace

from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import get_db
from app.core.dependencies import get_current_user


class CustomersAPITests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        password = getpass("Test DB password: ")

        url = URL.create(
            "postgresql+psycopg",
            username="finex_test_user",
            password=password,
            host="127.0.0.1",
            port=55432,
            database="finex_cashbox_test",
        )

        cls.engine = create_engine(url)
        cls.TestSession = sessionmaker(
            bind=cls.engine,
            autoflush=False,
            autocommit=False,
        )

        with cls.engine.connect() as conn:
            database = conn.execute(
                text("SELECT current_database()")
            ).scalar()
            actor = conn.execute(
                text(
                    """
                    SELECT user_id, branch_id
                    FROM users
                    WHERE role = 'manager'
                    ORDER BY user_id
                    LIMIT 1
                    """
                )
            ).first()

        if database != "finex_cashbox_test":
            raise RuntimeError("Unsafe test database")
        if actor is None:
            raise RuntimeError("Test database needs a manager account")
        cls.actor = SimpleNamespace(
            user_id=actor.user_id,
            branch_id=actor.branch_id,
            role="manager",
        )

        def override_get_db():
            db = cls.TestSession()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: cls.actor

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        cls.engine.dispose()

    def test_customer_and_beneficiary_flow(self):
        image_buffer = BytesIO()
        Image.new("RGB", (160, 120), color="white").save(
            image_buffer,
            format="PNG",
        )
        customer_payload = {
            "full_name_ar": bytes.fromhex(
                "D8A3D8ADD985D8AF20D985D8ADD985D8AF"
            ).decode("utf-8"),
            "full_name_en": "Ahmed Mohammed",
            "phone": "0592222222",
            "city": "Hebron",
            "country": "Palestine",
            "customer_status": "regular",
            "document_type": "palestinian_id",
            "document_number": "987654321",
            "document_image_base64": base64.b64encode(
                image_buffer.getvalue()
            ).decode("ascii"),
        }

        response = self.client.post(
            "/customers",
            json=customer_payload,
        )
        self.assertEqual(response.status_code, 201, response.text)

        customer = response.json()
        customer_id = customer["customer_id"]

        self.assertEqual(customer["full_name_ar"], customer_payload["full_name_ar"])

        response = self.client.get("/customers")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(
            any(item["customer_id"] == customer_id for item in response.json())
        )

        response = self.client.get(f"/customers/{customer_id}")
        self.assertEqual(response.status_code, 200, response.text)

        response = self.client.patch(
            f"/customers/{customer_id}",
            json={"phone": "0593333333"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["phone"], "0593333333")

        beneficiary_payload = {
            "customer_id": customer_id,
            "full_name_ar": bytes.fromhex(
                "D985D8ADD985D8AF20D8A3D8ADD985D8AF"
            ).decode("utf-8"),
            "full_name_en": "Mohammed Ahmed",
            "phone": "0594444444",
            "country": "Palestine",
            "city": "Hebron",
        }

        response = self.client.post(
            f"/customers/{customer_id}/beneficiaries",
            json=beneficiary_payload,
        )
        self.assertEqual(response.status_code, 201, response.text)

        beneficiary = response.json()
        beneficiary_id = beneficiary["beneficiary_id"]

        response = self.client.get(
            f"/customers/{customer_id}/beneficiaries"
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(
            any(item["beneficiary_id"] == beneficiary_id
                for item in response.json())
        )

        response = self.client.patch(
            f"/customers/{customer_id}/beneficiaries/{beneficiary_id}",
            json={"phone": "0595555555"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["phone"], "0595555555")

        response = self.client.post(
            f"/customers/{customer_id}/beneficiaries",
            json={
                **beneficiary_payload,
                "customer_id": customer_id + 999,
            },
        )
        self.assertEqual(response.status_code, 400, response.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
