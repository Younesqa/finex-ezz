"""Requests to move an employee to another branch.

Every rule is checked by the PostgreSQL functions of migration b3d7e1f5a926, after they
lock everyone involved. They take the actor from the proof of act_as(), so this service
only calls them, commits and translates their answers.
"""

from sqlalchemy import or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.core.db_actor import act_as
from app.core.db_retry import run_with_deadlock_retry
from app.models.branch import Branch
from app.models.employee_transfer_request import EmployeeTransferRequest as TransferRequest
from app.models.user import User


class TransferRequestNotFound(Exception):
    pass


class TransferRequestForbidden(Exception):
    pass


class TransferRequestConflict(Exception):
    pass


_CONFLICTS = {
    "not_active_employee": "يمكن نقل الموظفين النشطين فقط، ولا يمكن نقل المدير.",
    "has_management_permissions": "أزل صلاحيات الإدارة عن الموظف قبل طلب نقله.",
    "reason_required": "سبب النقل مطلوب.",
    "destination_unavailable": "الفرع المستقبل غير متاح أو غير نشط.",
    "already_requested": "يوجد طلب نقل معلّق لهذا الموظف.",
    "already_decided": "تمت معالجة هذا الطلب مسبقاً.",
    "Employee cashbox must be empty before changing branch":
        "لا يمكن نقل الموظف إلى فرع آخر قبل تصفير أرصدة صندوقه.",
}
_CHANGED = "تغيّرت البيانات أثناء العملية. حدّث البيانات وحاول مجدداً."


def _call(db: Session, actor: User, call: str, **values):
    """Run one of the functions as [actor] and commit."""
    actor_id = actor.user_id    # a retry starts with an empty session

    def operation():
        act_as(db, actor_id)
        result = db.scalar(text(f"SELECT public.{call}"), values)
        db.commit()
        return result

    try:
        return run_with_deadlock_retry(db, operation)
    except DBAPIError as error:
        db.rollback()
        sqlstate = getattr(error.orig, "sqlstate", None)
        if sqlstate == "42501":
            raise TransferRequestForbidden from error
        if sqlstate == "FX404":
            raise TransferRequestNotFound from error
        if sqlstate in ("FX409", "23505", "40P01"):
            message = _CONFLICTS.get(error.orig.diag.message_primary, _CHANGED)
            raise TransferRequestConflict(message) from error
        raise


def request_transfer(
    db: Session,
    *,
    actor: User,
    user_id: int,
    to_branch_id: int,
    reason: str,
    ip_address: str | None,
) -> dict:
    request_id = _call(
        db,
        actor,
        "finex_api_request_employee_transfer(:user_id, :to_branch_id, :reason, :ip)",
        user_id=user_id,
        to_branch_id=to_branch_id,
        reason=reason,
        ip=ip_address,
    )
    return _responses(db, TransferRequest.request_id == request_id)[0]


def decide_transfer(
    db: Session, *, actor: User, request_id: int, approve: bool, ip_address: str | None
) -> dict:
    status = _call(
        db,
        actor,
        "finex_api_decide_employee_transfer(:request_id, :approve, :ip)",
        request_id=request_id,
        approve=approve,
        ip=ip_address,
    )
    if status == "invalid":     # stored, so that it stays closed
        raise TransferRequestConflict(
            "لم يعد الطلب صالحاً: تغيّرت بيانات الموظف أو المدير الطالب أو الفرع. "
            "يلزم طلب نقل جديد."
        )
    return _responses(db, TransferRequest.request_id == request_id)[0]


def cancel_transfer(
    db: Session, *, actor: User, request_id: int, ip_address: str | None
) -> dict:
    _call(
        db,
        actor,
        "finex_api_cancel_employee_transfer(:request_id, :ip)",
        request_id=request_id,
        ip=ip_address,
    )
    return _responses(db, TransferRequest.request_id == request_id)[0]


def list_transfers(
    db: Session, *, actor: User, status: str | None, skip: int, limit: int
) -> list[dict]:
    """The requests from and to the actor's branch, the newest first."""
    conditions = [
        or_(
            TransferRequest.from_branch_id == actor.branch_id,
            TransferRequest.to_branch_id == actor.branch_id,
        )
    ]
    if status is not None:
        conditions.append(TransferRequest.status == status)
    return _responses(db, *conditions, skip=skip, limit=limit)


def _responses(db: Session, *conditions, skip: int = 0, limit: int = 1) -> list[dict]:
    employee, requester, decider = aliased(User), aliased(User), aliased(User)
    source, target = aliased(Branch), aliased(Branch)
    rows = db.execute(
        select(
            TransferRequest,
            employee.full_name.label("employee_name"),
            source.branch_name.label("from_branch_name"),
            target.branch_name.label("to_branch_name"),
            requester.full_name.label("requested_by_name"),
            decider.full_name.label("decided_by_name"),
        )
        .join(employee, employee.user_id == TransferRequest.user_id)
        .join(source, source.branch_id == TransferRequest.from_branch_id)
        .join(target, target.branch_id == TransferRequest.to_branch_id)
        .join(requester, requester.user_id == TransferRequest.requested_by_user_id)
        .outerjoin(decider, decider.user_id == TransferRequest.decided_by_user_id)
        .where(*conditions)
        .order_by(TransferRequest.request_id.desc())
        .offset(skip)
        .limit(limit)
    )
    columns = TransferRequest.__table__.columns.keys()
    return [
        {column: getattr(row[0], column) for column in columns}
        | dict(list(row._mapping.items())[1:])
        for row in rows
    ]
