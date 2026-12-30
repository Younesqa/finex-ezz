import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db_actor import API_ITSELF, act_as
from app.core.security import hash_password, verify_password
from app.core.tokens import revoke_session
from app.models.auth_session import AuthSession
from app.models.password_reset_request import PasswordResetRequest
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.repositories.auth_repository import (
    get_user_by_username,
    is_active_manager,
    lock_users,
)
from app.services.auth_audit_service import (
    RESET_REQUESTS_PER_IP,
    RESET_REQUESTS_PER_USERNAME,
    RESET_REQUEST_WINDOW,
    add_auth_audit_event,
    hash_username,
    is_rate_limited,
    lock_rate_limit_keys,
)
from app.services.token_service import revoke_user_sessions


RESET_REQUEST_MAX_AGE = timedelta(days=7)
PASSWORD_CHANGE_FAILURES_PER_USERNAME = 5
PASSWORD_CHANGE_FAILURES_PER_IP = 20
PASSWORD_CHANGE_FAILURE_WINDOW = timedelta(minutes=15)


class ResetRequestForbidden(Exception):
    """The request or its employee belongs to another branch."""


class ResetRequestNotFound(Exception):
    pass


class PasswordChangeNotRequired(Exception):
    pass


class InvalidCurrentPassword(Exception):
    pass


