"""The central attendance QR code and the branch screens that show it.

Every screen shows the same code. It is derived from the server's clock, so nothing is
stored, and it names no branch or employee. It changes every 5 seconds
and is accepted for the 5 seconds after that, too: a scan needs time to reach the server.
"""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db_actor import act_as
from app.models.attendance_display_device import AttendanceDisplayDevice
from app.models.branch import Branch
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.repositories.auth_repository import is_active_manager, lock_users


QR_PERIOD_SECONDS = 5
_PAYLOAD = re.compile(r"finex-attendance:v2:([0-9]{1,12}):([A-Za-z0-9_-]{43})")


class DisplayDeviceNotFound(Exception):
    pass


class DisplayDeviceForbidden(Exception):
    pass


def _locked_manager(db: Session, actor: User) -> User:
    """The signed-in manager as they are now, unchanged until the commit."""
    act_as(db, actor.user_id)
    manager = lock_users(db, actor.user_id).get(actor.user_id)
    if not is_active_manager(manager):
        raise DisplayDeviceForbidden
    return manager


def qr_window(moment: datetime) -> int:
    return int(moment.timestamp()) // QR_PERIOD_SECONDS


def is_current(window: int, now: datetime) -> bool:
    """The code on the screens, or the one before it."""
    return 0 <= qr_window(now) - window <= 1


def _signature(window: int) -> str:
    # A key of its own: a QR signature can never pass as another use of SECRET_KEY.
    key = hmac.digest(
        settings.SECRET_KEY.encode("utf-8"), b"finex-attendance-qr:v2", "sha256"
    )
    digest = hmac.digest(key, str(window).encode("ascii"), "sha256")
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def current_code(now: datetime) -> dict:
    window = qr_window(now)
    return {
        "qr_payload": f"finex-attendance:v2:{window}:{_signature(window)}",
        "expires_at": datetime.fromtimestamp(
            (window + 1) * QR_PERIOD_SECONDS, timezone.utc
        ),
        "server_time": now,
    }


def authentic_window(payload: str) -> int | None:
    """The period a code was issued for, or None for a code this server never made."""
    match = _PAYLOAD.fullmatch(payload)
    if match is None:
        return None
    window = int(match[1])
    return window if hmac.compare_digest(match[2], _signature(window)) else None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_active_display(db: Session, token: str) -> bool:
    return db.scalar(
        select(AttendanceDisplayDevice.device_id)
        .join(Branch, Branch.branch_id == AttendanceDisplayDevice.branch_id)
        .where(
            AttendanceDisplayDevice.token_hash == _token_hash(token),
            AttendanceDisplayDevice.revoked_at.is_(None),
            Branch.is_active.is_(True),
        )
    ) is not None


def _audit(
    db: Session,
    event_type: str,
    device: AttendanceDisplayDevice,
    actor: User,
    ip_address: str | None,
) -> None:
    db.add(
        UserAuditEvent(
            event_type=event_type,
            actor_user_id=actor.user_id,
            branch_id=device.branch_id,
            ip_address=ip_address,
            changes={
                "device_id": device.device_id,
                "device_name": device.device_name,
            },
        )
    )


def register_display(
    db: Session, *, actor: User, device_name: str, ip_address: str | None
) -> tuple[AttendanceDisplayDevice, str]:
    """The new screen of the manager's branch and its credential, readable only now."""
    actor = _locked_manager(db, actor)
    token = secrets.token_urlsafe(32)
    device = AttendanceDisplayDevice(
        branch_id=actor.branch_id,
        device_name=device_name,
        token_hash=_token_hash(token),
        created_by_user_id=actor.user_id,
    )
    db.add(device)
    db.flush()
    _audit(db, "attendance_display_registered", device, actor, ip_address)
    db.commit()
    return device, token


def list_displays(db: Session, *, actor: User) -> list[AttendanceDisplayDevice]:
    return list(
        db.scalars(
            select(AttendanceDisplayDevice)
            .where(AttendanceDisplayDevice.branch_id == actor.branch_id)
            .order_by(AttendanceDisplayDevice.device_id)
        )
    )


def revoke_display(
    db: Session, *, actor: User, device_id: int, ip_address: str | None
) -> AttendanceDisplayDevice:
    actor = _locked_manager(db, actor)
    device = db.scalar(
        select(AttendanceDisplayDevice)
        .where(
            AttendanceDisplayDevice.device_id == device_id,
            AttendanceDisplayDevice.branch_id == actor.branch_id,
        )
        .with_for_update()
    )
    if device is None:
        raise DisplayDeviceNotFound
    if device.revoked_at is None:
        device.revoked_at = datetime.now(timezone.utc)
        _audit(db, "attendance_display_revoked", device, actor, ip_address)
        db.commit()
    return device
