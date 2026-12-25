from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.customers import extract_customer_document
from app.core.dependencies import get_current_user
from app.core.permissions import require_manager, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.customer import CustomerDocumentExtractionResponse
from app.schemas.user import (
    EmployeeDocumentExtractionRequest,
    HourlyWageUpdate,
    UserAuditEventResponse,
    UserBranchHistoryResponse,
    UserCreate,
    UserPermissionsUpdate,
    UserResponse,
    UserStatusUpdate,
    UserUpdate,
    UserWageHistoryResponse,
)
from app.services import employee_service as service
from app.services.employee_image_service import (
    InvalidEmployeeImage,
    employee_image_media_type,
    employee_image_path,
)


router = APIRouter(prefix="/api/users", tags=["Users"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _translate_user_error(error: Exception) -> None:
    if isinstance(error, service.UserNotFound):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        ) from error
    if isinstance(error, service.UserConflict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or identity number is already in use",
        ) from error
    if isinstance(error, service.UserBranchUnavailable):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Branch does not exist or is inactive",
        ) from error
    if isinstance(error, service.ManagerPermissionsFixed):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Manager privileges are granted by role",
        ) from error
    if isinstance(error, service.UserTransferNeedsApproval):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="لا يمكن تغيير الفرع مباشرة. أرسل طلب نقل ليوافق عليه مدير الفرع المستقبل.",
        ) from error
    if isinstance(error, service.UserWageForbidden):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a manager of the employee's branch can access wages",
        ) from error
    if isinstance(error, service.UserOperationForbidden):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This user management operation is not permitted",
        ) from error
    if isinstance(error, InvalidEmployeeImage):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    if isinstance(error, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    raise error


@router.get("", response_model=list[UserResponse])
def list_users(
    branch_id: int | None = Query(default=None, gt=0),
    search: str | None = Query(default=None, max_length=100),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.list_users(
            db,
            actor=current_user,
            branch_id=branch_id,
            search=search,
            skip=skip,
            limit=limit,
        )
    except service.UserOperationForbidden as error:
        _translate_user_error(error)


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.user_details(db, user_id, actor=current_user)
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)


@router.get("/{user_id}/id-image")
def get_user_id_image(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        target = service.get_user(db, user_id)
    except service.UserNotFound as error:
        raise HTTPException(status_code=404, detail="User not found") from error
    if target.user_id != current_user.user_id and (
        current_user.role != "manager" or current_user.branch_id != target.branch_id
    ):
        raise HTTPException(status_code=403, detail="Access to this image is denied")
    image_path = employee_image_path(target.id_image_key)
    if image_path is None:
        raise HTTPException(status_code=404, detail="Identity image not found")
    return FileResponse(
        image_path,
        media_type=employee_image_media_type(target.id_image_key),
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.post(
    "/extract-document",
    response_model=CustomerDocumentExtractionResponse,
    dependencies=[Depends(require_permission("manage_users"))],
)
def extract_employee_document(payload: EmployeeDocumentExtractionRequest):
    """Read an employee's ID with the customers' OCR service; nothing is saved."""
    return extract_customer_document(payload)


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.create_user(
            db,
            payload=payload,
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserConflict, service.UserBranchUnavailable,
            service.UserOperationForbidden, InvalidEmployeeImage) as error:
        _translate_user_error(error)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    payload: UserUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.update_user(
            db,
            user_id=user_id,
            changes=payload.model_dump(exclude_unset=True),
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserNotFound, service.UserConflict,
            service.UserOperationForbidden, InvalidEmployeeImage, ValueError) as error:
        _translate_user_error(error)


@router.patch("/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.set_user_status(
            db,
            user_id=user_id,
            is_active=payload.is_active,
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)


@router.patch("/{user_id}/permissions", response_model=UserResponse)
def update_user_permissions(
    user_id: int,
    payload: UserPermissionsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        return service.update_user_permissions(
            db,
            user_id=user_id,
            changes=payload.model_dump(exclude_unset=True),
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserNotFound, service.UserOperationForbidden,
            service.ManagerPermissionsFixed) as error:
        _translate_user_error(error)


@router.patch("/{user_id}/hourly-wage", response_model=UserResponse)
def update_hourly_wage(
    user_id: int,
    payload: HourlyWageUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        return service.update_user_hourly_wage(
            db,
            user_id=user_id,
            hourly_wage_ils=payload.hourly_wage_ils,
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)


@router.post("/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        temporary_password = service.reset_user_password(
            db,
            user_id=user_id,
            actor=current_user,
            ip_address=_client_ip(request),
        )
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)
    return {
        "temporary_password": temporary_password,
        "must_change_password": True,
    }


@router.get(
    "/{user_id}/branch-history",
    response_model=list[UserBranchHistoryResponse],
)
def get_user_branch_history(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.list_branch_history(db, user_id, actor=current_user)
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)


@router.get(
    "/{user_id}/wage-history",
    response_model=list[UserWageHistoryResponse],
)
def get_user_wage_history(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        return service.list_wage_history(db, user_id, actor=current_user)
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)


@router.get(
    "/{user_id}/audit-log",
    response_model=list[UserAuditEventResponse],
)
def get_user_audit_log(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_users")),
):
    try:
        return service.list_user_audit_events(db, user_id, actor=current_user)
    except (service.UserNotFound, service.UserOperationForbidden) as error:
        _translate_user_error(error)
