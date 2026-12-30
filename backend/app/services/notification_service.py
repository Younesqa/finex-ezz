"""The signed-in user's notifications.

Triggers write them together with their events (migration b7e2d9f4c581), in fixed texts
(c3d9e5a7f148), and the policies of the table decide which rows the verified actor sees.
"""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.notification import Notification
from app.models.user import User
from app.services import attendance_service


class NotificationNotFound(Exception):
    pass


def _begin(db: Session, actor: User) -> int:
    actor_id = actor.user_id
    if actor.role == "manager":
        # Nothing else runs when a session becomes overdue.
        attendance_service.flag_overdue_in_branch(db, actor.branch_id)
    act_as(db, actor_id)
    return actor_id


def _unread(db: Session, actor_id: int) -> int:
    return db.scalar(
        select(func.count()).where(
            Notification.user_id == actor_id, Notification.is_read.is_(False)
        )
    )


def unread_count(db: Session, *, actor: User) -> int:
    return _unread(db, _begin(db, actor))


def list_notifications(
    db: Session,
    *,
    actor: User,
    unread_only: bool,
    before_id: int | None,
    limit: int,
) -> dict:
    """Newest first. [before_id] continues after the last row of the page before."""
    actor_id = _begin(db, actor)
    statement = select(Notification).where(Notification.user_id == actor_id)
    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))
    if before_id is not None:
        statement = statement.where(Notification.notification_id < before_id)
    rows = db.scalars(
        statement.order_by(Notification.notification_id.desc()).limit(limit + 1)
    ).all()
    return {
        "items": rows[:limit],
        "has_more": len(rows) > limit,
        "unread_count": _unread(db, actor_id),
    }


def set_read(
    db: Session, *, actor: User, notification_id: int, is_read: bool
) -> dict:
    """The time of the first reading stays. Someone else's row is "not found"."""
    actor_id = actor.user_id
    act_as(db, actor_id)
    row = db.execute(
        update(Notification)
        .where(
            Notification.notification_id == notification_id,
            Notification.user_id == actor_id,
        )
        .values(
            is_read=is_read,
            read_at=func.coalesce(Notification.read_at, func.now()) if is_read else None,
        )
        .returning(*Notification.__table__.columns)
        .execution_options(synchronize_session=False)
    ).mappings().one_or_none()
    if row is None:
        db.rollback()
        raise NotificationNotFound
    db.commit()
    return dict(row)


def read_all(db: Session, *, actor: User, up_to_id: int) -> int:
    """Returns how many are still unread."""
    actor_id = actor.user_id
    act_as(db, actor_id)
    db.execute(
        update(Notification)
        .where(
            Notification.user_id == actor_id,
            Notification.is_read.is_(False),
            Notification.notification_id <= up_to_id,
        )
        .values(is_read=True, read_at=func.now())
        .execution_options(synchronize_session=False)
    )
    unread = _unread(db, actor_id)
    db.commit()
    return unread
