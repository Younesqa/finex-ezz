"""The phone of a session, and the notification that a push message points to.

The rules are in the functions of migration d6a2f8b4c917. The messages themselves are sent
by app/push_worker.py. Without that migration everything else works, and these calls raise
[PushNotInstalled].
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.notification import Notification
from app.models.user import User
from app.services.notification_service import NotificationNotFound


_UNDEFINED_FUNCTION = "42883"


class PushNotInstalled(Exception):
    """The database has no push functions yet."""


@contextmanager
def _installed(db: Session) -> Iterator[None]:
    try:
        yield
    except DBAPIError as error:
        db.rollback()
        if getattr(error.orig, "sqlstate", None) == _UNDEFINED_FUNCTION:
            raise PushNotInstalled from error
        raise


def register_device(
    db: Session, *, actor: User, session_id: int, installation_id: str, platform: str
) -> None:
    act_as(db, actor.user_id)
    with _installed(db):
        db.execute(
            text("SELECT public.finex_api_register_push_device(:s, :f, :p)"),
            {"s": session_id, "f": installation_id, "p": platform},
        )
        db.commit()


def unregister_device(db: Session, *, actor: User, session_id: int) -> None:
    act_as(db, actor.user_id)
    with _installed(db):
        db.execute(
            text("SELECT public.finex_api_unregister_push_device(:s)"), {"s": session_id}
        )
        db.commit()


def notification_of(db: Session, *, actor: User, event_id: UUID) -> Notification:
    """The policies of the table decide again whether the user may see it now."""
    actor_id = actor.user_id
    act_as(db, actor_id)
    with _installed(db):
        found = db.scalar(
            text("SELECT public.finex_api_push_event(:e)"), {"e": event_id}
        )
    row = found and db.scalar(
        select(Notification).where(
            Notification.notification_id == found, Notification.user_id == actor_id
        )
    )
    if not row:
        raise NotificationNotFound
    return row
