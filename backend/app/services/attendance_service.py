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

from sqlalchemy import and_, func, inspect, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.attendance_closing_time import AttendanceClosingTime
from app.models.attendance_event import AttendanceEvent
from app.models.attendance_record import AttendanceRecord
from app.models.branch import Branch
from app.models.user import User
from app.models.user_wage_history import UserWageHistory
from app.repositories.auth_repository import is_active_manager, lock_users
from app.services.attendance_qr_service import authentic_window, is_current


ATTENDANCE_TIMEZONE = ZoneInfo("Asia/Hebron")
MIN_SCAN_INTERVAL = timedelta(minutes=2)
MAX_SESSION = timedelta(hours=16)
# A scan this soon after the closing time is a late check-out, not a new session.
LATE_CHECK_OUT = timedelta(hours=3)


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


def _closing_after(moment: datetime, closes_at: time | None) -> datetime | None:
    """The closing time that ends a session which began at [moment]. None if it comes only
    after MAX_SESSION: a manager reviews such a session."""
    if closes_at is None:
        return None
    local = _as_utc(moment).astimezone(ATTENDANCE_TIMEZONE)
    day = local.date()
    if local.time() >= closes_at:
        day += timedelta(days=1)
    end = datetime.combine(day, closes_at, tzinfo=ATTENDANCE_TIMEZONE).astimezone(
        timezone.utc
    )
    return end if end - _as_utc(moment) <= MAX_SESSION else None


def _has_closing_times(db: Session) -> bool:
    """Attendance also works on a database without migration c2e8a6d4f917."""
    return inspect(db.connection()).has_table(AttendanceClosingTime.__tablename__)


def closing_time(db: Session, branch_id: int) -> time | None:
    if not _has_closing_times(db):
        return None
    return db.scalar(
        select(AttendanceClosingTime.closes_at).where(
            AttendanceClosingTime.branch_id == branch_id
        )
    )


def _end_at(record: AttendanceRecord, moment: datetime) -> None:
    record.checked_out_at = moment
    record.actual_hours = _hours_between(record.checked_in_at, moment)
    record.status = "closed"


def _settle(db: Session, *conditions) -> bool:
    """End the open sessions whose closing time has passed, then flag the overdue ones.

    Returns whether anything changed; the caller commits.
    """
    if not _has_closing_times(db):
        return _flag_overdue(db, *conditions)
    now = server_now()
    ended = False
    for record, closes_at in db.execute(
        select(AttendanceRecord, AttendanceClosingTime.closes_at)
        .join(
            AttendanceClosingTime,
            AttendanceClosingTime.branch_id == AttendanceRecord.branch_id,
        )
        .where(AttendanceRecord.status == "open", *conditions)
        .with_for_update(of=AttendanceRecord, skip_locked=True)
        .execution_options(populate_existing=True)
    ).all():
        end = _closing_after(record.checked_in_at, closes_at)
        if end is not None and end <= now:
            _end_at(record, end)
            ended = True
    db.flush()
    return _flag_overdue(db, *conditions) or ended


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
    if _settle(db, AttendanceRecord.branch_id == branch_id):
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


def _require_may_scan(db: Session, user: User, now: datetime) -> None:
    """Not too soon after the last scan, and only in an active branch."""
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


def _session_to_end(
    db: Session, user: User, now: datetime
) -> AttendanceRecord | None:
    """The session that this scan checks out of, or None if it is a check-in."""
    record = _late_check_out(db, user, now)
    if record is None:
        record = db.scalar(
            select(AttendanceRecord)
            .where(
                AttendanceRecord.user_id == user.user_id,
                AttendanceRecord.status == "open",
            )
            .with_for_update()
        )
    if record is not None and now - _as_utc(record.checked_in_at) > MAX_SESSION:
        # Too long to be true: a manager has to look at it.
        record.status = "needs_review"
        db.flush()
        return None
    return record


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
    if not is_current(window, now):
        raise AttendanceConflict("انتهت صلاحية رمز QR. امسح الرمز المعروض حالياً.")

    _require_may_scan(db, user, now)
    record = _session_to_end(db, user, now)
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
        if record.status == "open":
            _end_at(record, now)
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


def _late_check_out(
    db: Session, user: User, now: datetime
) -> AttendanceRecord | None:
    """The session that ended by itself at the closing time shortly before this scan, if
    the employee did not check out of it yet. The scan is kept; the hours stay."""
    _settle(db, AttendanceRecord.user_id == user.user_id)
    record = db.scalar(
        select(AttendanceRecord)
        .where(
            AttendanceRecord.user_id == user.user_id,
            AttendanceRecord.status != "needs_review",
        )
        .order_by(AttendanceRecord.checked_in_at.desc())
        .limit(1)
        .with_for_update()
    )
    if record is None or record.status != "closed":
        return None
    end = _as_utc(record.checked_out_at)
    by_itself = end == _closing_after(
        record.checked_in_at, closing_time(db, record.branch_id)
    )
    if not by_itself or now - end > LATE_CHECK_OUT or db.scalar(
        select(AttendanceEvent.event_id).where(
            AttendanceEvent.attendance_record_id == record.attendance_id,
            AttendanceEvent.event_type == "check_out",
        )
    ):
        return None
    return record


