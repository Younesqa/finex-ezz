import unittest
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock

from fastapi import HTTPException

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

    def test_duplicate_idempotency_key_returns_existing_deposit(self):
        existing = {
            "cashbox_transaction_id": 55,
            "cashbox_id": self.cashbox_id,
            "currency_id": 1,
            "user_id": self.user.user_id,
            "transaction_id": None,
            "transaction_type": "deposit",
            "amount": Decimal("100.00"),
            "journal_entry_id": 77,
            "entry_status": "posted",
        }

        self.db.execute.return_value.mappings.return_value.first.return_value = existing

        result = deposit_owner_capital(
            db=self.db,
            current_user=self.user,
            cashbox_id=self.cashbox_id,
            amount=self.amount,
            idempotency_key=self.key,
        )

        self.assertEqual(result["cashbox_transaction_id"], 55)
        self.assertEqual(result["journal_entry_id"], 77)
        self.assertEqual(result["amount"], "100.00")
        self.assertEqual(result["currency_id"], 1)
        self.assertEqual(result["status"], "already_processed")

        # Only advisory lock and duplicate lookup should execute.
        self.assertEqual(self.db.execute.call_count, 2)
        self.db.commit.assert_called_once()
        self.db.rollback.assert_not_called()

    def test_duplicate_key_with_different_amount_returns_conflict(self):
        existing = {
            "cashbox_transaction_id": 55,
            "cashbox_id": self.cashbox_id,
            "currency_id": 1,
            "user_id": self.user.user_id,
            "transaction_id": None,
            "transaction_type": "deposit",
            "amount": Decimal("100.00"),
            "journal_entry_id": 77,
            "entry_status": "posted",
        }

        self.db.execute.return_value.mappings.return_value.first.return_value = existing

        with self.assertRaises(HTTPException) as ctx:
            deposit_owner_capital(
                db=self.db,
                current_user=self.user,
                cashbox_id=self.cashbox_id,
                amount=Decimal("200.00"),
                idempotency_key=self.key,
            )

        self.assertEqual(ctx.exception.status_code, 409)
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


    def test_successful_deposit_executes_accounting_in_correct_order(self):
        advisory_result = Mock()

        existing_result = Mock()
        existing_result.mappings.return_value.first.return_value = None

        cashbox_result = Mock()
        cashbox_result.mappings.return_value.first.return_value = {
            "cashbox_id": self.cashbox_id,
            "branch_id": self.user.branch_id,
            "currency_id": 1,
        }

        rate_result = Mock()
        rate_result.scalar_one.return_value = Decimal("1.0")

        accounts_result = Mock()
        accounts_result.mappings.return_value.all.return_value = [
            {"account_id": 6, "account_code": "1100"},
            {"account_id": 9, "account_code": "3100"},
        ]

        journal_result = Mock()
        journal_result.scalar_one.return_value = 900

        movement_result = Mock()
        movement_result.scalar_one.return_value = 901

        update_result = Mock()
        update_result.rowcount = 1

        self.db.execute.side_effect = [
            advisory_result,
            existing_result,
            cashbox_result,
            rate_result,
            accounts_result,
            journal_result,
            Mock(),
            Mock(),
            movement_result,
            Mock(),
            update_result,
        ]

        result = deposit_owner_capital(
            db=self.db,
            current_user=self.user,
            cashbox_id=self.cashbox_id,
            amount=self.amount,
            idempotency_key=self.key,
        )

        self.assertEqual(result["cashbox_transaction_id"], 901)
        self.assertEqual(result["journal_entry_id"], 900)
        self.assertEqual(result["amount"], "100.00")
        self.assertEqual(result["currency_id"], 1)
        self.assertEqual(result["status"], "posted")

        calls = self.db.execute.call_args_list
        sql_statements = [str(call.args[0]) for call in calls]

        self.assertIn("INSERT INTO journal_entries", sql_statements[5])
        self.assertIn("INSERT INTO journal_entry_lines", sql_statements[6])
        self.assertIn("INSERT INTO journal_entry_lines", sql_statements[7])
        self.assertIn("record_cashbox_movement", sql_statements[8])
        self.assertIn("INSERT INTO cashbox_journal_links", sql_statements[9])
        self.assertIn("UPDATE journal_entries", sql_statements[10])

        self.db.commit.assert_called_once()
        self.db.rollback.assert_not_called()



if __name__ == "__main__":
    unittest.main()
