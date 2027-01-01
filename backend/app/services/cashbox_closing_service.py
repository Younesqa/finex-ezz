"""Closing a cashbox at the end of a shift.

The rules are in the database functions of migration f3b6d8a1c470, which know the actor only
by the proof. A closed cashbox refuses every movement there, with the message CASHBOX_CLOSED.
"""

import json

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.services.voucher_service import _translated as translated

_SHIFT = text("SELECT * FROM public.finex_api_cashbox_shift()")
_CLOSE = text("SELECT public.finex_api_close_cashbox(CAST(:counts AS jsonb), :notes)")
_DECIDE = text("SELECT public.finex_api_decide_cashbox_closing(:closing_id, :approve, :reason)")
_CANCEL = text("SELECT public.finex_api_cancel_cashbox_closing(:closing_id)")
_OPEN = text("SELECT public.finex_api_open_shift(:closing_id)")
_LIST = text("""
    SELECT * FROM public.finex_api_list_cashbox_closings(
        :closing_id, :status, :before_id, :limit)
""")


def get_shift(db: Session, *, actor_id: int) -> dict:
    return _run(db, actor_id, lambda: _shift(db))


def close(db: Session, *, actor_id: int, counts: list[dict], notes: str | None) -> dict:
    """Needs no key: a repeated request finds that the cashbox is closed."""
    def post():
        closing_id = db.execute(_CLOSE, {
            "counts": json.dumps(counts, default=str), "notes": notes}).scalar_one()
        return _closing(db, closing_id)
    return _run(db, actor_id, post)


def decide(
    db: Session, *, actor_id: int, closing_id: int, approve: bool, reason: str | None
) -> dict:
    def post():
        db.execute(_DECIDE, {"closing_id": closing_id, "approve": approve, "reason": reason})
        return _closing(db, closing_id)
    return _run(db, actor_id, post)


def cancel(db: Session, *, actor_id: int, closing_id: int) -> dict:
    def post():
        db.execute(_CANCEL, {"closing_id": closing_id})
        return _closing(db, closing_id)
    return _run(db, actor_id, post)


def open_shift(db: Session, *, actor_id: int, closing_id: int) -> dict:
    def post():
        db.execute(_OPEN, {"closing_id": closing_id})
        return _shift(db)
    return _run(db, actor_id, post)


def list_closings(
    db: Session, *, actor_id: int, status: str | None, before_id: int | None, limit: int
) -> list:
    """Newest first: for a manager those of the branch, else the own ones."""
    return _run(db, actor_id, lambda: db.execute(_LIST, {
        "closing_id": None, "status": status, "before_id": before_id, "limit": limit,
    }).mappings().all())


def _closing(db: Session, closing_id: int) -> dict:
    return dict(db.execute(_LIST, {
        "closing_id": closing_id, "status": None, "before_id": None, "limit": 1,
    }).mappings().one())


def _shift(db: Session) -> dict:
    row = db.execute(_SHIFT).mappings().one()
    closing = _closing(db, row["active_closing_id"]) if row["active_closing_id"] else None
    return {"status": closing["status"] if closing else "open", "opened_at": row["opened_at"],
            "currencies": row["currencies"] or [], "closing": closing}


def _run(db: Session, actor_id: int, action):
    try:
        act_as(db, actor_id)
        result = action()
        # Deferred constraints speak here.
        db.commit()
    except DBAPIError as error:
        raise translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return result
