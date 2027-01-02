from datetime import datetime

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Path, Query, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from uuid import UUID

from app.core.db_errors import CASHBOX_CLOSED, business_error
from app.core.dependencies import get_current_user
from app.core.permissions import (
    require_any_permission,
    require_manager,
    require_permission,
)
from app.db.session import get_db
from app.models.user import User
from app.schemas.transfer import (
    CancelRequest,
    TransferApprovalView,
    TransferApprovalStatus,
    TransferCreate,
    TransferCollectCreate,
    TransferPayoutCreate,
    TransfersToday,
    TransferCreateResponse,
    TransferCurrency,
    TransferDecision,
    TransferFeeRule,
    TransferOperationResponse,
    TransferView,
)
from app.services import transfer_service as service
from app.services.payout_authorization_service import NO_RECEIVING_BRANCH


router = APIRouter(
    prefix="/transfers",
    tags=["Transfers"],
)


def resolve_idempotency_key(
    header_key: UUID | None,
    body_key: UUID | None,
) -> UUID:
    """Take the key from the header or the body; it is mandatory for money movement."""
    if header_key and body_key and header_key != body_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header does not match idempotency_key in the body",
        )
    key = header_key or body_key
    if key is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required",
        )
    return key


def idempotency_conflict(exc: Exception) -> HTTPException:
    """The header tells clients that the key itself was refused, not the operation."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=str(exc),
        headers={"Idempotency-Status": "conflict"},
    )


_NO_RATE = "No accounting valuation rate for currency "


def paying_branch_without_rate(exc: SQLAlchemyError) -> HTTPException | None:
    """A payout refused for want of a rate in the paying branch. The transaction was
    rolled back, so the transfer stays ready to be paid once the branch has a rate."""
    original = getattr(exc, "orig", None)
    if getattr(original, "sqlstate", None) != "P0001":
        return None
    message = original.diag.message_primary or ""
    if not message.startswith(_NO_RATE):
        return None
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The paying branch has no official valuation rate for currency "
        + message.removeprefix(_NO_RATE),
    )


_PAYOUT_REFUSALS = {
    "authorization_required": (
        403,
        "تُصرف الحوالة في فرع الاستلام فقط، أو في فرعك بعد موافقة مدير فرع الاستلام.",
    ),
    "authorization_expired": (
        409,
        "انتهت صلاحية الموافقة على الصرف في فرعك. يلزم طلب جديد.",
    ),
    "authorization_used": (409, "استُخدمت الموافقة على الصرف في فرعك مسبقاً."),
    "authorization_invalid": (409, "لم تعد الموافقة على الصرف في فرعك صالحة."),
    "no_receiving_branch": (409, NO_RECEIVING_BRANCH),
    "beneficiary_snapshot_missing": (
        409,
        "بيانات المستفيد المثبتة عند التحصيل غير موجودة، ولا يمكن صرف الحوالة.",
    ),
}


def payout_branch_refusal(exc: SQLAlchemyError) -> HTTPException | None:
    """A payout refused by a rule of the transfer; nothing was paid or used up."""
    original = getattr(exc, "orig", None)
    if getattr(original, "sqlstate", None) not in ("FX403", "FX409"):
        return None
    refusal = _PAYOUT_REFUSALS.get(original.diag.message_primary)
    return HTTPException(*refusal) if refusal else None


_RULE_REFUSALS = {
    "transfer_approval_pending": (
        409, "الحوالة بانتظار موافقة مدير الفرع، ولا يمكن تحصيلها قبل ذلك."),
    "transfer_approval_rejected": (409, "رفض مدير الفرع هذه الحوالة، ولا يمكن تحصيلها."),
    "approval_not_configured": (
        409, "حد الموافقة على الحوالات غير مضبوط في إعدادات النظام."),
    "fee_differs": (
        409, "العمولة لا تطابق ما حدده مدير الفرع، أو تغيّرت للتو. راجعها وحاول مجدداً."),
    "transfer_above_limit": (
        409, "قيمة الحوالة أعلى من الحد الأعلى المحدد في إعدادات النظام."),
    "invalid_fee_rule": (409, "العملة أو قيمة العمولة غير صالحة."),
    "already_decided": (409, "تمت معالجة هذا الطلب مسبقاً."),
    "transfer_already_collected": (
        409, "حُصّلت هذه الحوالة من قبل، ومبلغها مسجل في الصندوق."),
    "employee_unavailable": (
        409, "لا يمكن الموافقة: الموظف صاحب الطلب معطّل أو انتقل إلى فرع آخر."),
    "employee_without_cashbox": (
        409, "لا يمكن الموافقة: ليس للموظف صندوق نشط بعملة الحوالة."),
    "reason_required": (409, "السبب مطلوب (من 5 إلى 500 حرف)."),
    "request_not_found": (404, "طلب الحوالة غير موجود في فرعك."),
    CASHBOX_CLOSED: (409, CASHBOX_CLOSED),
}


def handle_database_error(exc: SQLAlchemyError):
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None)

    if sqlstate == "42501":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to perform this operation",
        ) from exc

    if sqlstate == "23505":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This operation conflicts with an existing record",
        ) from exc

    if sqlstate in ("FX404", "FX409"):
        refusal = _RULE_REFUSALS.get(original.diag.message_primary)
        if refusal is not None:
            raise HTTPException(*refusal) from exc

    # Missing, inactive or of another branch: the answer does not say which.
    if (
        sqlstate == "FX409"
        and original.diag.message_primary == "customer_not_found"
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="الزبون غير موجود في فرعك أو معطّل.",
        ) from exc

    # P0001 is a business rule raised by the transfer functions, e.g. low balance.
    detail = "The transfer operation could not be completed"
    if sqlstate == "P0001":
        detail = original.diag.message_primary
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=detail,
    ) from exc


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=TransferCreateResponse,
)
def create_transfer(
    payload: TransferCreate,
    idempotency_key: UUID | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    key = resolve_idempotency_key(idempotency_key, payload.idempotency_key)

    try:
        result = service.create_transfer(
            db=db,
            data=payload,
            current_user_id=current_user.user_id,
            current_branch_id=current_user.branch_id,
            receiving_branch_id=payload.receiving_branch_id,
            idempotency_key=key,
        )
        # A replay returns the original result and status; only the flag differs.
        return TransferCreateResponse(
            **result,
            transfer=service.get_transfer_view(
                db, result["transaction_id"], current_user.user_id
            ),
        )
    except service.BranchUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (service.IdempotencyConflict, service.TransferAlreadyProcessed) as exc:
        raise idempotency_conflict(exc) from exc
    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.get("", response_model=list[TransferView])
def list_transfers(
    search: str | None = Query(default=None, max_length=100),
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    # The one that a notification is about.
    transaction_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_any_permission("issue_transfers", "payout_transfers")
    ),
):
    return service.list_branch_transfers(
        db,
        current_user.branch_id,
        current_user.user_id,
        search=search,
        created_from=created_from,
        created_to=created_to,
        transaction_id=transaction_id,
        limit=limit,
    )


@router.get("/today", response_model=TransfersToday)
def count_transfers_of_today(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Issued since midnight in Hebron, whatever the session: by the whole branch for its
    manager, else by the signed-in user."""
    return {"issued": service.count_issued_today(db, current_user)}


