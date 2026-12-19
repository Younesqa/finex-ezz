from datetime import datetime

from sqlalchemy import String, func, or_, select
from sqlalchemy.orm import aliased, Session

from app.models.branch import Branch
from app.models.customer import Customer
from app.models.beneficiary import Beneficiary
from app.models.currency import Currency
from app.models.transaction import Transaction
from app.models.transfer_detail import TransferDetail
from app.models.user import User


# =========================
# Customers
# =========================

def get_customer_by_id(
    db: Session,
    customer_id: int,
    *,
    for_update: bool = False,
) -> Customer | None:
    statement = select(Customer).where(
        Customer.customer_id == customer_id
    )

    if for_update:
        statement = statement.with_for_update()

    return db.execute(statement).scalar_one_or_none()


def list_customers(
    db: Session,
    *,
    search: str | None = None,
    branch_id: int | None = None,
    city: str | None = None,
    document_type: str | None = None,
    customer_status: str | None = None,
    is_active: bool | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[Customer]:
    statement = select(Customer)

    if search:
        term = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                Customer.full_name_ar.ilike(term),
                Customer.full_name_en.ilike(term),
                Customer.phone.ilike(term),
                Customer.document_number.ilike(term),
                Customer.customer_id.cast(String).ilike(term),
            )
        )

    if branch_id is not None:
        statement = statement.where(Customer.branch_id == branch_id)
    if city:
        statement = statement.where(Customer.city.ilike(f"%{city.strip()}%"))
    if document_type:
        statement = statement.where(Customer.document_type == document_type)
    if customer_status:
        statement = statement.where(Customer.customer_status == customer_status)
    if is_active is not None:
        statement = statement.where(Customer.is_active.is_(is_active))
    if created_from is not None:
        statement = statement.where(Customer.created_at >= created_from)
    if created_to is not None:
        statement = statement.where(Customer.created_at <= created_to)

    statement = (
        statement
        .order_by(Customer.customer_id.desc())
        .offset(skip)
        .limit(limit)
    )

    return db.execute(statement).scalars().all()


def customer_document_exists(
    db: Session,
    document_type: str,
    document_number: str,
) -> bool:
    statement = select(Customer.customer_id).where(
        Customer.document_type == document_type,
        func.upper(func.trim(Customer.document_number))
        == document_number.strip().upper(),
    )
    return db.execute(statement.limit(1)).scalar_one_or_none() is not None


def get_customer_statement_rows(
    db: Session,
    customer_id: int,
    *,
    from_datetime: datetime | None = None,
    to_datetime: datetime | None = None,
    transaction_type: str | None = None,
    currency_code: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[tuple]:
    from_currency = aliased(Currency)
    to_currency = aliased(Currency)
    linked_beneficiary_ids = select(Beneficiary.beneficiary_id).where(
        Beneficiary.customer_id == customer_id
    )
    statement = (
        select(
            Transaction,
            from_currency.currency_code,
            to_currency.currency_code,
            Branch.branch_name,
            User.full_name,
            TransferDetail.payout_status,
        )
        .join(from_currency, from_currency.currency_id == Transaction.from_currency_id)
        .join(to_currency, to_currency.currency_id == Transaction.to_currency_id)
        .join(Branch, Branch.branch_id == Transaction.branch_id)
        .join(User, User.user_id == Transaction.user_id)
        .outerjoin(
            TransferDetail,
            TransferDetail.transaction_id == Transaction.transaction_id,
        )
        .where(
            or_(
                Transaction.customer_id == customer_id,
                Transaction.beneficiary_id.in_(linked_beneficiary_ids),
            )
        )
    )

    if from_datetime is not None:
        statement = statement.where(Transaction.created_at >= from_datetime)
    if to_datetime is not None:
        statement = statement.where(Transaction.created_at <= to_datetime)
    if transaction_type:
        statement = statement.where(
            Transaction.transaction_type == transaction_type
        )
    if currency_code:
        statement = statement.where(
            or_(
                from_currency.currency_code == currency_code.upper(),
                to_currency.currency_code == currency_code.upper(),
            )
        )

    statement = (
        statement.order_by(
            Transaction.created_at.desc(),
            Transaction.transaction_id.desc(),
        )
        .offset(skip)
        .limit(limit + 1)
    )
    return list(db.execute(statement).all())


def create_customer(
    db: Session,
    customer: Customer,
) -> Customer:
    db.add(customer)
    db.flush()
    db.refresh(customer)
    return customer


def update_customer(
    db: Session,
    customer: Customer,
    values: dict,
) -> Customer:
    for field, value in values.items():
        setattr(customer, field, value)

    db.flush()
    db.refresh(customer)
    return customer


# =========================
# Beneficiaries
# =========================

def get_beneficiary_by_id(
    db: Session,
    beneficiary_id: int,
    *,
    customer_id: int | None = None,
    for_update: bool = False,
) -> Beneficiary | None:
    statement = select(Beneficiary).where(
        Beneficiary.beneficiary_id == beneficiary_id
    )

    if customer_id is not None:
        statement = statement.where(
            Beneficiary.customer_id == customer_id
        )

    if for_update:
        statement = statement.with_for_update()

    return db.execute(statement).scalar_one_or_none()


def list_customer_beneficiaries(
    db: Session,
    customer_id: int,
) -> list[Beneficiary]:
    statement = (
        select(Beneficiary)
        .where(Beneficiary.customer_id == customer_id)
        .order_by(Beneficiary.beneficiary_id.desc())
    )

    return db.execute(statement).scalars().all()


def create_beneficiary(
    db: Session,
    beneficiary: Beneficiary,
) -> Beneficiary:
    db.add(beneficiary)
    db.flush()
    db.refresh(beneficiary)
    return beneficiary


def update_beneficiary(
    db: Session,
    beneficiary: Beneficiary,
    values: dict,
) -> Beneficiary:
    for field, value in values.items():
        setattr(beneficiary, field, value)

    db.flush()
    db.refresh(beneficiary)
    return beneficiary
