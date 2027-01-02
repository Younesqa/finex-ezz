"""Buying and selling currency from the employee's own cashboxes.

Every rule is checked by the PostgreSQL functions of migration e9a3c5f7d182, which take
the actor from the proof of act_as(). This service calls them, keeps the result of every
idempotency key in the same transaction and translates the refusals.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_errors import CASHBOX_CLOSED
from app.core.db_retry import run_with_deadlock_retry
from app.models.user import User
from app.repositories import exchange_rate_repository
from app.schemas.exchange import ExchangeCreate
from app.services.transfer_service import (
    _acquire_idempotency_lock,
    _check_idempotency_record,
    _store_idempotency_record,
    _validate_idempotency_record,
    cancel_transaction,
    has_cancellations,
    list_transfer_currencies,
)


class ExchangeNotFound(Exception):
    pass


class ExchangeForbidden(Exception):
    pass


class ExchangeRefused(Exception):
    pass


OPERATION = "create_exchange"
_REFUSALS = {
    "invalid_exchange": "بيانات العملية غير صالحة.",
    "no_rate": "لا يوجد سعر معتمد لهذا الزوج. اطلب من المدير إدخاله في أسعار العملات.",
    "rate_outside_margin": "السعر خارج الهامش الذي حدده المدير، أو تغيّر السعر المعتمد."
    " حدّث الأسعار وحاول مجدداً.",
    "amounts_mismatch": "المبلغان لا يطابقان سعر الصرف.",
    "no_cashbox": "لا يوجد صندوق نشط للموظف بالعملتين.",
    "insufficient_balance": "رصيد الصندوق لا يكفي بالعملة المدفوعة.",
    "no_valuation": "لا يوجد سعر تقييم محاسبي سارٍ في الفرع لإحدى العملتين.",
    "not_configured": "حدود الصرافة غير مضبوطة في إعدادات النظام.",
    "customer_required": "يلزم اختيار زبون مسجل لهذه العملية.",
    "customer_not_found": "الزبون غير موجود في فرعك أو معطّل.",
    "already_decided": "تمت معالجة هذا الطلب مسبقاً.",
    "employee_unavailable": "الموظف صاحب الطلب معطّل أو انتقل إلى فرع آخر.",
    CASHBOX_CLOSED: CASHBOX_CLOSED,
}
_CHANGED = "تغيّرت البيانات أثناء العملية. حدّث البيانات وحاول مجدداً."
# The base currency of a pair is the one with the lower priority.
_VIEW = """
    SELECT t.transaction_id, t.transaction_category AS category,
           t.transaction_status AS status, t.exchange_rate AS rate,
           CASE WHEN x.buy THEN 'buy' ELSE 'sell' END AS operation,
           CASE WHEN x.buy THEN received.currency_code ELSE paid.currency_code END
               AS base_currency_code,
           CASE WHEN x.buy THEN paid.currency_code ELSE received.currency_code END
               AS quote_currency_code,
           CASE WHEN x.buy THEN t.converted_amount ELSE t.amount END AS base_amount,
           CASE WHEN x.buy THEN t.amount ELSE t.converted_amount END AS quote_amount,
           CASE WHEN x.buy THEN r.buy_rate ELSE r.sell_rate END AS current_rate,
           t.customer_id, c.full_name_ar AS customer_name,
           t.user_id AS employee_id, u.full_name AS employee_name, b.branch_name,
           t.notes, a.review_notes, reviewer.full_name AS reviewed_by_name, t.created_at
           {cancellation}
    FROM transactions t
    JOIN currencies paid ON paid.currency_id = t.from_currency_id
    JOIN currencies received ON received.currency_id = t.to_currency_id
    CROSS JOIN LATERAL (
        SELECT received.exchange_priority < paid.exchange_priority AS buy) x
    JOIN users u ON u.user_id = t.user_id
    JOIN branches b ON b.branch_id = t.branch_id
    LEFT JOIN exchange_rates r
        ON r.base_currency_id = CASE WHEN x.buy THEN t.to_currency_id
                                     ELSE t.from_currency_id END
       AND r.quote_currency_id = CASE WHEN x.buy THEN t.from_currency_id
                                      ELSE t.to_currency_id END
    LEFT JOIN customers c ON c.customer_id = t.customer_id
    LEFT JOIN approvals a ON a.transaction_id = t.transaction_id
    LEFT JOIN users reviewer ON reviewer.user_id = a.reviewed_by
    {cancellation_joins}
    WHERE t.transaction_type = 'exchange'
      AND (t.user_id = :actor OR (:manager AND t.branch_id = :branch))
"""
_CANCELLATION = """,
           k.reason AS cancel_reason,
           :manager AND t.branch_id = :branch AND t.transaction_status = 'completed'
               -- When it was completed.
               AND (coalesce(a.reviewed_at, t.created_at) AT TIME ZONE 'Asia/Hebron')::date
                   = (now() AT TIME ZONE 'Asia/Hebron')::date AS can_cancel