@router.get("/currencies", response_model=list[TransferCurrency])
def list_transfer_currencies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    return service.list_transfer_currencies(db, current_user.user_id)


@router.put("/fees", response_model=list[TransferCurrency])
def set_transfer_fee(
    payload: TransferFeeRule,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The fee of the own branch for one currency; GET /transfers/currencies shows it."""
    try:
        return service.set_transfer_fee(db, actor=current_user, **payload.model_dump())
    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.get("/approvals", response_model=list[TransferApprovalView])
def list_transfer_approvals(
    status: TransferApprovalStatus | None = None,
    before_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    """Large transfers: the branch's for a manager, for an employee the own ones."""
    return service.list_transfer_approvals(
        db, actor=current_user, status=status, before_id=before_id, limit=limit
    )


@router.post("/{transaction_id}/decision", response_model=TransferApprovalView)
def decide_transfer(
    payload: TransferDecision,
    transaction_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """An approval also collects the transfer: the amount and the fee go into the cashbox
    of the employee who issued it."""
    try:
        return service.decide_transfer(
            db,
            actor=current_user,
            transaction_id=transaction_id,
            approve=payload.decision == "approve",
            reason=payload.reason,
        )
    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.post("/{transaction_id}/cancellation", response_model=TransferView)
def cancel_transfer(
    payload: CancelRequest,
    transaction_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    """Of a transfer that was not paid out: by whoever issued it, or, also once its money was
    collected, by a manager. What was collected leaves the cashbox again."""
    try:
        return service.cancel_transfer(
            db,
            actor_id=current_user.user_id,
            transaction_id=transaction_id,
            reason=payload.reason,
        )
    except DBAPIError as exc:
        refusal = business_error(exc, forbidden="لا تملك صلاحية إلغاء الحوالات.")
        raise refusal or exc from exc


@router.get("/reference/{reference}", response_model=TransferView)
def get_transfer_by_reference(
    reference: str,
    db: Session = Depends(get_db),
    # Payout staff also need the number: a code may be lost or unreadable.
    current_user: User = Depends(
        require_any_permission("issue_transfers", "payout_transfers")
    ),
):
    try:
        transaction_id = service.find_transfer_by_reference(
            db, reference, current_user.user_id
        )
    except SQLAlchemyError as exc:
        handle_database_error(exc)

    if transaction_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transfer not found",
        )

    return service.get_transfer_view(db, transaction_id, current_user.user_id)


@router.post("/qr/lookup", response_model=TransferView)
def get_transfer_by_qr(
    qr_token: str = Body(embed=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    try:
        transaction_id = service.find_transfer_by_qr(
            db, qr_token, current_user.user_id
        )
    except SQLAlchemyError as exc:
        handle_database_error(exc)

    if transaction_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transfer not found",
        )

    return service.get_transfer_view(db, transaction_id, current_user.user_id)


@router.post(
    "/{transaction_id}/collect",
    response_model=TransferOperationResponse,
)
def collect_transfer(
    transaction_id: int,
    payload: TransferCollectCreate,
    idempotency_key: UUID | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    key = resolve_idempotency_key(idempotency_key, payload.idempotency_key)

    try:
        journal_entry_id = service.collect_transfer(
            db=db,
            transaction_id=transaction_id,
            cashbox_id=payload.cashbox_id,
            current_user_id=current_user.user_id,
            idempotency_key=key,
        )

        return TransferOperationResponse(
            transaction_id=transaction_id,
            journal_entry_id=journal_entry_id,
            message="Transfer collected successfully",
            transfer=service.get_transfer_view(
                db, transaction_id, current_user.user_id
            ),
        )

    except (service.IdempotencyConflict, service.TransferAlreadyProcessed) as exc:
        raise idempotency_conflict(exc) from exc
    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.post(
    "/{transaction_id}/payout",
    response_model=TransferOperationResponse,
)
def payout_transfer(
    transaction_id: int,
    payload: TransferPayoutCreate,
    idempotency_key: UUID | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    key = resolve_idempotency_key(idempotency_key, payload.idempotency_key)

    try:
        journal_entry_id = service.payout_transfer(
            db=db,
            transaction_id=transaction_id,
            cashbox_id=payload.cashbox_id,
            current_user_id=current_user.user_id,
            idempotency_key=key,
        )

        return TransferOperationResponse(
            transaction_id=transaction_id,
            journal_entry_id=journal_entry_id,
            message="Transfer paid successfully",
            transfer=service.get_transfer_view(
                db, transaction_id, current_user.user_id
            ),
        )

    except (service.IdempotencyConflict, service.TransferAlreadyProcessed) as exc:
        raise idempotency_conflict(exc) from exc
    except SQLAlchemyError as exc:
        refusal = paying_branch_without_rate(exc) or payout_branch_refusal(exc)
        if refusal is not None:
            raise refusal from exc
        handle_database_error(exc)
