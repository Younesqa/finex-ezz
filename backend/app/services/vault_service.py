"""The vault of a branch and the movements between it and the employees' cashboxes.

The rules are in the database functions of migration e1a7c4d9b352, which know the actor only
by the proof.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.services.voucher_service import _translated as translated

_REQUEST = text("""
    SELECT o_request_id, o_already_processed FROM public.finex_api_request_vault_movement(
        :direction, :currency_id, :amount, CAST(:key AS uuid), :notes)
""")
_DECIDE = text("SELECT public.finex_api_decide_vault_request(:request_id, :approve, :reason)")
_CANCEL = text("SELECT public.finex_api_cancel_vault_request(:request_id)")
_LIST = text("""
    SELECT * FROM public.finex_api_list_vault_requests(
        :request_id, :status, :before_id, :limit)
""")
_STATEMENT = text("""
    SELECT * FROM public.finex_api_vault_statement(
        :currency_code, CAST(:created_from AS timestamptz),
        CAST(:created_to AS timestamptz), :skip, :limit)
""")


def get_vault(db: Session, *, actor_id: int) -> dict:
    rows = _read(db, actor_id, text("SELECT * FROM public.finex_api_vault()"))
    # Every branch has its vaults.
    return {"branch_id": rows[0]["branch_id"], "branch_name": rows[0]["branch_name"],
            "balances": rows}


def get_statement(db: Session, *, actor_id: int, **filters) -> dict:
    report = _read(db, actor_id, _STATEMENT, **filters)[0]
    currencies = report["currencies"] or []
    return {"currencies": currencies, "movements": report["movements"] or [],
            "movement_count": sum(c["movement_count"] for c in currencies)}


def list_requests(
    db: Session, *, actor_id: int, status: str | None, before_id: int | None, limit: int
) -> list:
    """Newest first: for a manager those of the branch, else the own ones."""
    return _read(db, actor_id, _LIST, request_id=None, status=status, before_id=before_id,
                 limit=limit)


def request_movement(
    db: Session, *, actor_id: int, direction: str, currency_id: int, amount: Decimal,
    notes: str | None, idempotency_key: UUID,
) -> tuple[dict, bool]:
    """The request, and whether an earlier call had already made it."""
    def post():
        made = db.execute(_REQUEST, {
            "direction": direction, "currency_id": currency_id, "amount": amount,
            "notes": notes, "key": str(idempotency_key),
        }).one()
        return made.o_request_id, made.o_already_processed
    return _change(db, actor_id, post)


def decide_request(
    db: Session, *, actor_id: int, request_id: int, approve: bool, reason: str | None
) -> dict:
    def post():
        db.execute(_DECIDE, {"request_id": request_id, "approve": approve, "reason": reason})
        return request_id, False
    return _change(db, actor_id, post)[0]


def cancel_request(db: Session, *, actor_id: int, request_id: int) -> dict:
    def post():
        db.execute(_CANCEL, {"request_id": request_id})
        return request_id, False
    return _change(db, actor_id, post)[0]


def _change(db: Session, actor_id: int, post) -> tuple[dict, bool]:
    try:
        act_as(db, actor_id)
        request_id, repeated = post()
        request = db.execute(_LIST, {"request_id": request_id, "status": None,
                                     "before_id": None, "limit": 1}).mappings().one()
        # Deferred constraints speak here.
        db.commit()
    except DBAPIError as error:
        raise translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return dict(request), repeated


def _read(db: Session, actor_id: int, statement, **values) -> list:
    try:
        act_as(db, actor_id)
        return db.execute(statement, values).mappings().all()
    except DBAPIError as error:
        raise translated(db, error) from error