"""
_CANCELLATION_JOINS = """
    LEFT JOIN transaction_cancellations k ON k.transaction_id = t.transaction_id
"""


def _view(db: Session) -> str:
    known = has_cancellations(db)
    return _VIEW.format(
        cancellation=_CANCELLATION if known else "",
        cancellation_joins=_CANCELLATION_JOINS if known else "",
    )


def _commit(db: Session, operation):
    try:
        return run_with_deadlock_retry(db, operation)
    except DBAPIError as error:
        db.rollback()
        sqlstate = getattr(error.orig, "sqlstate", None)
        message = error.orig.diag.message_primary if sqlstate else None
        if sqlstate == "42501":
            raise ExchangeForbidden from error
        if sqlstate == "FX404":
            raise ExchangeNotFound from error
        if sqlstate in ("FX409", "23505", "40P01"):
            raise ExchangeRefused(_REFUSALS.get(message, _CHANGED)) from error
        raise
    except Exception:
        db.rollback()
        raise


def _scope(actor: User) -> dict:
    return {
        "actor": actor.user_id,
        "manager": actor.role == "manager",
        "branch": actor.branch_id,
    }


def _get(db: Session, scope: dict, transaction_id: int) -> dict:
    act_as(db, scope["actor"])    # customers have row-level security
    row = db.execute(
        text(f"{_view(db)} AND t.transaction_id = :id"), {**scope, "id": transaction_id}
    ).mappings().one_or_none()
    if row is None:
        raise ExchangeNotFound
    return dict(row)


def list_exchanges(
    db: Session, *, actor: User, status: str | None, skip: int, limit: int
) -> list[dict]:
    """The actor's own exchanges and, for a manager, those of the branch."""
    act_as(db, actor.user_id)
    rows = db.execute(
        text(
            f"""{_view(db)} AND (CAST(:status AS text) IS NULL OR t.transaction_status = :status)
                ORDER BY t.transaction_id DESC OFFSET :skip LIMIT :limit"""
        ),
        {**_scope(actor), "status": status, "skip": skip, "limit": limit},
    )
    return [dict(row) for row in rows.mappings()]


def get_options(db: Session, *, actor: User) -> dict:
    return {
        "currencies": list_transfer_currencies(db, actor.user_id),
        "rates": exchange_rate_repository.list_exchange_rates(db),
        "approval_threshold_usd": db.scalar(
            text(
                """SELECT setting_value FROM system_settings
                   WHERE setting_key = 'exchange_approval_threshold_usd'"""
            )
        ),
    }


def create_exchange(
    db: Session, *, actor: User, data: ExchangeCreate, idempotency_key: UUID
) -> dict:
    """Completed at once, or pending when a manager has to approve it."""
    scope = _scope(actor)    # a retry starts with an empty session
    actor_id = scope["actor"]
    values = data.model_dump()
    request = {
        **values,
        "operation_type": OPERATION,
        "actor_id": actor_id,
        **{name: format(values[name].normalize(), "f")
           for name in ("base_amount", "quote_amount", "rate")},
    }

    def operation() -> int:
        _acquire_idempotency_lock(db, idempotency_key)
        existing = _check_idempotency_record(db, idempotency_key)
        if existing:
            _validate_idempotency_record(existing, request, actor_id, OPERATION)
            transaction_id = existing["response_body"]["transaction_id"]
            db.rollback()
            return transaction_id
        act_as(db, actor_id)
        transaction_id = db.scalar(
            text(
                """SELECT public.finex_api_create_exchange(
                       :operation, :category, :base_currency_id, :quote_currency_id,
                       :base_amount, :quote_amount, :rate, :customer_id, :notes)"""
            ),
            values,
        )
        _store_idempotency_record(
            db=db,
            idempotency_key=idempotency_key,
            operation_type=OPERATION,
            user_id=actor_id,
            resource_id=transaction_id,
            request_data=request,
            response_status=201,
            response_body={"transaction_id": transaction_id},
        )
        db.commit()
        return transaction_id

    return _get(db, scope, _commit(db, operation))


def decide_exchange(
    db: Session, *, actor: User, transaction_id: int, decision: str, notes: str | None
) -> dict:
    scope = _scope(actor)

    def operation() -> None:
        act_as(db, scope["actor"])
        db.execute(
            text("SELECT public.finex_api_decide_exchange(:id, :decision, :notes)"),
            {"id": transaction_id, "decision": decision, "notes": notes},
        )
        db.commit()

    _commit(db, operation)
    return _get(db, scope, transaction_id)


def cancel_exchange(db: Session, *, actor: User, transaction_id: int, reason: str) -> dict:
    """Takes a completed one back. Migration e6c4a9d1b735 has the rules; repeating the same
    request changes nothing."""
    scope = _scope(actor)
    cancel_transaction(db, "exchange", scope["actor"], transaction_id, reason)
    return _get(db, scope, transaction_id)
