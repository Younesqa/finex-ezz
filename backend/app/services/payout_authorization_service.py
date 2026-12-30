"""Permission of the receiving branch to pay a transfer once at another branch.

Every rule is checked by the PostgreSQL functions of migration d7e4b2a9c651, which take
the actor from the proof of act_as(). This service calls them, commits and translates
their answers. The payout itself is transfer_service.payout_transfer().
"""

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_retry import run_with_deadlock_retry
from app.models.user import User


class AuthorizationNotFound(Exception):
    pass


class AuthorizationForbidden(Exception):
    pass


class AuthorizationConflict(Exception):
    pass


NO_RECEIVING_BRANCH = "لا يوجد فرع استلام مسجل لهذه الحوالة. راجع إدارة النظام."
_NOT_FOUND = {
    "transfer_not_found": "لا توجد حوالة بهذا الرقم.",
    "authorization_not_found": "طلب الصرف من فرع آخر غير موجود.",
}
_CONFLICTS = {
    "no_receiving_branch": NO_RECEIVING_BRANCH,
    "is_receiving_branch": "فرعك هو فرع الاستلام، ويمكن صرف الحوالة دون موافقة.",
    "transfer_not_payable": "الحوالة غير جاهزة للصرف أو سبق صرفها أو إلغاؤها.",
    "branch_inactive": "فرعك غير نشط.",
    "reason_required": "السبب مطلوب (من 5 إلى 500 حرف).",
    "already_requested": "يوجد طلب معلّق أو موافقة سارية لهذه الحوالة في فرعك.",
    "already_decided": "تمت معالجة هذا الطلب مسبقاً.",
    "other_branch_approved": "توجد موافقة سارية لصرف هذه الحوالة في فرع آخر.",
}
_CHANGED = "تغيّرت البيانات أثناء العملية. حدّث البيانات وحاول مجدداً."


def _run(db: Session, actor: User, call: str, values: dict, *, fetch):
    actor_id = actor.user_id    # a retry starts with an empty session

    def operation():
        act_as(db, actor_id)
        result = fetch(db.execute(text(f"SELECT * FROM public.{call}"), values))
        db.commit()
        return result

    try:
        return run_with_deadlock_retry(db, operation)
    except DBAPIError as error:
        db.rollback()
        sqlstate = getattr(error.orig, "sqlstate", None)
        message = error.orig.diag.message_primary if sqlstate else None
        if sqlstate == "42501":
            raise AuthorizationForbidden from error
        if sqlstate == "FX404":
            raise AuthorizationNotFound(_NOT_FOUND[message]) from error
        if sqlstate in ("FX409", "23505", "40P01"):
            raise AuthorizationConflict(_CONFLICTS.get(message, _CHANGED)) from error
        raise


def list_authorizations(
    db: Session,
    *,
    actor: User,
    authorization_id: int | None = None,
    status: str | None = None,
    skip: int = 0,
    limit: int = 1,
) -> list[dict]:
    """What the actor's branch asked for and, for its manager, has to decide."""
    return _run(
        db,
        actor,
        "finex_api_list_payout_authorizations(:id, :status, :skip, :limit)",
        {"id": authorization_id, "status": status, "skip": skip, "limit": limit},
        fetch=lambda rows: [dict(row) for row in rows.mappings()],
    )


def get_authorization(db: Session, *, actor: User, authorization_id: int) -> dict:
    found = list_authorizations(db, actor=actor, authorization_id=authorization_id)
    if not found:
        raise AuthorizationNotFound(_NOT_FOUND["authorization_not_found"])
    return found[0]


def request_authorization(
    db: Session, *, actor: User, transfer_reference: str, reason: str
) -> dict:
    authorization_id = _run(
        db,
        actor,
        "finex_api_request_payout_authorization(:reference, :reason)",
        {"reference": transfer_reference.strip(), "reason": reason},
        fetch=lambda rows: rows.scalar_one(),
    )
    return get_authorization(db, actor=actor, authorization_id=authorization_id)


def decide_authorization(
    db: Session, *, actor: User, authorization_id: int, approve: bool, reason: str | None
) -> dict:
    status = _run(
        db,
        actor,
        "finex_api_decide_payout_authorization(:id, :approve, :reason)",
        {"id": authorization_id, "approve": approve, "reason": reason},
        fetch=lambda rows: rows.scalar_one(),
    )
    if status == "invalid":     # stored, so that it stays closed
        raise AuthorizationConflict(_CONFLICTS["transfer_not_payable"])
    return get_authorization(db, actor=actor, authorization_id=authorization_id)
