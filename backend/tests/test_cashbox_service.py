import unittest
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock

from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

from app.services.cashbox_service import deposit_owner_capital


class CashboxDepositTests(unittest.TestCase):

    def setUp(self):
        self.db = Mock()
        self.user = SimpleNamespace(
            user_id=10,
            branch_id=6,
            is_active=True,
        )
        self.cashbox_id = 1
        self.amount = Decimal("100.00")
        self.key = uuid4()

    def test_rejects_inactive_user(self):
        self.user.is_active = False

        with self.assertRaises(HTTPException) as ctx:
            deposit_owner_capital(
                self.db, self.user, self.cashbox_id, self.amount, self.key
            )

        self.assertEqual(ctx.exception.status_code, 403)
        self.db.execute.assert_not_called()
        self.db.rollback.assert_called_once()

    def test_rejects_zero_amount(self):
        with self.assertRaises(HTTPException) as ctx:
            deposit_owner_capital(
                self.db, self.user, self.cashbox_id, Decimal("0.00"), self.key
            )

        self.assertEqual(ctx.exception.status_code, 400)
        self.db.execute.assert_not_called()
        self.db.rollback.assert_called_once()

    def test_rejects_negative_amount(self):
        with self.assertRaises(HTTPException) as ctx:
            deposit_owner_capital(
                self.db, self.user, self.cashbox_id, Decimal("-10.00"), self.key
            )

        self.assertEqual(ctx.exception.status_code, 400)
        self.db.execute.assert_not_called()
        self.db.rollback.assert_called_once()

    def test_rejects_amount_with_more_than_two_decimal_places(self):
        with self.assertRaises(HTTPException) as ctx:
            deposit_owner_capital(
                self.db, self.user, self.cashbox_id, Decimal("10.123"), self.key
            )

        self.assertEqual(ctx.exception.status_code, 400)
        self.db.execute.assert_not_called()
        self.db.rollback.assert_called_once()

    def deposit(self, amount=None):
        return deposit_owner_capital(
            db=self.db,
            current_user=self.user,
            cashbox_id=self.cashbox_id,
            amount=amount or self.amount,
            idempotency_key=self.key,
        )

    def test_returns_function_result_as_posted_or_replayed(self):
        for replayed, status in ((False, "posted"), (True, "already_processed")):
            with self.subTest(status=status):
                self.db.reset_mock()
                self.db.execute.return_value.mappings.return_value.one.return_value = {
                    "o_movement_id": 55,
                    "o_entry_id": 77,
                    "o_currency_id": 1,
                    "o_already_processed": replayed,
                }
                self.assertEqual(self.deposit(), {
                    "cashbox_transaction_id": 55,
                    "journal_entry_id": 77,
                    "amount": "100.00",
                    "currency_id": 1,
                    "status": status,
                })
                self.db.execute.assert_called_once()
                self.db.commit.assert_called_once()
                self.db.rollback.assert_not_called()

    def test_database_errors_become_http_errors(self):
        for sqlstate, status in (("FX404", 404), ("FX409", 409), ("42501", 403)):
            with self.subTest(sqlstate=sqlstate):
                self.db.reset_mock()
                original = Exception("refused")
                original.sqlstate = sqlstate
                original.diag = SimpleNamespace(message_primary="refused")
                self.db.execute.side_effect = DBAPIError("SELECT", {}, original)
                with self.assertRaises(HTTPException) as ctx:
                    self.deposit()
                self.assertEqual(ctx.exception.status_code, status)
                self.db.commit.assert_not_called()
                self.db.rollback.assert_called_once()

    def test_database_error_triggers_rollback(self):
        self.db.execute.side_effect = RuntimeError("Simulated database failure")

        with self.assertRaises(RuntimeError):
            deposit_owner_capital(
                db=self.db,
                current_user=self.user,
                cashbox_id=self.cashbox_id,
                amount=self.amount,
                idempotency_key=self.key,
            )

        self.db.rollback.assert_called_once()
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
