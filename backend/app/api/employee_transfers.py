from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy.orm import Session

from app.core.permissions import require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.employee_transfer import (
    EmployeeTransferCreate,
    EmployeeTransferResponse,
    TransferRequestStatus,
)
from app.services import employee_transfer_service as service


router = APIRouter(prefix="/api/employee-transfers", tags=["Employee transfers"])


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except service.TransferRequestNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "الموظف أو طلب النقل غير موجود."
        ) from error
    except service.TransferRequestForbidden as error:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذه العملية."
        ) from error
    except service.TransferRequestConflict as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "", response_model=EmployeeTransferResponse, status_code=status.HTTP_201_CREATED
)
def request_transfer(
    payload: EmployeeTransferCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return service.request_transfer(
            db, actor=current_user, ip_address=_client_ip(request), **payload.model_dump()
        )


@router.get("", response_model=list[EmployeeTransferResponse])
def list_transfers(
    status: TransferRequestStatus | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    return service.list_transfers(
        db, actor=current_user, status=status, skip=skip, limit=limit
    )


@router.post("/{request_id}/approve", response_model=EmployeeTransferResponse)
def approve_transfer(
    request: Request,
    request_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return service.decide_transfer(
            db,
            actor=current_user,
            request_id=request_id,
            approve=True,
            ip_address=_client_ip(request),
        )


@router.post("/{request_id}/reject", response_model=EmployeeTransferResponse)
def reject_transfer(
    request: Request,
    request_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return service.decide_transfer(
            db,
            actor=current_user,
            request_id=request_id,
            approve=False,
            ip_address=_client_ip(request),
        )


@router.post("/{request_id}/cancel", response_model=EmployeeTransferResponse)
def cancel_transfer(
    request: Request,
    request_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return service.cancel_transfer(
            db,
            actor=current_user,
            request_id=request_id,
            ip_address=_client_ip(request),
        )
