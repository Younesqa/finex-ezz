from datetime import datetime, timezone
from decimal import Decimal
import secrets

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.core.permissions import user_permissions
from app.core.tokens import revoke_session
from app.models.auth_audit_event import AuthAuditEvent
from app.models.auth_session import AuthSession
from app.models.branch import Branch
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.models.user_branch_history import UserBranchHistory
from app.models.user_wage_history import UserWageHistory
from app.schemas.user import UserCreate
from app.services.employee_image_service import (
    remove_employee_image,
    store_employee_image,
)
from app.services.token_service import revoke_user_sessions


PERMISSION_FIELDS = (
    "can_manage_exchange_rates",
    "can_manage_branches",
    "can_manage_users",
    "can_manage_system_settings",
    "can_trade_currency",
    "can_issue_transfers",
    "can_payout_transfers",
    "can_view_financial_reports",
    "can_manage_cashboxes",
    "can_view_customer_documents",
    "can_view_customers",
    "can_manage_customers",
)


class UserNotFound(Exception):
    pass


class UserConflict(Exception):
    pass


class UserBranchUnavailable(Exception):
    pass


class UserOperationForbidden(Exception):
    pass


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _audit(
    db: Session,
    *,
    event_type: str,
    actor: User,
    target: User,
    changes: dict,
    ip_address: str | None,
) -> None:
    db.add(
        UserAuditEvent(
            event_type=event_type,
            actor_user_id=actor.user_id,
            target_user_id=target.user_id,
            branch_id=target.branch_id,
            ip_address=ip_address,
            changes=changes,
        )
    )
    db.add(
        AuthAuditEvent(
            event_type=event_type,
            actor_user_id=actor.user_id,
            target_user_id=target.user_id,
            branch_id=target.branch_id,
            ip_address=ip_address,
        )
    )


def _require_active_branch(db: Session, branch_id: int) -> Branch:
    branch = db.execute(
        select(Branch).where(
            Branch.branch_id == branch_id,
            Branch.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if branch is None:
        raise UserBranchUnavailable
    return branch


def _find_existing_user(
    db: Session,
    *,
    username: str | None = None,
    identity_number: str | None = None,
    except_user_id: int | None = None,
) -> bool:
    conditions = []
    if username is not None:
        conditions.append(User.username == username)
    if identity_number is not None:
        conditions.append(User.identity_number == identity_number)
    if not conditions:
        return False
    statement = select(User.user_id).where(or_(*conditions))
    if except_user_id is not None:
        statement = statement.where(User.user_id != except_user_id)
    return db.execute(statement.limit(1)).first() is not None


def _require_manager_target(actor: User, target: User) -> None:
    if target.role == "manager" and actor.role != "manager":
        raise UserOperationForbidden


def _require_another_active_manager(
    db: Session,
    user: User,
    *,
    new_role: str | None = None,
    new_active: bool | None = None,
) -> None:
    remains_manager = (
        user.role == "manager" and new_role == "manager"
    ) and (user.is_active if new_active is None else new_active)
    if not user.is_active or user.role != "manager" or remains_manager:
        return
    other_active_managers = db.scalar(
        select(func.count())
        .select_from(User)
        .where(
            User.role == "manager",
            User.is_active.is_(True),
            User.user_id != user.user_id,
        )
    )
    if not other_active_managers:
        raise UserOperationForbidden


def _response_fields(user: User) -> dict:
    return {
        "user_id": user.user_id,
        "employee_number": user.user_id,
        "branch_id": user.branch_id,
        "full_name_ar": user.full_name,
        "full_name_en": user.full_name_en,
        "identity_number": user.identity_number,
        "has_id_image": user.id_image_key is not None,
        "phone": user.phone,
        "address": user.address,
        "username": user.username,
        "role": user.role,
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
        "hourly_wage_ils": user.hourly_wage_ils,
        "created_at": user.created_at,
        "created_by_user_id": user.created_by_user_id,
        **user_permissions(user),
    }


def list_users(
    db: Session,
    *,
    branch_id: int | None,
    search: str | None,
    skip: int,
    limit: int,
) -> list[dict]:
    statement = select(User).join(Branch, User.branch_id == Branch.branch_id)
    if branch_id is not None:
        statement = statement.where(User.branch_id == branch_id)
    if search:
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                User.full_name.ilike(pattern),
                User.full_name_en.ilike(pattern),
                User.username.ilike(pattern),
                User.identity_number.ilike(pattern),
                func.cast(User.user_id, User.username.type).ilike(pattern),
                Branch.branch_name.ilike(pattern),
            )
        )
    users = db.execute(
        statement.order_by(User.user_id).offset(skip).limit(limit)
    ).scalars().all()
    return [_response_fields(user) for user in users]


def get_user(db: Session, user_id: int, *, for_update: bool = False) -> User:
    statement = select(User).where(User.user_id == user_id)
    if for_update:
        statement = statement.with_for_update()
    user = db.execute(statement).scalar_one_or_none()
    if user is None:
        raise UserNotFound
    return user


