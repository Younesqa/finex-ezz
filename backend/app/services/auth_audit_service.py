import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.auth_audit_event import AuthAuditEvent


LOGIN_FAILURE_WINDOW = timedelta(minutes=15)
LOGIN_FAILURES_PER_USERNAME = 5
LOGIN_FAILURES_PER_IP = 20
RESET_REQUEST_WINDOW = timedelta(hours=1)
RESET_REQUESTS_PER_USERNAME = 3
RESET_REQUESTS_PER_IP = 10


def hash_username(username: str) -> str:
    normalized = username.strip().casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def lock_rate_limit_keys(
    db: Session,
    username_hash: str,
    ip_address: str | None,
) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return

    keys = [f"username:{username_hash}"]
    if ip_address:
        keys.append(f"ip:{ip_address}")

    for key in sorted(keys):
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        lock_id = int.from_bytes(digest[:8], byteorder="big", signed=True)
        db.execute(
            text("SELECT pg_advisory_xact_lock(:lock_id)"),
            {"lock_id": lock_id},
        )


def is_rate_limited(
    db: Session,
    *,
    event_type: str,
    window: timedelta,
    username_hash: str,
    ip_address: str | None,
    username_limit: int,
    ip_limit: int,
    now: datetime | None = None,
) -> bool:
    cutoff = (now or datetime.now(timezone.utc)) - window
    base_filters = [
        AuthAuditEvent.event_type == event_type,
        AuthAuditEvent.created_at >= cutoff,
    ]

    username_count = db.scalar(
        select(func.count())
        .select_from(AuthAuditEvent)
        .where(
            *base_filters,
            AuthAuditEvent.username_hash == username_hash,
        )
    )
    if (username_count or 0) >= username_limit:
        return True

    if ip_address:
        ip_count = db.scalar(
            select(func.count())
            .select_from(AuthAuditEvent)
            .where(
                *base_filters,
                AuthAuditEvent.ip_address == ip_address,
            )
        )
        if (ip_count or 0) >= ip_limit:
            return True

    return False


def add_auth_audit_event(
    db: Session,
    *,
    event_type: str,
    username_hash: str | None = None,
    ip_address: str | None = None,
    actor_user_id: int | None = None,
    target_user_id: int | None = None,
    branch_id: int | None = None,
) -> None:
    db.add(
        AuthAuditEvent(
            event_type=event_type,
            username_hash=username_hash,
            ip_address=ip_address,
            actor_user_id=actor_user_id,
            target_user_id=target_user_id,
            branch_id=branch_id,
        )
    )
