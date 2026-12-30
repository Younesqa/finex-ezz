from datetime import date, datetime, time, timezone

from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.customer import Customer
from app.models.beneficiary import Beneficiary
from app.repositories import customer_repository as repo
from app.schemas.customer import (
    CustomerStatusUpdate,
    normalize_document_number,
    validate_document,
)
from app.services.customer_document_service import (
    remove_customer_document_image,
    store_customer_document_image,
)


def _commit_keeping(db: Session, record: Customer | Beneficiary) -> None:
    """Commit, and let the caller read [record] as it was written.

    A commit ends the proof of act_as(), and reading an expired record again would find
    nothing. So the record leaves the session, with the values that were just refreshed.
    """
    db.expunge(record)
    db.commit()


def _validate_arabic_name(value: str | None) -> None:
    if value is None or not value.strip():
        raise ValueError("Arabic name is required")


def _validate_customer_document(
    document_type: str | None,
    document_number: str | None,
) -> None:
    if document_type is None or document_number is None:
        raise ValueError("Customer document type and number are required")

    validate_document(document_type, document_number)


def _validate_beneficiary_document(
    document_type: str | None,
    document_number: str | None,
) -> None:
    # The existing PostgreSQL CHECK permits either field to be NULL.
    if document_type is not None and document_number is not None:
        validate_document(document_type, document_number)


# Row-level security shows customers only to the user whom act_as() proves, so every
# function starts with it. The database writes the audit events (migration a4d8e2c6b193).


# =========================
# Customers
# =========================

