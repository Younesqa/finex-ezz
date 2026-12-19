from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.attendance import (
    AttendanceApproval,
    AttendanceCheckIn,
    AttendanceQrCodeRequest,
    AttendanceQrCodeResponse,
    AttendanceResponse,
)
from app.services import attendance_service as service


router = APIRouter(prefix="/api/attendance", tags=["Attendance"])


def _translate_error(error: Exception) -> None:
    if isinstance(error, service.AttendanceNotFound):
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if isinstance(error, service.AttendanceBranchUnavailable):
        raise HTTPException(status_code=409, detail="Employee branch is inactive")
    if isinstance(error, service.AttendanceConflict):
        raise HTTPException(status_code=409, detail=str(error))
    raise error


@router.post("/check-in", response_model=AttendanceResponse, status_code=201)
def check_in(
    payload: AttendanceCheckIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return service.check_in(
            db,
            user_id=current_user.user_id,
            qr_payload=payload.qr_payload,
        )
    except (
        service.AttendanceConflict,
        service.AttendanceBranchUnavailable,
    ) as error:
        _translate_error(error)


@router.post("/qr-code", response_model=AttendanceQrCodeResponse)
def create_attendance_qr_code(
    payload: AttendanceQrCodeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        return service.create_qr_code(
            db,
            branch_id=payload.branch_id,
            actor=current_user,
        )
    except (
        service.AttendanceConflict,
        service.AttendanceBranchUnavailable,
    ) as error:
        _translate_error(error)


@router.post("/check-out", response_model=AttendanceResponse)
def check_out(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return service.check_out(db, current_user.user_id)
    except service.AttendanceConflict as error:
        _translate_error(error)


@router.get("/me", response_model=list[AttendanceResponse])
def my_attendance(
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="Invalid attendance date range")
    return service.list_attendance(
        db,
        from_date=from_date,
        to_date=to_date,
        user_id=current_user.user_id,
    )


@router.get("", response_model=list[AttendanceResponse])
def list_attendance(
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    branch_id: int | None = Query(default=None, gt=0),
    user_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="Invalid attendance date range")
    return service.list_attendance(
        db,
        from_date=from_date,
        to_date=to_date,
        branch_id=branch_id,
        user_id=user_id,
    )


@router.patch("/{attendance_id}/approval", response_model=AttendanceResponse)
def approve_attendance(
    attendance_id: int,
    payload: AttendanceApproval,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    try:
        return service.approve(
            db,
            attendance_id=attendance_id,
            approved_hours=payload.approved_hours,
            actor=current_user,
            ip_address=request.client.host if request.client else None,
        )
    except (
        service.AttendanceNotFound,
        service.AttendanceConflict,
    ) as error:
        _translate_error(error)
