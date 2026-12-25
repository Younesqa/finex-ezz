from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.notification import (
    NotificationPage,
    NotificationResponse,
    NotificationsRead,
    NotificationUpdate,
    UnreadCount,
)
from app.services import notification_service as service


router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("", response_model=NotificationPage)
def list_notifications(
    unread_only: bool = False,
    before_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.list_notifications(
        db,
        actor=current_user,
        unread_only=unread_only,
        before_id=before_id,
        limit=limit,
    )


@router.get("/unread-count", response_model=UnreadCount)
def get_unread_count(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"unread_count": service.unread_count(db, actor=current_user)}


@router.post("/read-all", response_model=UnreadCount)
def read_all(
    payload: NotificationsRead,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {
        "unread_count": service.read_all(
            db, actor=current_user, up_to_id=payload.up_to_id
        )
    }


@router.patch("/{notification_id}", response_model=NotificationResponse)
def update_notification(
    payload: NotificationUpdate,
    notification_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return service.set_read(
            db,
            actor=current_user,
            notification_id=notification_id,
            is_read=payload.is_read,
        )
    except service.NotificationNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "الإشعار غير موجود."
        ) from error
