from collections.abc import Callable
from typing import TypeVar

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session


T = TypeVar("T")
POSTGRES_DEADLOCK_SQLSTATE = "40P01"


def is_postgres_deadlock(error: DBAPIError) -> bool:
    original = error.orig
    return (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    ) == POSTGRES_DEADLOCK_SQLSTATE


def run_with_deadlock_retry(
    db: Session,
    operation: Callable[[], T],
    *,
    max_attempts: int = 2,
) -> T:
    """Retry a complete transaction once after PostgreSQL aborts a deadlock.

    The callback must include its commit. Retrying only a statement inside an
    aborted PostgreSQL transaction is invalid. Non-deadlock errors propagate.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least one")

    for attempt in range(max_attempts):
        try:
            return operation()
        except DBAPIError as error:
            db.rollback()
            if not is_postgres_deadlock(error) or attempt + 1 >= max_attempts:
                raise

    raise AssertionError("unreachable")
