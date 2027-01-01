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
from app.schemas.vault import (
    VaultRequestCreate,
    VaultRequestDecision,
    VaultRequestStatus,
    VaultRequestView,
    VaultStatement,
    VaultView,
)
from app.services import vault_service as service
from app.services.transfer_service import IdempotencyConflict

# Owner capital comes into the vault with POST /cashboxes/deposits/owner-capital.
router = APIRouter(prefix="/cashboxes/vault", tags=["Vault"])

RequestId = Path(gt=0, le=2**31 - 1)


@router.get("", response_model=VaultView)
def get_vault(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_cashboxes")),
):
    """What the vault of the own branch holds in each currency."""
    return service.get_vault(db, actor_id=current_user.user_id)


@router.get("/statement", response_model=VaultStatement)
def get_vault_statement(
    currency_code: Literal["USD", "ILS", "JOD", "EUR"] | None = None,
    created_from: AwareDatetime | None = None,
    created_to: AwareDatetime | None = None,
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_cashboxes")),
):
    return service.get_statement(
        db, actor_id=current_user.user_id, currency_code=currency_code,
        created_from=created_from, created_to=created_to, skip=skip, limit=limit,
    )


@router.get("/requests", response_model=list[VaultRequestView])
def list_vault_requests(
    status: VaultRequestStatus | None = None,
    before_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Of the branch for a manager, for an employee the own ones."""
    return service.list_requests(
        db, actor_id=current_user.user_id, status=status, before_id=before_id, limit=limit
    )


@router.post("/requests", response_model=VaultRequestView,
             status_code=status.HTTP_201_CREATED)
def request_vault_movement(
    payload: VaultRequestCreate,
    response: Response,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Between the vault and the own cashbox. A manager's is posted at once, an employee's
    waits for a manager."""
    try:
        request, repeated = service.request_movement(
            db, actor_id=current_user.user_id, idempotency_key=idempotency_key,
            **payload.model_dump(),
        )
    except IdempotencyConflict as error:
        raise idempotency_conflict(error) from error
    if repeated:
        response.status_code = status.HTTP_200_OK
    return request


@router.post("/requests/{request_id}/decision", response_model=VaultRequestView)
def decide_vault_request(
    payload: VaultRequestDecision,
    request_id: int = RequestId,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The approval moves the cash."""
    return service.decide_request(
        db, actor_id=current_user.user_id, request_id=request_id,
        approve=payload.decision == "approve", reason=payload.reason,
    )


@router.post("/requests/{request_id}/cancel", response_model=VaultRequestView)
def cancel_vault_request(
    request_id: int = RequestId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Only the own one, and only while it waits."""
    return service.cancel_request(
        db, actor_id=current_user.user_id, request_id=request_id
    )