class PasswordChangeRateLimited(Exception):
    pass


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def submit_password_reset_request(
    db: Session,
    *,
    username: str,
    ip_address: str | None,
) -> None:
    username = username.strip()
    username_hash = hash_username(username)
    now = datetime.now(timezone.utc)
    act_as(db, API_ITSELF)
    lock_rate_limit_keys(db, username_hash, ip_address)

    try:
        if is_rate_limited(
            db,
            event_type="password_reset_requested",
            window=RESET_REQUEST_WINDOW,
            username_hash=username_hash,
            ip_address=ip_address,
            username_limit=RESET_REQUESTS_PER_USERNAME,
            ip_limit=RESET_REQUESTS_PER_IP,
            now=now,
        ):
            add_auth_audit_event(
                db,
                event_type="password_reset_request_throttled",
                username_hash=username_hash,
                ip_address=ip_address,
            )
            db.commit()
            return

        user = get_user_by_username(db, username, for_update=True)
        eligible_user = (
            user
            if user is not None and user.is_active and user.role == "employee"
            else None
        )

        if eligible_user is not None:
            pending_request = db.execute(
                select(PasswordResetRequest)
                .where(
                    PasswordResetRequest.user_id == eligible_user.user_id,
                    PasswordResetRequest.status == "pending",
                )
                .with_for_update()
            ).scalar_one_or_none()

            if pending_request is not None and _as_utc(
                pending_request.expires_at
            ) <= now:
                pending_request.status = "expired"
                pending_request = None

            if pending_request is None:
                db.add(
                    PasswordResetRequest(
                        user_id=eligible_user.user_id,
                        branch_id=eligible_user.branch_id,
                        status="pending",
                        created_at=now,
                        expires_at=now + RESET_REQUEST_MAX_AGE,
                    )
                )

        add_auth_audit_event(
            db,
            event_type="password_reset_requested",
            username_hash=username_hash,
            ip_address=ip_address,
            target_user_id=eligible_user.user_id if eligible_user else None,
            branch_id=eligible_user.branch_id if eligible_user else None,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def complete_manager_password_reset(
    db: Session,
    *,
    request_id: int,
    manager: User,
) -> str:
    now = datetime.now(timezone.utc)
    act_as(db, manager.user_id)
    request_stub = db.get(PasswordResetRequest, request_id)
    if request_stub is None or request_stub.branch_id != manager.branch_id:
        add_auth_audit_event(
            db,
            event_type="password_reset_denied",
            actor_user_id=manager.user_id,
            branch_id=manager.branch_id,
        )
        db.commit()
        raise ResetRequestNotFound if request_stub is None else ResetRequestForbidden

    try:
        # The manager may have been moved, demoted or deactivated since the sign-in check.
        users = lock_users(db, request_stub.user_id, manager.user_id)
        user = users.get(request_stub.user_id)
        manager = users.get(manager.user_id) or manager
        reset_request = db.execute(
            select(PasswordResetRequest)
            .where(PasswordResetRequest.request_id == request_id)
            .with_for_update()
        ).scalar_one_or_none()

        if (
            user is None
            or not is_active_manager(manager)
            or reset_request is None
            or reset_request.status != "pending"
            or reset_request.branch_id != manager.branch_id
            or user.branch_id != manager.branch_id
            or user.role != "employee"
            or not user.is_active
        ):
            add_auth_audit_event(
                db,
                event_type="password_reset_denied",
                actor_user_id=manager.user_id,
                target_user_id=user.user_id if user else None,
                branch_id=manager.branch_id,
            )
            foreign = user is not None and user.branch_id != manager.branch_id
            db.commit()
            raise ResetRequestForbidden if foreign else ResetRequestNotFound

        if _as_utc(reset_request.expires_at) <= now:
            reset_request.status = "expired"
            add_auth_audit_event(
                db,
                event_type="password_reset_expired",
                actor_user_id=manager.user_id,
                target_user_id=user.user_id,
                branch_id=manager.branch_id,
            )
            db.commit()
            raise ResetRequestNotFound

        temporary_password = secrets.token_urlsafe(24)
        previous_must_change = user.must_change_password
        user.password_hash = hash_password(temporary_password)
        user.must_change_password = True
        revoke_user_sessions(db, user.user_id)

        reset_request.status = "completed"
        reset_request.resolved_at = now
        reset_request.resolved_by_user_id = manager.user_id
        add_auth_audit_event(
            db,
            event_type="password_reset_completed",
            actor_user_id=manager.user_id,
            target_user_id=user.user_id,
            branch_id=user.branch_id,
        )
        db.add(
            UserAuditEvent(
                event_type="user_password_reset",
                actor_user_id=manager.user_id,
                target_user_id=user.user_id,
                branch_id=user.branch_id,
                changes={
                    "method": "employee_request",
                    "must_change_password": {
                        "old": previous_must_change,
                        "new": True,
                    },
                },
            )
        )
        db.commit()
        return temporary_password
    except (ResetRequestForbidden, ResetRequestNotFound):
        raise
    except Exception:
        db.rollback()
        raise


def change_forced_password(
    db: Session,
    *,
    user_id: int,
    current_password: str,
    new_password: str,
    ip_address: str | None,
) -> None:
    now = datetime.now(timezone.utc)
    try:
        user_snapshot = db.get(User, user_id)
        if user_snapshot is None or not user_snapshot.is_active:
            raise PasswordChangeNotRequired

        username_hash = hash_username(user_snapshot.username)
        act_as(db, user_id)
        lock_rate_limit_keys(db, username_hash, ip_address)
        user = db.execute(
            select(User).where(User.user_id == user_id).with_for_update()
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise PasswordChangeNotRequired

        if is_rate_limited(
            db,
            event_type="password_change_failed",
            window=PASSWORD_CHANGE_FAILURE_WINDOW,
            username_hash=username_hash,
            ip_address=ip_address,
            username_limit=PASSWORD_CHANGE_FAILURES_PER_USERNAME,
            ip_limit=PASSWORD_CHANGE_FAILURES_PER_IP,
            now=now,
        ):
            add_auth_audit_event(
                db,
                event_type="password_change_rate_limited",
                actor_user_id=user.user_id,
                target_user_id=user.user_id,
                branch_id=user.branch_id,
                ip_address=ip_address,
            )
            db.commit()
            raise PasswordChangeRateLimited

        if not user.must_change_password:
            raise PasswordChangeNotRequired

        if not verify_password(current_password, user.password_hash):
            add_auth_audit_event(
                db,
                event_type="password_change_failed",
                actor_user_id=user.user_id,
                target_user_id=user.user_id,
                branch_id=user.branch_id,
                ip_address=ip_address,
            )
            db.commit()
            raise InvalidCurrentPassword

        if current_password == new_password:
            raise ValueError("New password must differ from the temporary password")

        user.password_hash = hash_password(new_password)
        user.must_change_password = False
        add_auth_audit_event(
            db,
            event_type="password_change_completed",
            actor_user_id=user.user_id,
            target_user_id=user.user_id,
            branch_id=user.branch_id,
            ip_address=ip_address,
        )
        db.commit()
    except (
        InvalidCurrentPassword,
        PasswordChangeNotRequired,
        PasswordChangeRateLimited,
        ValueError,
    ):
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
