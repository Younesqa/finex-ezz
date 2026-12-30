"""Official accounting valuation rates of a branch. The database functions authorize,
validate, audit and protect them, and keep every branch to its own rates; this module
only calls those functions."""

from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_errors import business_error


_FORBIDDEN = "Not authorized to manage valuation rates"

def list_rates(db: Session, *, actor_id: int) -> dict:
    """The actor's branch only: a manager gets its history, others the rates in force."""
    return {
        "currencies": _read(db, "SELECT * FROM public.finex_api_branch_currencies(:a)", actor_id),
        "rates": _read(db, "SELECT * FROM public.finex_api_list_valuation_rates(:a)", actor_id),
    }


def _read(db: Session, sql: str, actor_id: int) -> list[dict]:
    try:
        act_as(db, actor_id)
        return [dict(row) for row in db.execute(text(sql), {"a": actor_id}).mappings()]
    except DBAPIError as error:
        db.rollback()
        translated = business_error(error, forbidden="Not authorized to read valuation rates")
        if translated is None:
            raise
        raise translated from error


def _run(db: Session, sql: str, params: dict) -> None:
    try:
        act_as(db, params["actor_id"])
        db.execute(text(sql), params)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            409, "A valuation rate already starts at this time"
        ) from error
    except DBAPIError as error:
        db.rollback()
        translated = business_error(error, forbidden=_FORBIDDEN)
        if translated is None:
            raise
        raise translated from error


def add_rate(
    db: Session,
    *,
    actor_id: int,
    currency_id: int,
    usd_per_unit: Decimal,
    effective_at: datetime | None,
    approval_source: str,
    notes: str | None,
) -> None:
    _run(
        db,
        """
            SELECT public.finex_api_add_valuation_rate(
                :actor_id, :currency_id, CAST(:usd_per_unit AS numeric),
                CAST(:effective_at AS timestamptz), :approval_source, :notes)
        """,
        {
            "actor_id": actor_id,
            "currency_id": currency_id,
            "usd_per_unit": usd_per_unit,
            "effective_at": effective_at,
            "approval_source": approval_source,
            "notes": notes,
        },
    )


def cancel_rate(db: Session, *, actor_id: int, valuation_id: int) -> None:
    _run(
        db,
        "SELECT public.finex_api_cancel_valuation_rate(:actor_id, :valuation_id)",
        {"actor_id": actor_id, "valuation_id": valuation_id},
    )
