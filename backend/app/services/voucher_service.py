"""Expenses, taxes and customer vouchers of the own cashbox, opening balances, and the list
of cash vouchers.

The rules are in finex_api_pay_expense() and finex_api_list_vouchers() of migration
b8e3f1a6c924, in finex_api_void_expense() of c7a5d2e8f413, and in
finex_api_post_customer_voucher() and finex_api_customer_account() of e2c8b5f7a936, and for
opening balances in f7d3a9c1e584, and between customers in d2a7f4c8e159,
for the capital of a branch in a7e2b9d5c413, and for the archive of cash movements in
b6d3f9a1e728. All take the actor only with the proof.
"""

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_errors import business_error
from app.schemas.voucher import (
    CustomerTransferCreate,
    CustomerVoucherCreate,
    ExpenseCreate,
    OpeningBalanceCreate,
)
from app.services import cashbox_service
from app.services.transfer_service import IdempotencyConflict

# The function or the table of the migration is missing.
_NOT_INSTALLED = ("42883", "42P01")
_KEY_REUSED = "FX412"

_PAY = text("""
    SELECT o_entry_id, o_already_processed FROM public.finex_api_pay_expense(
        :actor_id, :category_code, :currency_id, :amount, CAST(:key AS uuid), :description)
""")
_POST_CUSTOMER_VOUCHER = text("""
    SELECT o_entry_id, o_already_processed FROM public.finex_api_post_customer_voucher(
        :actor_id, :customer_id, :purpose, :currency_id, :amount, CAST(:key AS uuid),
        :description)
""")
_POST_CUSTOMER_TRANSFER = text("""
    SELECT o_entry_id, o_already_processed FROM public.finex_api_post_customer_transfer(
        :actor_id, :from_customer_id, :to_customer_id, :currency_id, :amount,
        CAST(:key AS uuid), :description)
""")
_VOID_CUSTOMER_TRANSFER = text("""
    SELECT public.finex_api_void_customer_transfer(:actor_id, :entry_id, :reason)
""")
_ACCOUNT = text("""
    SELECT * FROM public.finex_api_customer_account(
        :actor_id, :customer_id, :currency_code, CAST(:created_from AS timestamptz),
        CAST(:created_to AS timestamptz), :skip, :limit)
""")
_VOID = text("""
    SELECT public.finex_api_void_expense(:actor_id, :entry_id, :reason)
""")
_POST_OPENING = text("""
    SELECT public.finex_api_post_opening_balance(
        :actor_id, :cashbox_id, :customer_id, :currency_id, :amount, :description)
""")
_VOID_OPENING = text("""
    SELECT public.finex_api_void_opening_balance(:actor_id, :entry_id, :reason)
""")
_OPENINGS = text("""
    SELECT * FROM public.finex_api_list_opening_balances(:actor_id, :entry_id, :skip, :limit)
""")
_CAPITAL = text("""
    SELECT * FROM public.finex_api_capital(:actor_id, :entry_id, :skip, :limit)
""")
_VOID_CAPITAL = text("""
    SELECT public.finex_api_void_capital(:actor_id, :entry_id, :reason)
""")
_ARCHIVE = text("""
    SELECT * FROM public.finex_api_cash_archive(
        :actor_id, :user_id, :vault, :currency_code, :type,
        CAST(:created_from AS timestamptz), CAST(:created_to AS timestamptz), :skip, :limit)
""")
_LIST = text("""
    SELECT * FROM public.finex_api_list_vouchers(
        :actor_id, :kind, CAST(:created_from AS timestamptz),
        CAST(:created_to AS timestamptz), :entry_id, :skip, :limit)
""")


def expense_options(db: Session, *, actor_id: int) -> dict:
    try:
        categories = db.execute(text("""
            SELECT category_code, category_name, is_tax FROM public.expense_categories
            WHERE is_active ORDER BY sort_order
        """)).mappings().all()
    except DBAPIError as error:
        raise _translated(db, error) from error
    cashboxes = cashbox_service.list_employee_cashboxes(db, actor_id=actor_id)
    return {
        "categories": categories,
        "balances": cashboxes[0]["balances"] if cashboxes else [],
    }


def pay_expense(
    db: Session, *, actor_id: int, data: ExpenseCreate, idempotency_key: UUID
) -> tuple[dict, bool]:
    """The voucher, and whether an earlier request had already paid it."""
    return _post(db, _PAY, actor_id, data, idempotency_key)


def post_customer_voucher(
    db: Session, *, actor_id: int, data: CustomerVoucherCreate, idempotency_key: UUID
) -> tuple[dict, bool]:
    """The voucher, and whether an earlier request had already posted it."""
    return _post(db, _POST_CUSTOMER_VOUCHER, actor_id, data, idempotency_key)


def post_customer_transfer(
    db: Session, *, actor_id: int, data: CustomerTransferCreate, idempotency_key: UUID
) -> tuple[dict, bool]:
    """The voucher, and whether an earlier request had already posted it."""
    return _post(db, _POST_CUSTOMER_TRANSFER, actor_id, data, idempotency_key)


def customer_account(db: Session, *, actor_id: int, **filters) -> dict:
    try:
        act_as(db, actor_id)
        return db.execute(_ACCOUNT, {"actor_id": actor_id, **filters}).mappings().one()
    except DBAPIError as error:
        raise _translated(db, error) from error


