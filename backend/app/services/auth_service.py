from sqlalchemy.orm import Session

from app.core.security import (
    verify_password,
    create_access_token,
)
from app.core.tokens import (
    create_auth_session,
    create_refresh_token,
)
from app.repositories.auth_repository import get_user_by_username


class AuthenticationError(Exception):
    pass


def authenticate_user(
    db: Session,
    username: str,
    password: str,
) -> dict:
    user = get_user_by_username(db, username)

    if user is None or not user.is_active:
        raise AuthenticationError("Invalid username or password")

    if not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid username or password")

    try:
        # Create a new session for this login.
        session = create_auth_session(
            db=db,
            user=user,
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
        },
    }
