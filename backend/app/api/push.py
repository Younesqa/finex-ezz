from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_session_id, get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.notification import NotificationResponse
from app.schemas.push import PushDeviceRegistration
from app.services import push_service as service
from app.services.notification_service import NotificationNotFound


router = APIRouter(prefix="/api/push", tags=["Push messages"])


@router.put("/device", status_code=status.HTTP_204_NO_CONTENT)
def register_device(
    payload: PushDeviceRegistration,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    session_id: int = Depends(get_current_session_id),
) -> None:
    """The phone of this session, on every start of the app. Signing out ends it."""
    service.register_device(
        db, actor=current_user, session_id=session_id, **payload.model_dump()
    )


@router.delete("/device", status_code=status.HTTP_204_NO_CONTENT)
def unregister_device(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    session_id: int = Depends(get_current_session_id),
) -> None:
    service.unregister_device(db, actor=current_user, session_id=session_id)


@router.get("/events/{event_id}", response_model=NotificationResponse)
def get_event(
    event_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return service.notification_of(db, actor=current_user, event_id=event_id)
    except NotificationNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الإشعار غير موجود.") from error
