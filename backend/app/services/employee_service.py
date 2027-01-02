from datetime import datetime, timezone
from decimal import Decimal
import secrets

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.security import hash_password
from app.core.permissions import has_permission, user_permissions
from app.models.auth_audit_event import AuthAuditEvent
from app.models.branch import Branch
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.models.user_branch_history import UserBranchHistory
from app.models.user_wage_history import UserWageHistory
from app.repositories.auth_repository import lock_users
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


# What a new employee does not have. A demoted manager loses these.
MANAGER_PERMISSION_FIELDS = tuple(
    field for field in PERMISSION_FIELDS if not UserCreate.model_fields[field].default
)


# The fields of an employee that can be edited, and their columns.
EDITABLE_FIELDS = {
    "full_name_ar": "full_name",
    "full_name_en": "full_name_en",
    "identity_number": "identity_number",
    "phone": "phone",
    "address": "address",
    "username": "username",
    "role": "role",
}


class UserNotFound(Exception):
    pass


class UserConflict(Exception):
    pass


class UserBranchUnavailable(Exception):
    pass


class UserOperationForbidden(Exception):
    pass


class UserWageForbidden(UserOperationForbidden):
    pass


class UserTransferNeedsApproval(UserOperationForbidden):
    pass


class ManagerPermissionsFixed(Exception):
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


def _require_same_branch(actor: User, branch_id: int) -> None:
    """Accounts are read and changed only within their branch, also by managers.

    Both branches come from the database, never from the request."""
    if actor.branch_id != branch_id:
        raise UserOperationForbidden


def _require_may_open_account(db: Session, actor: User, payload: UserCreate) -> None:
    """In one's own branch, or the first employees of a branch without a manager.

    Whoever opens an account knows its password. So in another branch it does not get the
    right to manage the accounts there."""
    if payload.branch_id == actor.branch_id:
        return
    managed = db.scalar(
        select(User.user_id)
        .where(
            User.branch_id == payload.branch_id,
            User.role == "manager",
            User.is_active.is_(True),
        )
        .limit(1)
    )
    if managed is not None or payload.can_manage_users:
        raise UserOperationForbidden


def _can_access_wage(actor: User, target: User) -> bool:
    """Wages are for the managers of the employee's registered branch. No role is
    global. Both branches come from the database, never from the request."""
    return actor.role == "manager" and actor.branch_id == target.branch_id


def _require_may_add_manager(actor: User, branch_id: int) -> None:
    """Managers of a branch are added only by its own managers.

    Otherwise a manager could open, promote or move an account whose password they know
    into another branch, and act there as its manager.
    """
    if actor.role != "manager" or actor.branch_id != branch_id:
        raise UserOperationForbidden


def _require_may_remove_manager(db: Session, actor: User, user: User) -> None:
    """A manager is demoted, disabled or moved only by another manager of the branch.

    Both are locked. The actor stays, so a branch never loses its only active manager.
    """
    if (
        actor.role != "manager"
        or actor.branch_id != user.branch_id
        or actor.user_id == user.user_id
    ):
        raise UserOperationForbidden
    others = db.scalar(
        select(func.count())
        .select_from(User)
        .where(
            User.role == "manager",
            User.is_active.is_(True),
            User.branch_id == user.branch_id,
            User.user_id != user.user_id,
        )
    )
    if not others:
        raise UserOperationForbidden


def _response_fields(user: User, actor: User) -> dict:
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
        "hourly_wage_ils": (
            user.hourly_wage_ils if _can_access_wage(actor, user) else None
        ),
        "created_at": user.created_at,
        "created_by_user_id": user.created_by_user_id,
        **user_permissions(user),
    }


def list_users(
    db: Session,
    *,
    actor: User,
    branch_id: int | None,
    search: str | None,
    skip: int,
    limit: int,
) -> list[dict]:
    """The accounts of the actor's branch. [branch_id] cannot name another one."""
    if branch_id is not None:
        _require_same_branch(actor, branch_id)
    statement = (
        select(User)
        .join(Branch, User.branch_id == Branch.branch_id)
        .where(User.branch_id == actor.branch_id)
    )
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
    return [_response_fields(user, actor) for user in users]


def user_details(db: Session, user_id: int, *, actor: User) -> dict:
    return _response_fields(get_visible_user(db, user_id, actor=actor), actor)


def get_visible_user(db: Session, user_id: int, *, actor: User) -> User:
    user = get_user(db, user_id)
    _require_same_branch(actor, user.branch_id)
    return user


