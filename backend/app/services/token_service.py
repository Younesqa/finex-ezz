
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.tokens import hash_refresh_token, revoke_session
from app.models.auth_session import AuthSession
from app.models.refresh_token import RefreshToken
from app.repositories.auth_repository import lock_users
from app.services.auth_audit_service import add_auth_audit_event


def revoke_refresh_token(
    db: Session,
    raw_token: str,
) -> bool:
    token_hash = hash_refresh_token(raw_token)

    token_identity = db.execute(
        select(
            RefreshToken.token_id,
            RefreshToken.session_id,
            RefreshToken.user_id,
        ).where(RefreshToken.token_hash == token_hash)
    ).one_or_none()

    if token_identity is None:
        return False

    act_as(db, token_identity.user_id)

    session = db.execute(
        select(AuthSession)
        .where(AuthSession.session_id == token_identity.session_id)
        .with_for_update()
    ).scalar_one_or_none()

    if session is None:
        return False

    # Match rotate_refresh_token's lock order: session, then token rows.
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
        or session.user_id != stored_token.user_id
    ):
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


def revoke_user_sessions(
    db: Session,
    user_id: int,
) -> int:
    """Revoke every session and active refresh token for a user.

    The transaction must act for that user, or for someone who has disabled the account
    or reset its password in it. The database checks this, so that change goes first.
    Returns how many sessions were still active.
    """
    db.flush()
    now = datetime.now(timezone.utc)
    sessions = db.execute(
        select(AuthSession)
        .where(AuthSession.user_id == user_id)
        .order_by(AuthSession.session_id)
        .with_for_update()
    ).scalars().all()

    active = [session for session in sessions if session.revoked_at is None]
    for session in active:
        revoke_session(db, session, now)

    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    return len(active)


def logout_everywhere(db: Session, user_id: int, ip_address: str | None) -> int:
    """End every session of the signed-in user, also the current one, and commit.

    A refresh locks its session, so it either comes first and its new token is revoked
    here, or it finds the session revoked. A sign-in locks the user and waits.
    """
    act_as(db, user_id)
    user = lock_users(db, user_id)[user_id]
    count = revoke_user_sessions(db, user_id)
    add_auth_audit_event(
        db,
        event_type="logout_all",
        actor_user_id=user_id,
        target_user_id=user_id,
        branch_id=user.branch_id,
        ip_address=ip_address,
    )
    db.commit()
    return count
