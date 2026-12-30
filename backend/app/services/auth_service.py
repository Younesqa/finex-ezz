from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.security import (
    verify_password,
    create_access_token,
    hash_password,
)
from app.core.db_actor import API_ITSELF, act_as
from app.core.permissions import user_permissions
from app.core.tokens import (
    SESSION_MAX_AGE_DAYS,
    SESSION_MAX_AGE_DAYS_WITHOUT_REMEMBER,
    create_auth_session,
    create_refresh_token,
)
from app.repositories.auth_repository import get_user_by_username
from app.services.auth_audit_service import (
    LOGIN_FAILURES_PER_IP,
    LOGIN_FAILURES_PER_USERNAME,
    LOGIN_FAILURE_WINDOW,
    add_auth_audit_event,
    hash_username,
    is_rate_limited,
    lock_rate_limit_keys,
)


class AuthenticationError(Exception):
    pass


class LoginRateLimitError(Exception):
    pass


_DUMMY_PASSWORD_HASH = hash_password("not-a-real-finex-account-password")


def authenticate_user(
    db: Session,
    username: str,
    password: str,
    remember_me: bool = False,
    ip_address: str | None = None,
) -> dict:
    username = username.strip()
    username_hash = hash_username(username)
    now = datetime.now(timezone.utc)
    act_as(db, API_ITSELF)
    lock_rate_limit_keys(db, username_hash, ip_address)

    if is_rate_limited(
        db,
        event_type="login_failed",
        window=LOGIN_FAILURE_WINDOW,
        username_hash=username_hash,
        ip_address=ip_address,
        username_limit=LOGIN_FAILURES_PER_USERNAME,
        ip_limit=LOGIN_FAILURES_PER_IP,
        now=now,
    ):
        limited_user = get_user_by_username(db, username)
        add_auth_audit_event(
            db,
            event_type="login_rate_limited",
            username_hash=username_hash,
            ip_address=ip_address,
            target_user_id=limited_user.user_id if limited_user else None,
            branch_id=limited_user.branch_id if limited_user else None,
        )
        db.commit()
        raise LoginRateLimitError("Too many failed sign-in attempts")

    # Serialize login against account deactivation. Deactivation locks the
    # user row before revoking that user's sessions.
    user = get_user_by_username(db, username, for_update=True)
    password_is_valid = verify_password(
        password,
        user.password_hash if user is not None else _DUMMY_PASSWORD_HASH,
    )

    if user is None or not user.is_active or not password_is_valid:
        add_auth_audit_event(
            db,
            event_type="login_failed",
            username_hash=username_hash,
            ip_address=ip_address,
            target_user_id=user.user_id if user is not None else None,
            branch_id=user.branch_id if user is not None else None,
        )
        db.commit()
        raise AuthenticationError("Invalid username or password")

    try:
        # The password is right: only now may this transaction act for the user.
        act_as(db, user.user_id)

        # Create a new session for this login.
        session = create_auth_session(
            db=db,
            user=user,
            max_age_days=(
                SESSION_MAX_AGE_DAYS
                if remember_me
                else SESSION_MAX_AGE_DAYS_WITHOUT_REMEMBER
            ),
        )

        access_token = create_access_token(
            user_id=user.user_id,
            role=user.role,
            branch_id=user.branch_id,
            session_id=session.session_id,
        )

        refresh_token = create_refresh_token(
            db=db,
            user=user,
            session_id=session.session_id,
        )

        add_auth_audit_event(
            db,
            event_type="login_succeeded",
            username_hash=username_hash,
            ip_address=ip_address,
            target_user_id=user.user_id,
            branch_id=user.branch_id,
        )
        db.commit()

    except Exception:
        db.rollback()
        raise

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": {
            "user_id": user.user_id,
            "full_name": user.full_name,
            "username": user.username,
            "role": user.role,
            "branch_id": user.branch_id,
            "can_manage_exchange_rates": user.can_manage_exchange_rates,
            "must_change_password": user.must_change_password,
            **user_permissions(user),
        },
    }