def list_customers(
    db: Session,
    *,
    actor_user_id: int,
    branch_id: int,
    search: str | None = None,
    city: str | None = None,
    document_type: str | None = None,
    customer_status: str | None = None,
    is_active: bool | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[Customer]:
    act_as(db, actor_user_id)
    return repo.list_customers(
        db,
        search=search,
        branch_id=branch_id,
        city=city,
        document_type=document_type,
        customer_status=customer_status,
        is_active=is_active,
        created_from=created_from,
        created_to=created_to,
        skip=skip,
        limit=limit,
    )


def get_customer(
    db: Session, customer_id: int, *, actor_user_id: int, branch_id: int
) -> Customer | None:
    act_as(db, actor_user_id)
    return repo.get_customer_by_id(db, customer_id, branch_id=branch_id)


def check_customer_document(
    db: Session,
    document_type: str,
    document_number: str,
    *,
    actor_user_id: int,
    branch_id: int,
) -> bool:
    validate_document(document_type, document_number)
    act_as(db, actor_user_id)
    return repo.customer_document_exists(
        db,
        document_type,
        document_number,
        branch_id=branch_id,
    )


def create_customer(
    db: Session,
    data,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Customer:
    image_key: str | None = None
    try:
        act_as(db, actor_user_id)
        values = data.model_dump(exclude={"document_image_base64"})

        _validate_arabic_name(values["full_name_ar"])
        _validate_customer_document(
            values["document_type"],
            values["document_number"],
        )
        values["document_number"] = normalize_document_number(
            values["document_number"]
        )
        image_key = store_customer_document_image(
            data.document_image_base64,
        )
        values["document_image_path"] = image_key
        values["created_by_user_id"] = actor_user_id
        values["branch_id"] = branch_id
        values["is_active"] = True

        customer = Customer(**values)
        repo.create_customer(db, customer)

        _commit_keeping(db, customer)
        return customer

    except Exception:
        db.rollback()
        remove_customer_document_image(image_key)
        raise


def update_customer(
    db: Session,
    customer_id: int,
    data,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Customer | None:
    new_image_key: str | None = None
    old_image_key: str | None = None
    try:
        act_as(db, actor_user_id)
        customer = repo.get_customer_by_id(
            db,
            customer_id,
            branch_id=branch_id,
            for_update=True,
        )

        if customer is None:
            db.rollback()
            return None

        values = data.model_dump(
            exclude_unset=True,
            exclude={"document_image_base64"},
        )
        if "document_number" in values and values["document_number"] is not None:
            values["document_number"] = normalize_document_number(
                values["document_number"]
            )

        if "full_name_ar" in values:
            _validate_arabic_name(values["full_name_ar"])
        elif customer.full_name_ar is None:
            raise ValueError("Arabic name is required")

        document_type = values.get(
            "document_type",
            customer.document_type,
        )
        document_number = values.get(
            "document_number",
            customer.document_number,
        )

        _validate_customer_document(document_type, document_number)

        if data.document_image_base64 is not None:
            old_image_key = customer.document_image_path
            new_image_key = store_customer_document_image(
                data.document_image_base64,
            )
            values["document_image_path"] = new_image_key

        repo.update_customer(db, customer, values)

        _commit_keeping(db, customer)
        if old_image_key and old_image_key != new_image_key:
            remove_customer_document_image(old_image_key)
        return customer

    except Exception:
        db.rollback()
        remove_customer_document_image(new_image_key)
        raise


def update_customer_status(
    db: Session,
    customer_id: int,
    data: CustomerStatusUpdate,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Customer | None:
    act_as(db, actor_user_id)
    customer = repo.get_customer_by_id(
        db, customer_id, branch_id=branch_id, for_update=True
    )
    if customer is None:
        db.rollback()
        return None

    repo.update_customer(db, customer, {"is_active": data.is_active})
    _commit_keeping(db, customer)
    return customer


def get_customer_statement(
    db: Session,
    customer_id: int,
    *,
    actor_user_id: int,
    branch_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    transaction_type: str | None = None,
    currency_code: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict | None:
    act_as(db, actor_user_id)
    customer = repo.get_customer_by_id(db, customer_id, branch_id=branch_id)
    if customer is None:
        return None

    from_datetime = (
        datetime.combine(from_date, time.min, tzinfo=timezone.utc)
        if from_date is not None
        else None
    )
    to_datetime = (
        datetime.combine(to_date, time.max, tzinfo=timezone.utc)
        if to_date is not None
        else None
    )
    rows = repo.get_customer_statement_rows(
        db,
        customer_id,
        branch_id=branch_id,
        from_datetime=from_datetime,
        to_datetime=to_datetime,
        transaction_type=transaction_type,
        currency_code=currency_code,
        skip=skip,
        limit=limit,
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = []
    currencies = set()
    for (
        transaction,
        from_currency,
        to_currency,
        branch_name,
        employee_name,
        payout_status,
    ) in rows:
        currencies.update((from_currency, to_currency))
        items.append(
            {
                "transaction_id": transaction.transaction_id,
                "transaction_type": transaction.transaction_type,
                "transaction_status": transaction.transaction_status,
                "created_at": transaction.created_at,
                "amount": transaction.amount,
                "from_currency": from_currency,
                "converted_amount": transaction.converted_amount,
                "to_currency": to_currency,
                "exchange_rate": transaction.exchange_rate,
                "transfer_reference": transaction.transfer_reference,
                "payout_status": payout_status,
                "branch_name": branch_name,
                "employee_name": employee_name,
            }
        )
    return {
        "customer_id": customer.customer_id,
        "customer_name": customer.full_name_ar,
        "items": items,
        "skip": skip,
        "limit": limit,
        "has_more": has_more,
        "currencies": sorted(currencies),
    }


# =========================
# Beneficiaries
# =========================

def list_beneficiaries(
    db: Session,
    customer_id: int,
    *,
    actor_user_id: int,
    branch_id: int,
) -> list[Beneficiary] | None:
    act_as(db, actor_user_id)
    customer = repo.get_customer_by_id(db, customer_id, branch_id=branch_id)

    if customer is None:
        return None

    return repo.list_customer_beneficiaries(db, customer_id, branch_id=branch_id)


def get_beneficiary(
    db: Session,
    customer_id: int,
    beneficiary_id: int,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Beneficiary | None:
    act_as(db, actor_user_id)
    return repo.get_beneficiary_by_id(
        db,
        beneficiary_id,
        customer_id=customer_id,
        branch_id=branch_id,
    )


def create_beneficiary(
    db: Session,
    data,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Beneficiary:
    try:
        act_as(db, actor_user_id)
        values = data.model_dump()

        _validate_arabic_name(values["full_name_ar"])
        _validate_beneficiary_document(
            values.get("document_type"),
            values.get("document_number"),
        )

        customer = repo.get_customer_by_id(
            db,
            values["customer_id"],
            branch_id=branch_id,
        )

        if customer is None:
            raise ValueError("Customer not found")

        beneficiary = Beneficiary(**values)
        repo.create_beneficiary(db, beneficiary)

        _commit_keeping(db, beneficiary)
        return beneficiary

    except Exception:
        db.rollback()
        raise


def update_beneficiary(
    db: Session,
    customer_id: int,
    beneficiary_id: int,
    data,
    *,
    actor_user_id: int,
    branch_id: int,
) -> Beneficiary | None:
    try:
        act_as(db, actor_user_id)
        beneficiary = repo.get_beneficiary_by_id(
            db,
            beneficiary_id,
            customer_id=customer_id,
            branch_id=branch_id,
            for_update=True,
        )

        if beneficiary is None:
            db.rollback()
            return None

        values = data.model_dump(exclude_unset=True)

        if "full_name_ar" in values:
            _validate_arabic_name(values["full_name_ar"])

        document_type = values.get(
            "document_type",
            beneficiary.document_type,
        )
        document_number = values.get(
            "document_number",
            beneficiary.document_number,
        )

        _validate_beneficiary_document(
            document_type,
            document_number,
        )

        repo.update_beneficiary(db, beneficiary, values)

        _commit_keeping(db, beneficiary)
        return beneficiary

    except Exception:
        db.rollback()
        raise
