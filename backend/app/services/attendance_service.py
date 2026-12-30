"""Employee attendance: scans, own history and the branch manager's review.

The caller is always the signed-in user; no function takes a branch from a client.
The database enforces the core rules again (see migrations d8f4b6a1c357, e7a9c2d5f468 and
f2b8d4c6e913). Whatever changes a session locks its people first, in the order of their
ids, and the record second.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.attendance_event import AttendanceEvent
from app.models.attendance_record import AttendanceRecord
from app.models.branch import Branch
from app.models.user import User
from app.models.user_wage_history import UserWageHistory
from app.repositories.auth_repository import is_active_manager, lock_users
from app.services.attendance_qr_service import authentic_window, qr_window


ATTENDANCE_TIMEZONE = ZoneInfo("Asia/Hebron")
MIN_SCAN_INTERVAL = timedelta(minutes=2)
MAX_SESSION = timedelta(hours=16)


class AttendanceConflict(Exception):
    """A business rule refused the operation; the message is for the user."""


class AttendanceForbidden(Exception):
    pass


class AttendanceNotFound(Exception):
    pass


def server_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _hours_between(start: datetime, end: datetime) -> Decimal:
    seconds = Decimal(str((_as_utc(end) - _as_utc(start)).total_seconds()))
    return (seconds / 3600).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# The wage in force at check-in. Approval freezes it in the record.
_wage_at_check_in = (
    select(UserWageHistory.new_wage_ils)
    .where(
        UserWageHistory.user_id == AttendanceRecord.user_id,
        UserWageHistory.effective_at <= AttendanceRecord.checked_in_at,
    )
    .order_by(UserWageHistory.effective_at.desc(), UserWageHistory.history_id.desc())
    .limit(1)
    .correlate(AttendanceRecord)
    .scalar_subquery()
)


def _responses(db: Session, statement) -> list[dict]:
    """[statement] narrows the join of records and employees."""
    return [
        {
            "attendance_id": record.attendance_id,
            "user_id": record.user_id,
            "employee_number": record.user_id,
            "employee_name": name,
            "branch_id": record.branch_id,
            "checked_in_at": _as_utc(record.checked_in_at),
            "checked_out_at": record.checked_out_at and _as_utc(record.checked_out_at),
            "status": record.status,
            "approval_status": record.approval_status,
            "actual_hours": record.actual_hours,
            "approved_hours": record.approved_hours,
            "approved_by_user_id": record.approved_by_user_id,
            "approved_at": record.approved_at and _as_utc(record.approved_at),
            "hourly_wage_ils": (
                wage if record.approved_hours is None else record.hourly_rate
            ),
            "earned_ils": record.pay_amount,
        }
        for record, name, wage in db.execute(statement)
    ]


def _record_query():
    return select(AttendanceRecord, User.full_name, _wage_at_check_in).join(
        User, User.user_id == AttendanceRecord.user_id
    )


def _response(db: Session, attendance_id: int) -> dict:
    return _responses(
        db, _record_query().where(AttendanceRecord.attendance_id == attendance_id)
    )[0]


def _flag_overdue(db: Session, *conditions) -> bool:
    """Send open sessions of more than 16 hours to review. They are never closed here.

    There is no scheduler, so the lists, the status and the review call this first. A
    row that another request holds is skipped; that request or the next one flags it.
    Returns whether anything changed; the caller commits.
    """
    overdue = (
        select(AttendanceRecord.attendance_id)
        .where(
            AttendanceRecord.status == "open",
            AttendanceRecord.checked_in_at < server_now() - MAX_SESSION,
            *conditions,
        )
        .with_for_update(skip_locked=True)
    )
    result = db.execute(
        update(AttendanceRecord)
        .where(AttendanceRecord.attendance_id.in_(overdue))
        .values(status="needs_review")
        .execution_options(synchronize_session=False)
    )
    return result.rowcount > 0


def flag_overdue_in_branch(db: Session, branch_id: int) -> None:
    if _flag_overdue(db, AttendanceRecord.branch_id == branch_id):
        db.commit()


def _has_session_under_review(db: Session, user_id: int) -> bool:
    return db.scalar(
        select(AttendanceRecord.attendance_id)
        .where(
            AttendanceRecord.user_id == user_id,
            AttendanceRecord.status == "needs_review",
        )
        .limit(1)
    ) is not None


def scan(
    db: Session, *, user_id: int, qr_payload: str, client_request_id: UUID
) -> dict:
    """Check the employee in, or out of the open session."""
    window = authentic_window(qr_payload)
    if window is None:
        raise AttendanceConflict("رمز QR غير صالح.")

    # Scans and reviews of one employee run one after another; the rest of the
    # transaction reads what the last one left.
    user = lock_users(db, user_id).get(user_id)
    if user is None or not user.is_active or user.role != "employee":
        raise AttendanceForbidden("تسجيل الحضور متاح للموظفين النشطين فقط.")

    # A repeated request gets the first answer, even after the code expired.
    earlier = db.scalar(
        select(AttendanceEvent).where(
            AttendanceEvent.client_request_id == client_request_id
        )
    )
    if earlier is not None:
        if earlier.user_id != user.user_id or earlier.qr_window != window:
            raise AttendanceConflict("معرّف الطلب مستخدم لعملية أخرى.")
        return _scan_result(db, earlier, replayed=True)

    now = server_now()
    if window != qr_window(now):
        raise AttendanceConflict("انتهت صلاحية رمز QR. امسح الرمز المعروض حالياً.")

    last_scan = db.scalar(
        select(func.max(AttendanceEvent.occurred_at)).where(
            AttendanceEvent.user_id == user.user_id
        )
    )
    if last_scan is not None and now - _as_utc(last_scan) < MIN_SCAN_INTERVAL:
        raise AttendanceConflict("يجب مرور دقيقتين على الأقل بين عمليتي المسح.")

    if not db.scalar(
        select(Branch.is_active).where(Branch.branch_id == user.branch_id)
    ):
        raise AttendanceConflict("فرع الموظف غير نشط.")

    record = db.scalar(
        select(AttendanceRecord)
        .where(
            AttendanceRecord.user_id == user.user_id,
            AttendanceRecord.status == "open",
        )
        .with_for_update()
    )
    if record is not None and now - _as_utc(record.checked_in_at) > MAX_SESSION:
        record.status = "needs_review"
        db.flush()
        record = None

    if record is None:
        event_type = "check_in"
        record = AttendanceRecord(
            user_id=user.user_id, branch_id=user.branch_id, checked_in_at=now
        )
        db.add(record)
    else:
        event_type = "check_out"
        if now <= _as_utc(record.checked_in_at):
            raise AttendanceConflict("وقت الانصراف يجب أن يأتي بعد وقت الحضور.")
        record.checked_out_at = now
        record.actual_hours = _hours_between(record.checked_in_at, now)
        record.status = "closed"
    db.flush()

    event = AttendanceEvent(
        attendance_record_id=record.attendance_id,
        user_id=record.user_id,
        branch_id=record.branch_id,
        event_type=event_type,
        occurred_at=now,
        qr_window=window,
        client_request_id=client_request_id,
    )
    db.add(event)
    db.commit()
    return _scan_result(db, event, replayed=False)


def _scan_result(db: Session, event: AttendanceEvent, *, replayed: bool) -> dict:
    return {
        "event_type": event.event_type,
        "occurred_at": _as_utc(event.occurred_at),
        "replayed": replayed,
        "has_session_under_review": _has_session_under_review(db, event.user_id),
        "attendance": _response(db, event.attendance_record_id),
    }


def current_status(db: Session, *, user_id: int) -> dict:
    if _flag_overdue(db, AttendanceRecord.user_id == user_id):
        db.commit()
    sessions = _responses(
        db,
        _record_query().where(
            AttendanceRecord.user_id == user_id,
            AttendanceRecord.status == "open",
        ),
    )
    return {
        "open_session": sessions[0] if sessions else None,
        "has_session_under_review": _has_session_under_review(db, user_id),
    }


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=ATTENDANCE_TIMEZONE).astimezone(
        timezone.utc
    )


def _list(
    db: Session,
    *conditions,
    from_date: date | None,
    to_date: date | None,
    skip: int,
    limit: int,
) -> list[dict]:
    """A session belongs to the local day of its check-in. Sessions without a
    check-out are listed whatever the dates, because they still need attention."""
    dates = []
    if from_date is not None:
        dates.append(AttendanceRecord.checked_in_at >= _local_midnight(from_date))
    if to_date is not None:
        dates.append(
            AttendanceRecord.checked_in_at
            < _local_midnight(to_date + timedelta(days=1))
        )
    statement = _record_query().where(*conditions)
    if dates:
        statement = statement.where(
            or_(AttendanceRecord.checked_out_at.is_(None), and_(*dates))
        )
    return _responses(
        db,
        statement.order_by(
            AttendanceRecord.checked_in_at.desc(),
            AttendanceRecord.attendance_id.desc(),
        )
        .offset(skip)
        .limit(limit),
    )


def list_own(db: Session, *, user_id: int, **page) -> list[dict]:
    own = AttendanceRecord.user_id == user_id
    if _flag_overdue(db, own):
        db.commit()
    return _list(db, own, **page)


def list_branch(
    db: Session,
    *,
    actor: User,
    branch_id: int | None,
    user_id: int | None,
    status: str | None,
    **page,
) -> list[dict]:
    if branch_id is not None and branch_id != actor.branch_id:
        raise AttendanceForbidden("يمكنك عرض حضور فرعك فقط.")
    conditions = [AttendanceRecord.branch_id == actor.branch_id]
    if _flag_overdue(db, *conditions):
        db.commit()
    if user_id is not None:
        conditions.append(AttendanceRecord.user_id == user_id)
    if status is not None:
        conditions.append(AttendanceRecord.status == status)
    return _list(db, *conditions, **page)


def _record_to_review(
    db: Session, *, actor: User, attendance_id: int
) -> AttendanceRecord:
    """The locked record, if the manager may review it. A record of another branch is
    "not found", which tells nothing about it."""
    # The employee and the branch of a record never change.
    user_id = db.scalar(
        select(AttendanceRecord.user_id).where(
            AttendanceRecord.attendance_id == attendance_id,
            AttendanceRecord.branch_id == actor.branch_id,
        )
    )
    if user_id is None:
        raise AttendanceNotFound
    if user_id == actor.user_id:
        raise AttendanceForbidden("لا يمكنك مراجعة سجل حضورك.")
    act_as(db, actor.user_id)
    # The manager may have been moved, demoted or deactivated since the sign-in check.
    branch_id = actor.branch_id
    manager = lock_users(db, user_id, actor.user_id).get(actor.user_id)
    if not is_active_manager(manager):
        raise AttendanceForbidden("لا تملك صلاحية تنفيذ هذه العملية.")
    if manager.branch_id != branch_id:
        raise AttendanceNotFound
    _flag_overdue(db, AttendanceRecord.attendance_id == attendance_id)
    return db.scalars(
        select(AttendanceRecord)
        .where(AttendanceRecord.attendance_id == attendance_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def _call(db: Session, function: str, **arguments) -> None:
    """Run a review function of the database, which also writes the audit event."""
    parameters = ", ".join(
        f"p_{name} => CAST(:{name} AS {_ARGUMENT_TYPES[name]})" for name in arguments
    )
    db.execute(text(f"SELECT public.{function}({parameters})"), arguments)


_ARGUMENT_TYPES = {
    "attendance_id": "integer",
    "approved_hours": "numeric",
    "expected_approved_at": "timestamptz",
    "checked_in_at": "timestamptz",
    "checked_out_at": "timestamptz",
    "reason": "text",
    "ip_address": "text",
}


def approve(
    db: Session,
    *,
    attendance_id: int,
    approved_hours: Decimal,
    actor: User,
    ip_address: str | None,
    reason: str | None = None,
    expected_approved_at: datetime | None = None,
) -> dict:
    """Approve the hours of a closed session, or change hours that are approved.

    A change needs a reason and the [expected_approved_at] that the manager saw. The wage
    frozen by the first approval stays.
    """
    record = _record_to_review(db, actor=actor, attendance_id=attendance_id)
    if record.status != "closed":
        raise AttendanceConflict("لا يمكن اعتماد دوام لم يتم تسجيل الانصراف فيه.")
    if record.approved_hours is not None:
        if reason is None or expected_approved_at is None:
            raise AttendanceConflict(
                "ساعات هذا الدوام معتمدة. لتعديلها حدّث البيانات وأدخل سبب التعديل."
            )
        if approved_hours == record.approved_hours:
            raise AttendanceConflict("الساعات المدخلة مطابقة للساعات المعتمدة.")
    if expected_approved_at != (record.approved_at and _as_utc(record.approved_at)):
        raise AttendanceConflict(
            "عدّل مدير آخر اعتماد هذا الدوام. حدّث البيانات وراجعها قبل المتابعة."
        )
    if record.actual_hours is None or record.actual_hours != _hours_between(
        record.checked_in_at, record.checked_out_at
    ):
        raise AttendanceConflict(
            "الساعات المسجلة مفقودة أو لا تطابق أوقات الدوام. صحّح الأوقات أولاً."
        )
    if approved_hours > record.actual_hours:
        raise AttendanceConflict(
            "لا يمكن أن تتجاوز الساعات المعتمدة الساعات المسجلة."
        )
    wage = record.hourly_rate
    if wage is None:
        wage = db.scalar(
            select(_wage_at_check_in).where(
                AttendanceRecord.attendance_id == attendance_id
            )
        )
    if wage is None or wage <= 0:
        raise AttendanceConflict(
            "لا يمكن اعتماد الدوام: لا يوجد أجر ساعة أكبر من صفر للموظف وقت الحضور."
        )

    _call(
        db,
        "finex_api_review_attendance_hours",
        attendance_id=attendance_id,
        approved_hours=approved_hours,
        reason=reason,
        expected_approved_at=expected_approved_at,
        ip_address=ip_address,
    )
    db.commit()
    return _response(db, attendance_id)


def correct_times(
    db: Session,
    *,
    attendance_id: int,
    checked_in_at: datetime | None,
    checked_out_at: datetime | None,
    reason: str,
    actor: User,
    ip_address: str | None,
) -> dict:
    """Correct a closed session, or close one under review, before its approval.

    A time that is not given stays as recorded. The scans in attendance_events keep the
    original times.
    """
    record = _record_to_review(db, actor=actor, attendance_id=attendance_id)
    if record.status == "open":
        raise AttendanceConflict("لا يمكن تصحيح دوام ما زال مفتوحاً.")
    if record.approved_hours is not None:
        raise AttendanceConflict("لا يمكن تصحيح دوام تم اعتماد ساعاته.")

    old_in = _as_utc(record.checked_in_at)
    old_out = record.checked_out_at and _as_utc(record.checked_out_at)
    new_in, new_out = checked_in_at or old_in, checked_out_at or old_out
    if new_out is None:
        raise AttendanceConflict("يجب تحديد وقت الانصراف لإغلاق هذا الدوام.")
    if (new_in, new_out) == (old_in, old_out):
        raise AttendanceConflict("الأوقات المدخلة مطابقة للأوقات المسجلة.")
    if new_in >= new_out:
        raise AttendanceConflict("وقت الانصراف يجب أن يكون بعد وقت الحضور.")
    if new_out > server_now():
        raise AttendanceConflict("لا يمكن إدخال وقت في المستقبل.")
    overlapping = db.scalar(
        select(AttendanceRecord.attendance_id)
        .where(
            AttendanceRecord.user_id == record.user_id,
            AttendanceRecord.attendance_id != record.attendance_id,
            AttendanceRecord.checked_in_at < new_out,
            or_(
                AttendanceRecord.checked_out_at.is_(None),
                AttendanceRecord.checked_out_at > new_in,
            ),
        )
        .limit(1)
    )
    if overlapping is not None:
        raise AttendanceConflict(
            "الوقت يتداخل مع دوام آخر للموظف. إن كان الدوام الآخر بلا انصراف فصحّحه أولاً."
        )

    _call(
        db,
        "finex_api_correct_attendance",
        attendance_id=attendance_id,
        checked_in_at=new_in,
        checked_out_at=new_out,
        reason=reason,
        ip_address=ip_address,
    )
    db.commit()
    return _response(db, attendance_id)
