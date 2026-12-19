from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db_retry import run_with_deadlock_retry
from app.core.tokens import revoke_session
from app.models.auth_session import AuthSession
from app.models.refresh_token import RefreshToken
from app.models.user import User


def set_user_active(db: Session, user_id: int, is_active: bool) -> bool:
    """Set account activity; deactivation and session revocation are atomic.

    Returns False when the user does not exist. This service owns its commit so
    callers cannot persist the inactive flag without its session revocations.
    Re-activation never clears revoked_at or restores old refresh tokens.
    """
    def operation() -> bool:
        user = db.execute(
            select(User)
            .where(User.user_id == user_id)
            .with_for_update()
        ).scalar_one_or_none()

        if user is None:
            db.commit()
            return False

        user.is_active = is_active

        if not is_active:
            now = datetime.now(timezone.utc)
            sessions = db.execute(
                select(AuthSession)
                .where(AuthSession.user_id == user.user_id)
                .order_by(AuthSession.session_id)
                .with_for_update()
            ).scalars().all()

            for session in sessions:
                if session.revoked_at is None:
                    revoke_session(db, session, now)

            # Also clean up any active token left on an already-revoked
            # session by historical/inconsistent data.
            db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.user_id == user.user_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )

        db.commit()
        return True

    try:
        return run_with_deadlock_retry(db, operation)
    except Exception:
        db.rollback()
        raise
