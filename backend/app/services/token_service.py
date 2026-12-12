
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.tokens import hash_refresh_token
from app.models.refresh_token import RefreshToken
from app.models.auth_session import AuthSession


def revoke_refresh_token(
    db: Session,
    raw_token: str,
) -> bool:
    token_hash = hash_refresh_token(raw_token)

    statement = (
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )

    stored_token = db.execute(statement).scalar_one_or_none()

    if stored_token is None:
        return False

    session = db.execute(
        select(AuthSession)
        .where(AuthSession.session_id == stored_token.session_id)
        .with_for_update()
    ).scalar_one_or_none()

    if session is None:
        return False

    if session.revoked_at is not None:
        return False

    now = datetime.now(timezone.utc)

    # Revoke the complete session.
    session.revoked_at = now

    # Revoke every active refresh token belonging to this session.
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.session_id == session.session_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    return True
