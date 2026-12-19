import unittest
from unittest.mock import Mock

from sqlalchemy.exc import DBAPIError

from app.core.db_retry import run_with_deadlock_retry


class _PostgresDeadlock(Exception):
    sqlstate = "40P01"


class _OtherPostgresError(Exception):
    sqlstate = "23505"


class DeadlockRetryTests(unittest.TestCase):
    def test_retries_complete_operation_once_after_deadlock(self):
        db = Mock()
        attempts = 0

        def operation():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise DBAPIError("statement", None, _PostgresDeadlock())
            return "committed"

        self.assertEqual(run_with_deadlock_retry(db, operation), "committed")
        self.assertEqual(attempts, 2)
        db.rollback.assert_called_once_with()

    def test_does_not_retry_non_deadlock_errors(self):
        db = Mock()
        operation = Mock(side_effect=DBAPIError("statement", None, _OtherPostgresError()))

        with self.assertRaises(DBAPIError):
            run_with_deadlock_retry(db, operation)

        operation.assert_called_once_with()
        db.rollback.assert_called_once_with()

    def test_deadlock_retries_are_bounded(self):
        db = Mock()
        operation = Mock(side_effect=DBAPIError("statement", None, _PostgresDeadlock()))

        with self.assertRaises(DBAPIError):
            run_with_deadlock_retry(db, operation, max_attempts=2)

        self.assertEqual(operation.call_count, 2)
        self.assertEqual(db.rollback.call_count, 2)


if __name__ == "__main__":
    unittest.main()
