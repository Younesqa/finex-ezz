import hashlib
import secrets
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.attendance_record import AttendanceRecord
from app.models.attendance_qr_token import AttendanceQrToken
from app.models.branch import Branch
from app.models.user import User
from app.models.user_audit_event import UserAuditEvent
from app.models.user_wage_history import UserWageHistory


class AttendanceConflict(Exception):
    pass


class AttendanceNotFound(Exception):
    pass


class AttendanceBranchUnavailable(Exception):
    pass


QR_PAYLOAD_PREFIX = "finex-attendance:"
ATTENDANCE_QR_TTL = timedelta(seconds=45)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def create_qr_code(db: Session, *, branch_id: int, actor: User) -> dict:
    if actor.role != "manager":
        raise AttendanceConflict("إصدار رمز الحضور متاح للمدير فقط.")
    branch = db.execute(
        select(Branch)
        .where(
            Branch.branch_id == branch_id,
            Branch.is_active.is_(True),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if branch is None:
        raise AttendanceBranchUnavailable

    now = datetime.now(timezone.utc)
    db.execute(
        delete(AttendanceQrToken).where(
            AttendanceQrToken.expires_at <= now
        )
    )
    token = secrets.token_urlsafe(32)
    expires_at = now + ATTENDANCE_QR_TTL
    db.add(
        AttendanceQrToken(
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            branch_id=branch.branch_id,
            created_by_user_id=actor.user_id,
            created_at=now,
            expires_at=expires_at,
        )
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return {
        "branch_id": branch.branch_id,
        "qr_payload": f"{QR_PAYLOAD_PREFIX}{token}",
        "expires_at": expires_at,
    }


def _record_response(db: Session, record: AttendanceRecord) -> dict:
    employee = db.get(User, record.user_id)
    if employee is None:
        raise AttendanceNotFound

    wage = db.execute(
        select(UserWageHistory.new_wage_ils)
        .where(
            UserWageHistory.user_id == record.user_id,
            UserWageHistory.effective_at <= _as_utc(record.checked_in_at),
        )
        .order_by(
            UserWageHistory.effective_at.desc(),
            UserWageHistory.history_id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()
    if wage is None:
        wage = employee.hourly_wage_ils
    earned = (
        (record.approved_hours * wage).quantize(Decimal("0.01"))
        if record.approved_hours is not None and wage is not None
        else None
    )

    return {
        "attendance_id": record.attendance_id,
        "user_id": record.user_id,
        "employee_number": record.user_id,
        "employee_name": employee.full_name,
        "branch_id": record.branch_id,
        "checked_in_at": record.checked_in_at,
        "checked_out_at": record.checked_out_at,
        "actual_hours": record.actual_hours,
        "approved_hours": record.approved_hours,
        "approved_by_user_id": record.approved_by_user_id,
        "approved_at": record.approved_at,
        "hourly_wage_ils": wage,
        "earned_ils": earned,
    }


def check_in(db: Session, *, user_id: int, qr_payload: str) -> dict:
    if not qr_payload.startswith(QR_PAYLOAD_PREFIX):
        raise AttendanceConflict("رمز QR غير صالح.")
    raw_token = qr_payload.removeprefix(QR_PAYLOAD_PREFIX)
    if len(raw_token) < 32 or len(raw_token) > 64:
        raise AttendanceConflict("رمز QR غير صالح.")
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    user = db.execute(
        select(User).where(User.user_id == user_id).with_for_update()
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise AttendanceConflict("الحساب غير نشط.")
    qr_token = db.execute(
        select(AttendanceQrToken).where(
            AttendanceQrToken.token_hash == token_hash,
            AttendanceQrToken.revoked_at.is_(None),
        )
    ).scalar_one_or_none()
    if (
        qr_token is None
        or _as_utc(qr_token.expires_at) <= datetime.now(timezone.utc)
    ):
        raise AttendanceConflict("رمز QR غير صالح أو منتهي الصلاحية.")
    if qr_token.branch_id != user.branch_id:
        raise AttendanceConflict("رمز QR لا يخص فرع الموظف.")
    branch = db.execute(
        select(Branch).where(
            Branch.branch_id == qr_token.branch_id,
            Branch.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if branch is None:
        raise AttendanceBranchUnavailable
    open_record = db.execute(
        select(AttendanceRecord).where(
            AttendanceRecord.user_id == user_id,
            AttendanceRecord.checked_out_at.is_(None),
        )
    ).scalar_one_or_none()
    if open_record is not None:
        raise AttendanceConflict("يوجد دوام مفتوح بالفعل.")

    record = AttendanceRecord(
        user_id=user.user_id,
        branch_id=qr_token.branch_id,
        checked_in_at=datetime.now(timezone.utc),
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except IntegrityError as error:
        db.rollback()
        raise AttendanceConflict("يوجد دوام مفتوح بالفعل.") from error
    except SQLAlchemyError:
        db.rollback()
        raise
    return _record_response(db, record)


def check_out(db: Session, user_id: int) -> dict:
    record = db.execute(
        select(AttendanceRecord)
        .where(
            AttendanceRecord.user_id == user_id,
            AttendanceRecord.checked_out_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if record is None:
        raise AttendanceConflict("لا يوجد دوام مفتوح لتسجيل الانصراف.")

    checked_out_at = datetime.now(timezone.utc)
    checked_in_at = _as_utc(record.checked_in_at)
    if checked_out_at <= checked_in_at:
        raise AttendanceConflict("وقت الانصراف يجب أن يأتي بعد تسجيل الدخول.")
    elapsed_hours = Decimal(
        str((checked_out_at - checked_in_at).total_seconds())
    ) / Decimal(3600)
    record.checked_out_at = checked_out_at
    record.actual_hours = elapsed_hours.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _record_response(db, record)


def approve(
    db: Session,
    *,
    attendance_id: int,
    approved_hours: Decimal,
    actor: User,
    ip_address: str | None,
) -> dict:
    record = db.execute(
        select(AttendanceRecord)
        .where(AttendanceRecord.attendance_id == attendance_id)
        .with_for_update()
    ).scalar_one_or_none()
    if record is None:
        raise AttendanceNotFound
    if record.checked_out_at is None:
        raise AttendanceConflict("لا يمكن اعتماد دوام لم يتم تسجيل الانصراف فيه.")

    previous_hours = record.approved_hours
    record.approved_hours = approved_hours
    record.approved_by_user_id = actor.user_id
    record.approved_at = datetime.now(timezone.utc)
    db.add(
        UserAuditEvent(
            event_type="attendance_hours_approved",
            actor_user_id=actor.user_id,
            target_user_id=record.user_id,
            branch_id=record.branch_id,
            ip_address=ip_address,
            changes={
                "attendance_id": record.attendance_id,
                "approved_hours": {
                    "old": (
                        format(previous_hours, "f")
                        if previous_hours is not None
                        else None
                    ),
                    "new": format(approved_hours, "f"),
                },
            },
        )
    )
    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise
    return _record_response(db, record)


def list_attendance(
    db: Session,
    *,
    from_date: date | None,
    to_date: date | None,
    branch_id: int | None = None,
    user_id: int | None = None,
) -> list[dict]:
    statement = select(AttendanceRecord)
    if branch_id is not None:
        statement = statement.where(AttendanceRecord.branch_id == branch_id)
    if user_id is not None:
        statement = statement.where(AttendanceRecord.user_id == user_id)
    date_conditions = []
    if from_date is not None:
        date_conditions.append(
            AttendanceRecord.checked_in_at
            >= datetime.combine(from_date, time.min, tzinfo=timezone.utc)
        )
    if to_date is not None:
        date_conditions.append(
            AttendanceRecord.checked_in_at
            < datetime.combine(
                to_date + timedelta(days=1),
                time.min,
                tzinfo=timezone.utc,
            )
        )
    if date_conditions:
        statement = statement.where(
            or_(
                AttendanceRecord.checked_out_at.is_(None),
                and_(*date_conditions),
            )
        )
    else:
        for condition in date_conditions:
            statement = statement.where(condition)
    records = db.execute(
        statement.order_by(
            AttendanceRecord.checked_in_at.desc(),
            AttendanceRecord.attendance_id.desc(),
        ).limit(200)
    ).scalars().all()
    return [_record_response(db, record) for record in records]