def get_user(db: Session, user_id: int) -> User:
    user = db.execute(select(User).where(User.user_id == user_id)).scalar_one_or_none()
    if user is None:
        raise UserNotFound
    return user


def _lock_for_change(
    db: Session,
    user_id: int,
    actor: User,
    *,
    may_remove_manager: bool = False,
) -> tuple[User, User]:
    """The user to change and the actor, both locked and as they are now.

    Refuses users of another branch, for every change of an account.

    Every change locks all its users here, in the order of their ids, before anything
    else. So managers who change each other take turns, and the second one is refused if
    the first one removed their access. A change that may take a manager from a branch
    locks all active managers.

    FOR NO KEY UPDATE, because attendance, transfers and token refreshes hold other locks
    when their foreign keys lock the user FOR KEY SHARE, which FOR UPDATE would refuse.
    """
    act_as(db, actor.user_id)
    wanted = User.user_id.in_({user_id, actor.user_id})
    if may_remove_manager:
        wanted = or_(wanted, and_(User.role == "manager", User.is_active.is_(True)))
    users = {
        user.user_id: user
        for user in db.scalars(
            select(User)
            .where(wanted)
            .order_by(User.user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    }
    user, actor = users.get(user_id), users.get(actor.user_id)
    _require_user_admin(actor)
    if user is None:
        raise UserNotFound
    _require_same_branch(actor, user.branch_id)
    return user, actor


def _require_user_admin(actor: User | None) -> None:
    if (
        actor is None
        or not actor.is_active
        or actor.must_change_password
        or not has_permission(actor, "manage_users")
    ):
        raise UserOperationForbidden


def create_user(
    db: Session,
    *,
    payload: UserCreate,
    actor: User,
    ip_address: str | None,
) -> dict:
    act_as(db, actor.user_id)
    actor = lock_users(db, actor.user_id).get(actor.user_id)
    _require_user_admin(actor)
    if payload.role == "manager":
        _require_may_add_manager(actor, payload.branch_id)
    elif actor.role != "manager" and any(
        getattr(payload, field)
        and not getattr(actor, field)
        and not UserCreate.model_fields[field].default
        for field in PERMISSION_FIELDS
    ):
        # Only managers grant permissions that they do not hold as employees.
        raise UserOperationForbidden
    _require_active_branch(db, payload.branch_id)
    _require_may_open_account(db, actor, payload)
    # Others may open the account, e.g. the first one of a new branch, without a wage.
    if payload.hourly_wage_ils != 0 and (
        actor.role != "manager" or actor.branch_id != payload.branch_id
    ):
        raise UserWageForbidden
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
        return _response_fields(user, actor)
    except IntegrityError as error:
        db.rollback()
        remove_employee_image(image_key)
        raise UserConflict from error
    except SQLAlchemyError:
        db.rollback()
        remove_employee_image(image_key)
        raise


def _take_manager_permissions(user: User) -> dict:
    """Remove them from a demoted manager. Returns the change for the audit log."""
    taken = [field for field in MANAGER_PERMISSION_FIELDS if getattr(user, field)]
    for field in MANAGER_PERMISSION_FIELDS:
        setattr(user, field, False)
    return {"old": taken, "new": []}


def update_user(
    db: Session,
    *,
    user_id: int,
    changes: dict,
    actor: User,
    ip_address: str | None,
) -> dict:
    user, actor = _lock_for_change(
        db, user_id, actor, may_remove_manager="role" in changes
    )
    _require_manager_target(actor, user)
    # The app sends the branch with every edit. A new one needs a transfer request.
    if changes.pop("branch_id", user.branch_id) != user.branch_id:
        raise UserTransferNeedsApproval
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

    new_role = changes.get("role", user.role)
    demoted = user.role == "manager" and new_role != "manager"
    if demoted:
        _require_may_remove_manager(db, actor, user)
    elif new_role != user.role:
        _require_may_add_manager(actor, user.branch_id)

    old_values = {
        field: getattr(user, column) for field, column in EDITABLE_FIELDS.items()
    }
    new_image_key = store_employee_image(image_encoded) if image_encoded else None
    old_image_key = user.id_image_key
    new_username = changes.get("username", user.username)
    for field, value in changes.items():
        setattr(user, EDITABLE_FIELDS[field], value)
    if new_image_key is not None:
        user.id_image_key = new_image_key

    changed = {
        field: {
            "old": _json_value(old_values[field]),
            "new": _json_value(getattr(user, EDITABLE_FIELDS[field])),
        }
        for field in changes
        if old_values[field] != getattr(user, EDITABLE_FIELDS[field])
    }
    if new_image_key is not None:
        changed["id_image"] = {"replaced": True}
    if demoted:
        changed["permissions"] = _take_manager_permissions(user)
    try:
        if changed:
            _audit(
                db,
                event_type="user_updated",
                actor=actor,
                target=user,
                changes=changed,
                ip_address=ip_address,
            )
        # The username is a possible key: changing it locks the user like FOR UPDATE.
        # It goes last, when this transaction needs no other lock any more.
        user.username = old_values["username"]
        db.flush()
        if demoted:     # PostgreSQL has done this with the new role; see c6f2a8d4e137
            revoke_user_sessions(db, user.user_id)
        user.username = new_username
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
    return _response_fields(user, actor)


def set_user_status(
    db: Session,
    *,
    user_id: int,
    is_active: bool,
    actor: User,
    ip_address: str | None,
) -> dict:
    user, actor = _lock_for_change(
        db, user_id, actor, may_remove_manager=not is_active
    )
    _require_manager_target(actor, user)
    if user.user_id == actor.user_id and not is_active:
        raise UserOperationForbidden
    if user.role == "manager" and is_active != user.is_active:
        if is_active:
            _require_may_add_manager(actor, user.branch_id)
        else:
            _require_may_remove_manager(db, actor, user)
    previous_status = user.is_active
    user.is_active = is_active
    if previous_status and not is_active:
        revoke_user_sessions(db, user.user_id)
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
    return _response_fields(user, actor)


def update_user_permissions(
    db: Session,
    *,
    user_id: int,
    changes: dict[str, bool],
    actor: User,
    ip_address: str | None,
) -> dict:
    user, actor = _lock_for_change(db, user_id, actor)
    if actor.role != "manager":
        raise UserOperationForbidden
    if user.role == "manager":
        raise ManagerPermissionsFixed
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
    return _response_fields(user, actor)


def update_user_hourly_wage(
    db: Session,
    *,
    user_id: int,
    hourly_wage_ils: Decimal,
    actor: User,
    ip_address: str | None,
) -> dict:
    user, actor = _lock_for_change(db, user_id, actor)
    if not _can_access_wage(actor, user):
        raise UserWageForbidden
    if user.user_id == actor.user_id:
        raise UserOperationForbidden
    old_wage = user.hourly_wage_ils
    if old_wage == hourly_wage_ils:
        return _response_fields(user, actor)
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
    return _response_fields(user, actor)


def reset_user_password(
    db: Session,
    *,
    user_id: int,
    actor: User,
    ip_address: str | None,
) -> str:
    user, actor = _lock_for_change(db, user_id, actor)
    # Whoever resets a password can sign in with it, so it stays in the branch.
    if actor.role != "manager" or actor.branch_id != user.branch_id:
        raise UserOperationForbidden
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


def list_branch_history(
    db: Session, user_id: int, *, actor: User
) -> list[UserBranchHistory]:
    get_visible_user(db, user_id, actor=actor)
    return list(
        db.execute(
            select(UserBranchHistory)
            .where(UserBranchHistory.user_id == user_id)
            .order_by(UserBranchHistory.effective_at, UserBranchHistory.history_id)
        ).scalars()
    )


def list_wage_history(
    db: Session, user_id: int, *, actor: User
) -> list[UserWageHistory]:
    if not _can_access_wage(actor, get_user(db, user_id)):
        raise UserWageForbidden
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
    *,
    actor: User,
) -> list[UserAuditEvent]:
    """Only for the employee's branch. Attendance events also follow their own."""
    user = get_visible_user(db, user_id, actor=actor)
    conditions = [UserAuditEvent.target_user_id == user_id]
    if not _can_access_wage(actor, user):
        conditions.append(UserAuditEvent.event_type != "user_hourly_wage_changed")
    not_attendance = UserAuditEvent.event_type.not_like("attendance%")
    conditions.append(
        or_(not_attendance, UserAuditEvent.branch_id == actor.branch_id)
        if actor.role == "manager"
        else not_attendance
    )
    return list(
        db.execute(
            select(UserAuditEvent)
            .where(*conditions)
            .order_by(UserAuditEvent.created_at.desc(), UserAuditEvent.event_id.desc())
            .limit(100)
        ).scalars()
    )
