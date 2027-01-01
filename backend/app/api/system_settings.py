from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.system_settings import (
    ReceiptSettingsView,
    SystemSettingsView,
    SystemSettingsUpdate,
)
from app.services import system_settings_service as service

router = APIRouter(prefix="/system-settings", tags=["System settings"])


@router.get("/receipt", response_model=ReceiptSettingsView)
def get_receipt_settings(
    db: Session = Depends(get_db), _user: User = Depends(get_current_user)
):
    """For the receipts that every employee prints."""
    return service.get_receipt_settings(db)


@router.get("", response_model=SystemSettingsView)
def get_settings(
    db: Session = Depends(get_db),
    _user: User = Depends(require_permission("manage_system_settings")),
):
    return service.get_settings(db)


@router.patch("", response_model=SystemSettingsView)
def update_settings(
    payload: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_system_settings")),
):
    """They apply to all branches, from now on."""
    return service.update_settings(
        db, actor_id=current_user.user_id, changes=payload.model_dump(exclude_unset=True))
