from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NotificationResponse(BaseModel):
    notification_id: int
    notification_type: str
    title: str
    message: str
    is_read: bool
    created_at: datetime
    read_at: datetime | None
    action_type: str | None
    action_id: int | None

    model_config = ConfigDict(from_attributes=True)


class UnreadCount(BaseModel):
    unread_count: int


class NotificationPage(UnreadCount):
    """[unread_count] covers all pages."""

    items: list[NotificationResponse]
    has_more: bool


class NotificationUpdate(BaseModel):
    is_read: bool

    model_config = ConfigDict(extra="forbid")


class NotificationsRead(BaseModel):
    """[up_to_id] is the newest one that the user saw; later ones stay unread."""

    up_to_id: int = Field(gt=0, le=2**31 - 1)

    model_config = ConfigDict(extra="forbid")
