"""The settings of the company, which apply to all branches.

Migration a6d1e9c4b782 checks who may change them and every value, and writes the log.
"""

import json

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import settings as config
from app.core.db_actor import act_as
from app.core.db_errors import business_error
from app.schemas.system_settings import ReceiptSettingsView, SystemSettingsView
from app.schemas.user import UserCreate

_READ = text("""
    SELECT setting_key, setting_value FROM public.system_settings
    WHERE setting_key = ANY (:keys) AND setting_value <> ''
""")
_LAST_CHANGE = text("""
    SELECT s.updated_at, u.full_name AS updated_by_name
    FROM public.system_settings s JOIN public.users u ON u.user_id = s.updated_by
    ORDER BY s.updated_at DESC LIMIT 1
""")
_SET = text("SELECT public.finex_api_set_system_settings(CAST(:changes AS jsonb))")


def get_receipt_settings(db: Session) -> ReceiptSettingsView:
    return ReceiptSettingsView(**_values(db, ReceiptSettingsView))


def get_settings(db: Session) -> SystemSettingsView:
    change = db.execute(_LAST_CHANGE).mappings().one_or_none()
    return SystemSettingsView(
        **_values(db, SystemSettingsView),
        password_min_length=next(
            rule.min_length for rule in
            UserCreate.model_fields["initial_password"].metadata
            if hasattr(rule, "min_length")),
        access_token_minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES,
        **(change or {"updated_at": None, "updated_by_name": None}),
    )


def update_settings(db: Session, *, actor_id: int, changes: dict) -> SystemSettingsView:
    try:
        act_as(db, actor_id)
        db.execute(_SET, {"changes": json.dumps(changes, default=str)})
        db.commit()
    except DBAPIError as error:
        db.rollback()
        raise business_error(
            error, forbidden="لا تملك صلاحية تعديل إعدادات النظام.") or error from error
    except Exception:
        db.rollback()
        raise
    return get_settings(db)


def _values(db: Session, model) -> dict:
    rows = db.execute(_READ, {"keys": list(model.model_fields)})
    return {key: value for key, value in rows}
