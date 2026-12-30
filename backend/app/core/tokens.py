import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.models.auth_session import AuthSession

SESSION_MAX_AGE_DAYS = 30
SESSION_MAX_AGE_DAYS_WITHOUT_REMEMBER = 1
REFRESH_TOKEN_EXPIRE_DAYS = 30


def _as_utc(value: datetime) -> datetime:
    # PostgreSQL returns timezone-aware values; SQLite-based unit tests may
    # return naive values despite DateTime(timezone=True).
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _is_expired(expires_at: datetime, now: datetime) -> bool:
    return _as_utc(expires_at) <= now


class RefreshTokenReuseError(Exception):
    """Raised when a rotated refresh token is reused."""


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def revoke_session(
    db: Session,
    session: AuthSession,
    now: datetime,
) -> None:
    """Revoke a session whose row is already locked by the caller.

    All session-scoped mutations lock AuthSession before any RefreshToken row.
    Keeping this helper lock-free avoids introducing a reverse lock order.
    """
    session.revoked_at = now

    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.session_id == session.session_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def create_auth_session(
    db: Session,
    user: User,
    max_age_days: int = SESSION_MAX_AGE_DAYS,
) -> AuthSession:
    now = datetime.now(timezone.utc)

    session = AuthSession(
        user_id=user.user_id,
        created_at=now,
        last_activity_at=now,
        expires_at=now + timedelta(days=max_age_days),
    )

    db.add(session)
    db.flush()

    return session


def create_refresh_token(
    db: Session,
    user: User,
    session_id: int,
    replaced_token_id: int | None = None,
) -> str:
    now = datetime.now(timezone.utc)

    session = db.execute(
        select(AuthSession)
        .where(
            AuthSession.session_id == session_id,
            AuthSession.user_id == user.user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if session is None or session.revoked_at is not None or _is_expired(session.expires_at, now):
        raise ValueError("Invalid or expired session")

    token_expiry = min(
        now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        _as_utc(session.expires_at),
    )

    raw_token = generate_refresh_token()

    previous_token = None
    if replaced_token_id is not None:
        previous_token = db.execute(
            select(RefreshToken)
            .where(RefreshToken.token_id == replaced_token_id)
            .with_for_update()
        ).scalar_one_or_none()

        if (
            previous_token is None
            or previous_token.revoked_at is not None
            or previous_token.session_id != session.session_id
            or previous_token.user_id != user.user_id
        ):
            raise ValueError("Previous refresh token is invalid")

    refresh_token = RefreshToken(
        user_id=user.user_id,
        session_id=session.session_id,
        token_hash=hash_refresh_token(raw_token),
        expires_at=token_expiry,
    )

    db.add(refresh_token)
    db.flush()

    if previous_token is not None:
        previous_token.revoked_at = now
        previous_token.replaced_by_token_id = refresh_token.token_id

    return raw_token


def rotate_refresh_token(
    db: Session,
    raw_token: str,
) -> tuple[User, str, int]:
    token_hash = hash_refresh_token(raw_token)
    now = datetime.now(timezone.utc)

    # Discover the owning session without taking a token lock. Every writer
    # then locks the session first and token rows second, including logout and
    # reuse revocation. Re-read and verify the token after acquiring both locks.
    token_identity = db.execute(
        select(
            RefreshToken.token_id,
            RefreshToken.session_id,
            RefreshToken.user_id,
        ).where(RefreshToken.token_hash == token_hash)
    ).one_or_none()

    if token_identity is None:
        raise ValueError("Invalid or expired refresh token")

    # Whoever has the token is its user. The database lets nobody plant or reassign one.
    act_as(db, token_identity.user_id)

    session = db.execute(
        select(AuthSession)
        .where(AuthSession.session_id == token_identity.session_id)
        .with_for_update()
    ).scalar_one_or_none()

    stored_token = db.execute(
        select(RefreshToken)
        .where(
            RefreshToken.token_id == token_identity.token_id,
            RefreshToken.token_hash == token_hash,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if (
        stored_token is None
        or stored_token.session_id != token_identity.session_id
        or stored_token.user_id != token_identity.user_id
    ):
        raise ValueError("Invalid or expired refresh token")

    # Detect reuse of a token that was previously rotated.
    if stored_token.revoked_at is not None:
        if stored_token.replaced_by_token_id is not None:
            if session is not None:
                if session.revoked_at is None:
                    revoke_session(db, session, now)

                # The caller must COMMIT this security action.
                raise RefreshTokenReuseError(
                    "Previously rotated refresh token was reused"
                )

        raise ValueError("Invalid or expired refresh token")

    if _is_expired(stored_token.expires_at, now):
        raise ValueError("Invalid or expired refresh token")

    if (
        session is None
        or session.user_id != stored_token.user_id
        or session.revoked_at is not None
        or _is_expired(session.expires_at, now)
    ):
        raise ValueError("Invalid or expired session")

    user = db.get(User, stored_token.user_id)

    if user is None or not user.is_active:
        raise ValueError("User is inactive or unavailable")

    session.last_activity_at = now

    new_raw_token = create_refresh_token(
        db=db,
        user=user,
        session_id=session.session_id,
        replaced_token_id=stored_token.token_id,
    )

    return user, new_raw_token, session.session_id
