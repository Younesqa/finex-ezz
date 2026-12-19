import os
import unittest
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import get_db
from app.core.dependencies import get_current_user


class ExchangeRatesAPITests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        password = os.environ.get("FINEX_TEST_PASSWORD")
        if not password:
            raise RuntimeError("FINEX_TEST_PASSWORD is not configured")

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
            database = conn.execute(text("SELECT current_database()")).scalar()

            if database != "finex_cashbox_test":
                raise RuntimeError("Unsafe test database")

            manager = conn.execute(text("""
                    SELECT user_id, is_active, can_manage_exchange_rates
                    FROM users
                    WHERE username = 'test_rate_manager'
                """)).one_or_none()

            if manager is None or not manager.is_active:
                raise RuntimeError("Test rate manager not found or inactive")

            if not manager.can_manage_exchange_rates:
                raise RuntimeError("Test user lacks exchange-rate permission")

            cls.manager_id = manager.user_id

        cls.current_user = SimpleNamespace(
            user_id=cls.manager_id,
            can_manage_exchange_rates=True,
        )

        def override_get_db():
            db = cls.TestSession()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: cls.current_user

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)

        with cls.engine.begin() as conn:
            conn.execute(text("""
                    DELETE FROM exchange_rate_history
                    WHERE base_currency_id = 1
                      AND quote_currency_id = 2
                """))
            conn.execute(text("""
                    DELETE FROM exchange_rates
                    WHERE base_currency_id = 1
                      AND quote_currency_id = 2
                """))

        cls.engine.dispose()

    def test_exchange_rate_api_flow(self):
        payload = {
            "base_currency_id": 1,
            "quote_currency_id": 2,
            "buy_rate": "3.70000000",
            "sell_rate": "3.75000000",
        }

        response = self.client.post(
            "/exchange-rates",
            json=payload,
        )
        self.assertEqual(response.status_code, 201, response.text)

        rate = response.json()
        rate_id = rate["rate_id"]

        self.assertEqual(rate["updated_by"], self.manager_id)

        response = self.client.get("/exchange-rates")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(any(item["rate_id"] == rate_id for item in response.json()))

        response = self.client.get(f"/exchange-rates/{rate_id}")
        self.assertEqual(response.status_code, 200, response.text)

        response = self.client.patch(
            f"/exchange-rates/{rate_id}",
            json={"buy_rate": "3.72000000"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["buy_rate"], "3.72000000")
        self.assertEqual(response.json()["sell_rate"], "3.75000000")

        response = self.client.get(f"/exchange-rates/{rate_id}/history")
        self.assertEqual(response.status_code, 200, response.text)

        history = response.json()
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["change_type"], "UPDATE")
        self.assertEqual(history[1]["change_type"], "INSERT")
        self.assertEqual(history[0]["changed_by"], self.manager_id)

        response = self.client.post(
            "/exchange-rates",
            json=payload,
        )
        self.assertEqual(response.status_code, 409, response.text)

        invalid_payload = {
            **payload,
            "base_currency_id": 9999,
        }
        response = self.client.post(
            "/exchange-rates",
            json=invalid_payload,
        )
        self.assertEqual(response.status_code, 400, response.text)

        type(self).current_user = SimpleNamespace(
            user_id=1,
            can_manage_exchange_rates=False,
        )

        response = self.client.post(
            "/exchange-rates",
            json={
                **payload,
                "base_currency_id": 1,
                "quote_currency_id": 3,
            },
        )
        self.assertEqual(response.status_code, 403, response.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
