from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_employee, require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.attendance import (
    AttendanceApproval,
    AttendanceCorrection,
    AttendanceQrCode,
    AttendanceResponse,
    AttendanceScan,
    AttendanceScanResponse,
    AttendanceStatus,
    AttendanceStatusResponse,
    ClosingTime,
    DisplayDeviceCreate,
    DisplayDeviceCreated,
    DisplayDeviceResponse,
)
from app.services import attendance_qr_service as qr_service
from app.services import attendance_service as service


router = APIRouter(prefix="/api/attendance", tags=["Attendance"])


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except service.AttendanceConflict as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except service.AttendanceForbidden as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error
    except service.AttendanceNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Attendance record not found"
        ) from error
    except qr_service.DisplayDeviceForbidden as error:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذه العملية."
        ) from error
    except qr_service.DisplayDeviceNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Display device not found"
        ) from error
    except DBAPIError as error:
        # The service checks every rule first. The database refuses only what changed
        # in between, e.g. a manager moved to another branch or a reused request id.
        # 40P01 is a deadlock with a transaction outside this service: nothing was saved.
        sqlstate = getattr(error.orig, "sqlstate", None)
        if sqlstate == "42501":
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذه العملية."
            ) from error
        if sqlstate in ("FX409", "23505", "40P01"):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "تغيّرت بيانات الحضور أثناء العملية. حدّث البيانات وحاول مجدداً.",
            ) from error
        raise


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _page(
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=200),
) -> dict:
    """Dates are days in Asia/Hebron."""
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="Invalid attendance date range")
    return {"from_date": from_date, "to_date": to_date, "skip": skip, "limit": limit}


@router.get("/qr", response_model=AttendanceQrCode)
def current_qr_code(
    response: Response,
    display_token: str | None = Header(
        default=None, alias="X-Display-Token", max_length=128
    ),
    db: Session = Depends(get_db),
):
    """The central code, for registered branch screens only."""
    if not display_token or not qr_service.is_active_display(db, display_token):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Invalid or revoked display credential"
        )
    response.headers["Cache-Control"] = "no-store"
    return qr_service.current_code(service.server_now())


@router.post(
    "/display-devices",
    response_model=DisplayDeviceCreated,
    status_code=status.HTTP_201_CREATED,
)
def register_display_device(
    payload: DisplayDeviceCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Register a screen in the manager's branch. The token is returned only here."""
    with _http_errors():
        device, token = qr_service.register_display(
            db,
            actor=current_user,
            device_name=payload.device_name,
            ip_address=_client_ip(request),
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        **DisplayDeviceResponse.model_validate(device).model_dump(),
        "display_token": token,
    }


@router.get("/display-devices", response_model=list[DisplayDeviceResponse])
def list_display_devices(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    return qr_service.list_displays(db, actor=current_user)


@router.post(
    "/display-devices/{device_id}/revoke", response_model=DisplayDeviceResponse
)
def revoke_display_device(
    request: Request,
    device_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return qr_service.revoke_display(
            db,
            actor=current_user,
            device_id=device_id,
            ip_address=_client_ip(request),
        )


@router.post("/scan", response_model=AttendanceScanResponse)
def scan(
    payload: AttendanceScan,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_employee),
):
    """Check in, or out of the open session. The server decides which."""
    with _http_errors():
        return service.scan(
            db,
            user_id=current_user.user_id,
            qr_payload=payload.qr_payload,
            client_request_id=payload.client_request_id,
        )


@router.get("/status", response_model=AttendanceStatusResponse)
def my_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_employee),
):
    return service.current_status(db, user_id=current_user.user_id)


@router.get("/me", response_model=list[AttendanceResponse])
def my_attendance(
    page: dict = Depends(_page),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.list_own(db, user_id=current_user.user_id, **page)


@router.get("", response_model=list[AttendanceResponse])
def list_attendance(
    page: dict = Depends(_page),
    branch_id: int | None = Query(default=None, gt=0),
    user_id: int | None = Query(default=None, gt=0),
    attendance_status: AttendanceStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Attendance in the manager's own branch."""
    with _http_errors():
        return service.list_branch(
            db,
            actor=current_user,
            branch_id=branch_id,
            user_id=user_id,
            status=attendance_status,
            **page,
        )


@router.get("/closing-time", response_model=ClosingTime)
def get_closing_time(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    return {"closes_at": service.closing_time(db, current_user.branch_id)}


@router.put("/closing-time", response_model=ClosingTime)
def set_closing_time(
    payload: ClosingTime,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Of the manager's own branch. Open sessions end at it by themselves."""
    with _http_errors():
        return {
            "closes_at": service.set_closing_time(
                db, actor=current_user, closes_at=payload.closes_at
            )
        }


@router.patch("/{attendance_id}/approval", response_model=AttendanceResponse)
def approve_attendance(
    payload: AttendanceApproval,
    request: Request,
    attendance_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Approve the hours of a closed session, or change approved ones with a reason."""
    with _http_errors():
        return service.approve(
            db,
            attendance_id=attendance_id,
            approved_hours=payload.approved_hours,
            reason=payload.reason,
            expected_approved_at=payload.expected_approved_at,
            actor=current_user,
            ip_address=_client_ip(request),
        )


@router.patch("/{attendance_id}/correction", response_model=AttendanceResponse)
def correct_attendance(
    payload: AttendanceCorrection,
    request: Request,
    attendance_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Correct the times of a closed session, or close one under review, before approval."""
    with _http_errors():
        return service.correct_times(
            db,
            attendance_id=attendance_id,
            checked_in_at=payload.checked_in_at,
            checked_out_at=payload.checked_out_at,
            reason=payload.reason,
            actor=current_user,
            ip_address=_client_ip(request),
        )