def create_user(
    db: Session,
    *,
    payload: UserCreate,
    actor: User,
    ip_address: str | None,
) -> dict:
    if payload.role == "manager" and actor.role != "manager":
        raise UserOperationForbidden
    _require_active_branch(db, payload.branch_id)
    if _find_existing_user(
        db,
        username=payload.username,
        identity_number=payload.identity_number,
    ):
        raise UserConflict

    image_key = store_employee_image(payload.id_image_base64)
    permissions = {
        field: (
            True
            if payload.role == "manager"
            else getattr(payload, field)
        )
        for field in PERMISSION_FIELDS
    }
    user = User(
        branch_id=payload.branch_id,
        full_name=payload.full_name_ar,
        full_name_en=payload.full_name_en,
        identity_number=payload.identity_number,
        id_image_key=image_key,
        phone=payload.phone,
        address=payload.address,
        username=payload.username,
        password_hash=hash_password(payload.initial_password),
        role=payload.role,
        is_active=payload.is_active,
        must_change_password=True,
        hourly_wage_ils=payload.hourly_wage_ils,
        created_by_user_id=actor.user_id,
        **permissions,
    )
    try:
        db.add(user)
        db.flush()
        now = datetime.now(timezone.utc)
        db.add(
            UserBranchHistory(
                user_id=user.user_id,
                old_branch_id=None,
                new_branch_id=user.branch_id,
                effective_at=now,
                changed_by_user_id=actor.user_id,
            )
        )
        db.add(
            UserWageHistory(
                user_id=user.user_id,
                old_wage_ils=None,
                new_wage_ils=user.hourly_wage_ils,
                effective_at=now,
                changed_by_user_id=actor.user_id,
            )
        )
        _audit(
            db,
            event_type="user_created",
            actor=actor,
            target=user,
            changes={
                "fields": [
                    "full_name",
                    "full_name_en",
                    "identity_number",
                    "id_image",
                    "phone",
                    "address",
                    "branch_id",
                    "role",
                    "username",
                    "hourly_wage_ils",
                    "permissions",
                    "is_active",
                ],
                "branch_id": user.branch_id,
                "role": user.role,
                "is_active": user.is_active,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(user)
        return _response_fields(user)
    except IntegrityError as error:
        db.rollback()
        remove_employee_image(image_key)
        raise UserConflict from error
    except SQLAlchemyError:
        db.rollback()
        remove_employee_image(image_key)
        raise


def update_user(
    db: Session,
    *,
    user_id: int,
    changes: dict,
    actor: User,
    ip_address: str | None,
) -> dict:
    user = get_user(db, user_id, for_update=True)
    _require_manager_target(actor, user)
    has_image = "id_image_base64" in changes
    image_encoded = changes.pop("id_image_base64", None)
    if has_image and not image_encoded:
        raise ValueError("يجب تزويد صورة هوية صالحة.")
    if "role" in changes and actor.role != "manager":
        raise UserOperationForbidden
    if _find_existing_user(
        db,
        username=changes.get("username"),
        identity_number=changes.get("identity_number"),
        except_user_id=user.user_id,
    ):
        raise UserConflict

    new_branch_id = changes.get("branch_id", user.branch_id)
    if new_branch_id != user.branch_id:
        _require_active_branch(db, new_branch_id)
    if "role" in changes:
        _require_another_active_manager(db, user, new_role=changes["role"])

    old_values = {
        "full_name_ar": user.full_name,
        "full_name_en": user.full_name_en,
        "identity_number": user.identity_number,
        "phone": user.phone,
        "address": user.address,
        "branch_id": user.branch_id,
        "role": user.role,
        "username": user.username,
    }
    new_image_key = store_employee_image(image_encoded) if image_encoded else None
    old_image_key = user.id_image_key
    field_mapping = {
        "full_name_ar": "full_name",
        "full_name_en": "full_name_en",
        "identity_number": "identity_number",
        "phone": "phone",
        "address": "address",
        "username": "username",
        "branch_id": "branch_id",
        "role": "role",
    }
    for field, value in changes.items():
        setattr(user, field_mapping[field], value)
    if new_image_key is not None:
        user.id_image_key = new_image_key

    changed = {
        field: {
            "old": _json_value(old_values[field]),
            "new": _json_value(getattr(user, field_mapping[field])),
        }
        for field in changes
        if old_values[field] != getattr(user, field_mapping[field])
    }
    if new_image_key is not None:
        changed["id_image"] = {"replaced": True}
    try:
        if user.branch_id != old_values["branch_id"]:
            db.add(
                UserBranchHistory(
                    user_id=user.user_id,
                    old_branch_id=old_values["branch_id"],
                    new_branch_id=user.branch_id,
                    effective_at=datetime.now(timezone.utc),
                    changed_by_user_id=actor.user_id,
                )
            )
        if changed:
            _audit(
                db,
                event_type="user_updated",
                actor=actor,
                target=user,
                changes=changed,
                ip_address=ip_address,
            )
        db.commit()
        db.refresh(user)
    except IntegrityError as error:
        db.rollback()
        remove_employee_image(new_image_key)
        raise UserConflict from error
    except SQLAlchemyError:
        db.rollback()
        remove_employee_image(new_image_key)
        raise
    if new_image_key is not None:
        remove_employee_image(old_image_key)
    return _response_fields(user)


def set_user_status(
    db: Session,
    *,
    user_id: int,
    is_active: bool,
    actor: User,
    ip_address: str | None,
) -> dict:
    user = get_user(db, user_id, for_update=True)
    _require_manager_target(actor, user)
    if user.user_id == actor.user_id and not is_active:
        raise UserOperationForbidden
    _require_another_active_manager(db, user, new_active=is_active)
    previous_status = user.is_active
    user.is_active = is_active
    if previous_status and not is_active:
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
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user.user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
    try:
        if previous_status != is_active:
            _audit(
                db,
                event_type="user_status_changed",
                actor=actor,
                target=user,
                changes={"is_active": {"old": previous_status, "new": is_active}},
                ip_address=ip_address,
            )
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _response_fields(user)


def update_user_permissions(
    db: Session,
    *,
    user_id: int,
    changes: dict[str, bool],
    actor: User,
    ip_address: str | None,
) -> dict:
    user = get_user(db, user_id, for_update=True)
    changeset = {
        field: {"old": getattr(user, field), "new": value}
        for field, value in changes.items()
        if getattr(user, field) != value
    }
    for field, value in changes.items():
        setattr(user, field, value)
    try:
        if changeset:
            _audit(
                db,
                event_type="user_permissions_changed",
                actor=actor,
                target=user,
                changes=changeset,
                ip_address=ip_address,
            )
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _response_fields(user)


def update_user_hourly_wage(
    db: Session,
    *,
    user_id: int,
    hourly_wage_ils: Decimal,
    actor: User,
    ip_address: str | None,
) -> dict:
    user = get_user(db, user_id, for_update=True)
    _require_manager_target(actor, user)
    if user.user_id == actor.user_id:
        raise UserOperationForbidden
    old_wage = user.hourly_wage_ils
    if old_wage == hourly_wage_ils:
        return _response_fields(user)
    user.hourly_wage_ils = hourly_wage_ils
    now = datetime.now(timezone.utc)
    db.add(
        UserWageHistory(
            user_id=user.user_id,
            old_wage_ils=old_wage,
            new_wage_ils=hourly_wage_ils,
            effective_at=now,
            changed_by_user_id=actor.user_id,
        )
    )
    _audit(
        db,
        event_type="user_hourly_wage_changed",
        actor=actor,
        target=user,
        changes={
            "hourly_wage_ils": {
                "old": _json_value(old_wage),
                "new": _json_value(hourly_wage_ils),
                "effective_at": now.isoformat(),
            }
        },
        ip_address=ip_address,
    )
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _response_fields(user)


def reset_user_password(
    db: Session,
    *,
    user_id: int,
    actor: User,
    ip_address: str | None,
) -> str:
    user = get_user(db, user_id, for_update=True)
    _require_manager_target(actor, user)
    if user.user_id == actor.user_id:
        raise UserOperationForbidden
    previous_must_change = user.must_change_password
    temporary_password = secrets.token_urlsafe(18)
    user.password_hash = hash_password(temporary_password)
    user.must_change_password = True
    revoke_user_sessions(db, user.user_id)
    _audit(
        db,
        event_type="user_password_reset",
        actor=actor,
        target=user,
        changes={
            "must_change_password": {
                "old": previous_must_change,
                "new": True,
            }
        },
        ip_address=ip_address,
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return temporary_password


def list_branch_history(db: Session, user_id: int) -> list[UserBranchHistory]:
    return list(
        db.execute(
            select(UserBranchHistory)
            .where(UserBranchHistory.user_id == user_id)
            .order_by(UserBranchHistory.effective_at, UserBranchHistory.history_id)
        ).scalars()
    )


def list_wage_history(db: Session, user_id: int) -> list[UserWageHistory]:
    return list(
        db.execute(
            select(UserWageHistory)
            .where(UserWageHistory.user_id == user_id)
            .order_by(UserWageHistory.effective_at, UserWageHistory.history_id)
        ).scalars()
    )


def list_user_audit_events(
    db: Session,
    user_id: int,
) -> list[UserAuditEvent]:
    return list(
        db.execute(
            select(UserAuditEvent)
            .where(UserAuditEvent.target_user_id == user_id)
            .order_by(UserAuditEvent.created_at.desc(), UserAuditEvent.event_id.desc())
            .limit(100)
        ).scalars()
    )
