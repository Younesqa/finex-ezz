from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.api.transfers import idempotency_conflict
from app.core.dependencies import get_current_user
from app.core.permissions import require_manager, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.voucher import (
    Capital,
    CapitalDeposit,
    CashArchive,
    CustomerAccount,
    CustomerTransferCreate,
    CustomerVoucherCreate,
    ExpenseCreate,
    ExpenseOptions,
    ExpenseVoid,
    OpeningBalance,
    OpeningBalanceCreate,
    Voucher,
    VoucherKind,
)
from app.services import voucher_service as service
from app.services.transfer_service import IdempotencyConflict

router = APIRouter(prefix="/api", tags=["Vouchers"])


@router.get("/expenses/options", response_model=ExpenseOptions)
def get_expense_options(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    return service.expense_options(db, actor_id=current_user.user_id)


@router.post("/expenses", response_model=Voucher, status_code=status.HTTP_201_CREATED)
def pay_expense(
    payload: ExpenseCreate,
    response: Response,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """An expense or a tax, paid from the own cashbox of whoever is signed in."""
    try:
        voucher, repeated = service.pay_expense(
            db, actor_id=current_user.user_id, data=payload,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict as error:
        raise idempotency_conflict(error) from error
    if repeated:
        response.status_code = status.HTTP_200_OK
    return voucher


@router.post("/expenses/{entry_id}/void", response_model=Voucher)
def void_expense(
    payload: ExpenseVoid,
    entry_id: int = Path(gt=0, le=2**63 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The amount returns to the cashbox that paid it. Only within the own branch."""
    return service.void_expense(
        db, actor_id=current_user.user_id, entry_id=entry_id, reason=payload.reason
    )


@router.post("/customer-vouchers", response_model=Voucher,
             status_code=status.HTTP_201_CREATED)
def post_customer_voucher(
    payload: CustomerVoucherCreate,
    response: Response,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    """Through the own cashbox, with a customer of the own branch."""
    try:
        voucher, repeated = service.post_customer_voucher(
            db, actor_id=current_user.user_id, data=payload,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict as error:
        raise idempotency_conflict(error) from error
    if repeated:
        response.status_code = status.HTTP_200_OK
    return voucher


@router.post("/customer-transfers", response_model=Voucher,
             status_code=status.HTTP_201_CREATED)
def post_customer_transfer(
    payload: CustomerTransferCreate,
    response: Response,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    """From the account of a customer of the own branch to that of another one."""
    try:
        voucher, repeated = service.post_customer_transfer(
            db, actor_id=current_user.user_id, data=payload,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict as error:
        raise idempotency_conflict(error) from error
    if repeated:
        response.status_code = status.HTTP_200_OK
    return voucher


@router.post("/customer-transfers/{entry_id}/void", response_model=Voucher)
def void_customer_transfer(
    payload: ExpenseVoid,
    entry_id: int = Path(gt=0, le=2**63 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The amount returns to who gave it. Only within the own branch."""
    return service.void_customer_transfer(
        db, actor_id=current_user.user_id, entry_id=entry_id, reason=payload.reason
    )


@router.get("/customer-accounts/{customer_id}", response_model=CustomerAccount)
def get_customer_account(
    customer_id: int = Path(gt=0, le=2**31 - 1),
    currency_code: Literal["USD", "ILS", "JOD", "EUR"] | None = None,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    return service.customer_account(
        db, actor_id=current_user.user_id, customer_id=customer_id,
        currency_code=currency_code, created_from=created_from, created_to=created_to,
        skip=skip, limit=limit,
    )


@router.get("/opening-balances", response_model=list[OpeningBalance])
def list_opening_balances(
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Of the own branch, newest first, also the voided ones."""
    return service.list_opening_balances(
        db, actor_id=current_user.user_id, skip=skip, limit=limit
    )


@router.post("/opening-balances", response_model=OpeningBalance,
             status_code=status.HTTP_201_CREATED)
def post_opening_balance(
    payload: OpeningBalanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Once for each cashbox, and for each customer in each currency."""
    return service.post_opening_balance(db, actor_id=current_user.user_id, data=payload)


@router.post("/opening-balances/{entry_id}/void", response_model=OpeningBalance)
def void_opening_balance(
    payload: ExpenseVoid,
    entry_id: int = Path(gt=0, le=2**63 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    return service.void_opening_balance(
        db, actor_id=current_user.user_id, entry_id=entry_id, reason=payload.reason
    )


@router.get("/capital", response_model=Capital)
def get_capital(
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Of the own branch. /cashboxes/deposits/owner-capital records it."""
    return service.capital(db, actor_id=current_user.user_id, skip=skip, limit=limit)


@router.post("/capital/{entry_id}/void", response_model=CapitalDeposit)
def void_capital(
    payload: ExpenseVoid,
    entry_id: int = Path(gt=0, le=2**63 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The cash leaves the cashbox that received it, if it is still there."""
    return service.void_capital(
        db, actor_id=current_user.user_id, entry_id=entry_id, reason=payload.reason
    )


@router.get("/cash-archive", response_model=CashArchive)
def get_cash_archive(
    user_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    vault: bool = False,
    currency_code: Literal["USD", "ILS", "JOD", "EUR"] | None = None,
    type: Literal["deposit", "withdrawal"] | None = None,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Every cash movement of the own branch: the cashbox of [user_id], the [vault], or all."""
    return service.cash_archive(
        db, actor_id=current_user.user_id, user_id=user_id, vault=vault,
        currency_code=currency_code, type=type, created_from=created_from,
        created_to=created_to, skip=skip, limit=limit,
    )


@router.get("/vouchers", response_model=list[Voucher])
def list_vouchers(
    kind: VoucherKind | None = None,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    entry_id: int | None = Query(default=None, gt=0, le=2**63 - 1),
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A manager: the own branch. An employee: what they did themselves. Newest first."""
    return service.list_vouchers(
        db, actor_id=current_user.user_id, kind=kind, created_from=created_from,
        created_to=created_to, entry_id=entry_id, skip=skip, limit=limit,
    )