def _post(
    db: Session, statement, actor_id: int,
    data: ExpenseCreate | CustomerVoucherCreate | CustomerTransferCreate,
    idempotency_key: UUID,
) -> tuple[dict, bool]:
    try:
        act_as(db, actor_id)
        posted = db.execute(statement, {
            "actor_id": actor_id, "key": str(idempotency_key), **data.model_dump(),
        }).one()
        voucher = _vouchers(db, actor_id, entry_id=posted.o_entry_id)[0]
        # Deferred constraints speak here.
        db.commit()
    except DBAPIError as error:
        raise _translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return voucher, posted.o_already_processed


def void_expense(db: Session, *, actor_id: int, entry_id: int, reason: str) -> dict:
    """Repeating it with the same reason changes nothing and gives the same answer."""
    return _void(db, _VOID, actor_id, entry_id, reason)


def void_customer_transfer(db: Session, *, actor_id: int, entry_id: int, reason: str) -> dict:
    """Repeating it with the same reason changes nothing and gives the same answer."""
    return _void(db, _VOID_CUSTOMER_TRANSFER, actor_id, entry_id, reason)


def _void(db: Session, statement, actor_id: int, entry_id: int, reason: str) -> dict:
    try:
        act_as(db, actor_id)
        db.execute(statement, {"actor_id": actor_id, "entry_id": entry_id, "reason": reason})
        voucher = _vouchers(db, actor_id, entry_id=entry_id)[0]
        db.commit()
    except DBAPIError as error:
        raise _translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return voucher


def list_opening_balances(db: Session, *, actor_id: int, skip: int, limit: int) -> list:
    try:
        act_as(db, actor_id)
        return _openings(db, actor_id, skip=skip, limit=limit)
    except DBAPIError as error:
        raise _translated(db, error) from error


def post_opening_balance(db: Session, *, actor_id: int, data: OpeningBalanceCreate) -> dict:
    """Needs no key: a repeated request finds that the opening balance exists."""
    return _change_opening(db, _POST_OPENING, actor_id, **data.model_dump())


def void_opening_balance(db: Session, *, actor_id: int, entry_id: int, reason: str) -> dict:
    """Repeating it with the same reason changes nothing and gives the same answer."""
    return _change_opening(db, _VOID_OPENING, actor_id, entry_id=entry_id, reason=reason)


def capital(db: Session, *, actor_id: int, skip: int, limit: int) -> dict:
    try:
        act_as(db, actor_id)
        return _capital(db, actor_id, skip=skip, limit=limit)
    except DBAPIError as error:
        raise _translated(db, error) from error


def cash_archive(db: Session, *, actor_id: int, **filters) -> dict:
    try:
        act_as(db, actor_id)
        return db.execute(_ARCHIVE, {"actor_id": actor_id, **filters}).mappings().one()
    except DBAPIError as error:
        raise _translated(db, error) from error


def void_capital(db: Session, *, actor_id: int, entry_id: int, reason: str) -> dict:
    """Repeating it with the same reason changes nothing and gives the same answer."""
    try:
        act_as(db, actor_id)
        db.execute(_VOID_CAPITAL, {
            "actor_id": actor_id, "entry_id": entry_id, "reason": reason})
        deposit = _capital(db, actor_id, entry_id=entry_id)["deposits"][0]
        db.commit()
    except DBAPIError as error:
        raise _translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return deposit


def _capital(db: Session, actor_id: int, **filters) -> dict:
    values = {"entry_id": None, "skip": 0, "limit": 1, **filters}
    return db.execute(_CAPITAL, {"actor_id": actor_id, **values}).mappings().one()


def _change_opening(db: Session, statement, actor_id: int, **values) -> dict:
    try:
        act_as(db, actor_id)
        posted = db.execute(statement, {"actor_id": actor_id, **values}).scalar_one()
        opening = _openings(db, actor_id, entry_id=values.get("entry_id", posted))[0]
        # Deferred constraints speak here.
        db.commit()
    except DBAPIError as error:
        raise _translated(db, error) from error
    except Exception:
        db.rollback()
        raise
    return opening


def _openings(db: Session, actor_id: int, **filters) -> list:
    values = {"entry_id": None, "skip": 0, "limit": 1, **filters}
    return db.execute(_OPENINGS, {"actor_id": actor_id, **values}).mappings().all()


def list_vouchers(
    db: Session,
    *,
    actor_id: int,
    kind: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    entry_id: int | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list:
    try:
        act_as(db, actor_id)
        return _vouchers(
            db, actor_id, kind=kind, created_from=created_from, created_to=created_to,
            entry_id=entry_id, skip=skip, limit=limit,
        )
    except DBAPIError as error:
        raise _translated(db, error) from error


def _vouchers(db: Session, actor_id: int, **filters) -> list:
    values = {"kind": None, "created_from": None, "created_to": None, "entry_id": None,
              "skip": 0, "limit": 1, **filters}
    return db.execute(_LIST, {"actor_id": actor_id, **values}).mappings().all()


def _translated(db: Session, error: DBAPIError) -> Exception:
    db.rollback()
    sqlstate = getattr(error.orig, "sqlstate", None)
    if sqlstate in _NOT_INSTALLED:
        return HTTPException(503, "هذا القسم غير مفعّل على الخادم بعد.")
    if sqlstate == _KEY_REUSED:
        return IdempotencyConflict(error.orig.diag.message_primary)
    return business_error(error, forbidden="لا تملك صلاحية تنفيذ هذه العملية.") or error