def _scan_result(db: Session, event: AttendanceEvent, *, replayed: bool) -> dict:
    return {
        "event_type": event.event_type,
        "occurred_at": _as_utc(event.occurred_at),
        "replayed": replayed,
        "has_session_under_review": _has_session_under_review(db, event.user_id),
        "attendance": _response(db, event.attendance_record_id),
    }


def current_status(db: Session, *, user_id: int) -> dict:
    if _settle(db, AttendanceRecord.user_id == user_id):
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
        "ends_at": _closing_after(
            sessions[0]["checked_in_at"], closing_time(db, sessions[0]["branch_id"])
        ) if sessions else None,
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
    if _settle(db, own):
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
    if _settle(db, *conditions):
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
    _settle(db, AttendanceRecord.attendance_id == attendance_id)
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


def set_closing_time(db: Session, *, actor: User, closes_at: time | None) -> time | None:
    """The new time holds at once: a session that is open past it ends at it."""
    # What the old time has ended already stays so.
    _settle(db, AttendanceRecord.branch_id == actor.branch_id)
    act_as(db, actor.user_id)
    db.execute(
        text("SELECT public.finex_api_set_closing_time(CAST(:closes_at AS time))"),
        {"closes_at": closes_at},
    )
    db.commit()
    return closing_time(db, actor.branch_id)


def _pay(hours: Decimal, wage: Decimal) -> Decimal:
    return (hours * wage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _payroll_period(year: int, month: int | None) -> tuple[date, date]:
    """The first day of the month, or of the year, and the first day after it."""
    if month is None:
        return date(year, 1, 1), date(year + 1, 1, 1)
    if month == 12:
        return date(year, 12, 1), date(year + 1, 1, 1)
    return date(year, month, 1), date(year, month + 1, 1)


def _empty_payroll_row(user: User, branch_id: int) -> dict:
    """An employee before any session is counted."""
    zero = Decimal("0.00")
    return {
        "user_id": user.user_id,
        "full_name": user.full_name,
        "is_active": user.is_active,
        "hourly_wage_ils": user.hourly_wage_ils if user.branch_id == branch_id else None,
        "sessions": 0, "under_review": 0, "without_wage": 0, "is_working": False,
        "approved_hours": zero, "pending_hours": zero,
        "approved_pay": zero, "pending_pay": zero,
    }


def _add_to_payroll(
    person: dict,
    record: AttendanceRecord,
    wage: Decimal | None,
    *,
    now: datetime,
    closes_at: time | None,
) -> None:
    """Count one session in the row of its employee."""
    person["sessions"] += 1
    if record.status == "needs_review":
        person["under_review"] += 1
        return

    if record.approved_hours is not None:
        person["approved_hours"] += record.approved_hours
        if record.pay_amount is None:
            person["without_wage"] += 1
        else:
            person["approved_pay"] += record.pay_amount
        return

    hours = record.actual_hours
    if record.status == "open":
        person["is_working"] = True
        # It may be past the closing time if another request held it until now.
        end = _closing_after(record.checked_in_at, closes_at)
        until = min(now, end) if end else now
        hours = max(_hours_between(record.checked_in_at, until), Decimal("0.00"))
    elif hours is None:
        hours = _hours_between(record.checked_in_at, record.checked_out_at)
    person["pending_hours"] += hours
    if not wage:
        person["without_wage"] += 1
    else:
        person["pending_pay"] += _pay(hours, wage)


def payroll(db: Session, *, actor: User, year: int, month: int | None) -> dict:
    """What the hours in the manager's branch cost in a month or a year, until now.

    Approved hours count as approved; the others as recorded, with the wage in force at the
    check-in. An open session counts until now. One under review has no hours yet.
    """
    branch_id = actor.branch_id
    if _settle(db, AttendanceRecord.branch_id == branch_id):
        db.commit()
    now = server_now()
    first_day, day_after = _payroll_period(year, month)
    sessions_of_the_period = and_(
        AttendanceRecord.branch_id == branch_id,
        AttendanceRecord.checked_in_at >= _local_midnight(first_day),
        AttendanceRecord.checked_in_at < _local_midnight(day_after),
    )
    closes_at = closing_time(db, branch_id)

    # The employees of the branch, and others who worked in it then.
    people = {
        user.user_id: _empty_payroll_row(user, branch_id)
        for user in db.scalars(
            select(User).where(
                or_(
                    and_(User.branch_id == branch_id, User.role == "employee",
                         User.is_active),
                    User.user_id.in_(
                        select(AttendanceRecord.user_id).where(sessions_of_the_period)
                    ),
                )
            ).order_by(User.full_name, User.user_id)
        )
    }
    for record, _, wage in db.execute(
        _record_query().where(sessions_of_the_period)
    ):
        person = people.get(record.user_id)
        if person is None:  # Scanned for the first time just now.
            continue
        _add_to_payroll(person, record, wage, now=now, closes_at=closes_at)
    employees = [
        {**person, "total_pay": person["approved_pay"] + person["pending_pay"]}
        for person in people.values()
    ]
    return {
        "year": year,
        "month": month,
        "closes_at": closes_at,
        "employees": employees,
        **{
            key: sum((person[key] for person in employees), Decimal("0.00"))
            for key in ("approved_hours", "pending_hours", "approved_pay", "pending_pay",
                        "total_pay")
        },
    }
