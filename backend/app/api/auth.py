from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.dependencies import get_authenticated_user
from app.core.db_retry import run_with_deadlock_retry
from app.core.permissions import (
    require_manager,
    require_employee,
    user_permissions,
)
from app.core.tokens import (
    rotate_refresh_token,
    RefreshTokenReuseError,
)
from app.core.security import create_access_token
from app.services.token_service import logout_everywhere, revoke_refresh_token
from app.models.user import User
from app.models.auth_audit_event import AuthAuditEvent
from app.models.password_reset_request import PasswordResetRequest as PasswordResetRecord
from app.db.session import get_db
from app.schemas.refresh import RefreshRequest
from app.schemas.auth import LoginRequest
from app.schemas.password_reset import ForcedPasswordChange, PasswordResetSubmission
from app.services.auth_service import (
    authenticate_user,
    AuthenticationError,
    LoginRateLimitError,
)
from app.services.password_reset_service import (
    InvalidCurrentPassword,
    PasswordChangeNotRequired,
    PasswordChangeRateLimited,
    ResetRequestForbidden,
    ResetRequestNotFound,
    change_forced_password,
    complete_manager_password_reset,
    submit_password_reset_request,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login")
def login(
    credentials: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    try:
        return authenticate_user(
            db=db,
            username=credentials.username,
            password=credentials.password,
            remember_me=credentials.remember_me,
            ip_address=request.client.host if request.client else None,
        )

    except LoginRateLimitError:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-in attempts. Try again later.",
            headers={"Retry-After": "900"},
        )

    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.get("/me")
def get_me(
    current_user: User = Depends(get_authenticated_user),
):
    return {
        "user_id": current_user.user_id,
        "username": current_user.username,
        "role": current_user.role,
        "branch_id": current_user.branch_id,
        "can_manage_exchange_rates": current_user.can_manage_exchange_rates,
        "must_change_password": current_user.must_change_password,
        **user_permissions(current_user),
    }


@router.post("/password-reset-requests", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    payload: PasswordResetSubmission,
    request: Request,
    db: Session = Depends(get_db),
):
    submit_password_reset_request(
        db,
        username=payload.username,
        ip_address=request.client.host if request.client else None,
    )
    return {
        "message": (
            "If the account is active, a password reset request has been "
            "sent to its branch manager."
        )
    }


@router.get("/password-reset-requests")
def list_password_reset_requests(
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(PasswordResetRecord, User.username, User.full_name)
        .join(User, User.user_id == PasswordResetRecord.user_id)
        .where(
            PasswordResetRecord.branch_id == current_user.branch_id,
            PasswordResetRecord.status == "pending",
            PasswordResetRecord.expires_at > now,
            User.is_active.is_(True),
            User.role == "employee",
        )
        .order_by(PasswordResetRecord.created_at)
    ).all()
    return [
        {
            "request_id": reset_request.request_id,
            "username": username,
            "full_name": full_name,
            "branch_id": reset_request.branch_id,
            "created_at": reset_request.created_at,
            "expires_at": reset_request.expires_at,
        }
        for reset_request, username, full_name in rows
    ]


@router.post("/password-reset-requests/{request_id}/reset")
def reset_employee_password(
    request_id: int,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        temporary_password = complete_manager_password_reset(
            db,
            request_id=request_id,
            manager=current_user,
        )
    except ResetRequestNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Password reset request not found or no longer available",
        )
    except ResetRequestForbidden:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This employee belongs to another branch",
        )

    return {
        "temporary_password": temporary_password,
        "must_change_password": True,
    }


@router.post("/change-password")
def change_password(
    payload: ForcedPasswordChange,
    request: Request,
    current_user: User = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    try:
        change_forced_password(
            db,
            user_id=current_user.user_id,
            current_password=payload.current_password,
            new_password=payload.new_password,
            ip_address=request.client.host if request.client else None,
        )
    except PasswordChangeRateLimited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password change attempts. Try again later.",
            headers={"Retry-After": "900"},
        )
    except InvalidCurrentPassword:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    except PasswordChangeNotRequired:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No forced password change is pending",
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        )

    return {"message": "Password changed successfully"}


@router.get("/audit-log")
def get_auth_audit_log(
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    actor = aliased(User)
    target = aliased(User)
    rows = db.execute(
        select(
            AuthAuditEvent,
            actor.username,
            target.username,
        )
        .outerjoin(actor, actor.user_id == AuthAuditEvent.actor_user_id)
        .outerjoin(target, target.user_id == AuthAuditEvent.target_user_id)
        .where(
            or_(
                AuthAuditEvent.branch_id == current_user.branch_id,
                and_(
                    AuthAuditEvent.actor_user_id == current_user.user_id,
                    AuthAuditEvent.event_type.like("branch_%"),
                ),
            )
        )
        .order_by(AuthAuditEvent.created_at.desc(), AuthAuditEvent.event_id.desc())
        .limit(100)
    ).all()
    return [
        {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "actor_username": actor_username,
            "target_username": target_username,
            "branch_id": event.branch_id,
            "ip_address": event.ip_address,
            "created_at": event.created_at,
        }
        for event, actor_username, target_username in rows
    ]


@router.get("/test/manager")
def manager_test(
    current_user: User = Depends(require_manager),
):
    return {"message": "Manager access granted"}


@router.get("/test/employee")
def employee_test(
    current_user: User = Depends(require_employee),
):
    return {"message": "Employee access granted"}


@router.post("/refresh")
def refresh_access_token(
    credentials: RefreshRequest,
    db: Session = Depends(get_db),
):
    reuse_detected = object()

    try:
        def rotate_and_commit():
            try:
                user, new_refresh_token, session_id = rotate_refresh_token(
                    db=db,
                    raw_token=credentials.refresh_token,
                )
            except RefreshTokenReuseError:
                # Reuse detection mutates the session and its active tokens.
                # Commit inside the retry callback so a deadlock rolls back
                # and retries the complete detection and revocation operation.
                db.commit()
                return reuse_detected

            new_access_token = create_access_token(
                user_id=user.user_id,
                role=user.role,
                branch_id=user.branch_id,
                session_id=session_id,
            )

            db.commit()

            return {
                "access_token": new_access_token,
                "refresh_token": new_refresh_token,
                "token_type": "bearer",
            }

        result = run_with_deadlock_retry(db, rotate_and_commit)

    except ValueError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    except Exception:
        db.rollback()
        raise

    if result is reuse_detected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session revoked due to refresh token reuse",
        )

    return result


@router.post("/logout")
def logout(
    credentials: RefreshRequest,
    db: Session = Depends(get_db),
):
    try:
        def revoke_and_commit():
            revoke_refresh_token(
                db=db,
                raw_token=credentials.refresh_token,
            )

            db.commit()
            return {"message": "Logged out successfully"}

        return run_with_deadlock_retry(db, revoke_and_commit)

    except Exception:
        db.rollback()
        raise


@router.post("/logout-all")
def logout_all(
    request: Request,
    current_user: User = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    """End all sessions of the signed-in user, on every device. Nothing in the request
    can name another user."""
    # Read now: a retry after a deadlock starts with an empty session.
    user_id = current_user.user_id
    ip_address = request.client.host if request.client else None
    count = run_with_deadlock_retry(
        db, lambda: logout_everywhere(db, user_id, ip_address)
    )
    return {"message": "Logged out of all sessions", "revoked_sessions": count}
