from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

# trg_require_open_cashbox of migration f3b6d8a1c470 says this for every kind of movement.
CASHBOX_CLOSED = "الصندوق مغلق بعد نهاية الوردية. يجب أن يفتح صاحبه وردية جديدة أولاً."


def business_error(error: DBAPIError, *, forbidden: str) -> HTTPException | None:
    """The HTTP error for a rule that a database function enforced, else None.

    SQLSTATE FXnnn carries the HTTP status and P0001 is a plain RAISE EXCEPTION; both
    have messages meant for the client. 42501 gets [forbidden], because PostgreSQL's own
    text for it names internal tables.
    """
    sqlstate = getattr(error.orig, "sqlstate", None) or ""
    if sqlstate == "42501":
        return HTTPException(403, forbidden)
    if sqlstate.startswith("FX"):
        return HTTPException(int(sqlstate[2:]), error.orig.diag.message_primary)
    if sqlstate == "P0001":
        return HTTPException(400, error.orig.diag.message_primary)
    return None
