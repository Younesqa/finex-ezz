import csv
from datetime import date, datetime, time, timezone
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.responses import FileResponse

from app.core.permissions import has_permission, require_permission
from app.db.session import get_db
from app.models.customer import Customer
from app.models.user import User
from app.schemas.customer import (
    BeneficiaryCreate,
    BeneficiaryResponse,
    BeneficiaryUpdate,
    CustomerStatus,
    CustomerCreate,
    CustomerDocumentCheck,
    CustomerDocumentCheckResponse,
    CustomerDocumentExtractionRequest,
    CustomerDocumentExtractionResponse,
    CustomerResponse,
    CustomerStatementResponse,
    CustomerStatusUpdate,
    CustomerUpdate,
    DocumentType,
)
from app.services import customer_service as service
from app.services.customer_document_ocr_service import (
    DocumentExtractionFailed,
    DocumentExtractionUnavailable,
    extract_customer_document as extract_customer_document_with_ai,
)
from app.services.customer_document_service import (
    InvalidCustomerDocument,
    customer_document_media_type,
    customer_document_path,
    decode_customer_document,
)


router = APIRouter(prefix="/customers", tags=["Customers"])


def _customer_response(customer: Customer, user: User) -> dict:
    response = CustomerResponse.model_validate(customer).model_dump(mode="json")
    if not has_permission(user, "view_customer_documents"):
        number = response["document_number"]
        response["document_number"] = (
            f"***{number[-4:]}" if number else None
        )
    return response


def _check_customer_branch(customer: Customer, user: User) -> None:
    if user.role != "manager" and customer.branch_id != user.branch_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )


def _statement(
    customer_id: int,
    *,
    from_date: date | None,
    to_date: date | None,
    transaction_type: str | None,
    currency: str | None,
    skip: int,
    limit: int,
    db: Session,
) -> dict:
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Start date must be on or before end date",
        )
    statement = service.get_customer_statement(
        db,
        customer_id,
        from_date=from_date,
        to_date=to_date,
        transaction_type=transaction_type,
        currency_code=currency,
        skip=skip,
        limit=limit,
    )
    if statement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    return statement


@router.post(
    "/extract-document",
    response_model=CustomerDocumentExtractionResponse,
    dependencies=[
        Depends(require_permission("manage_customers")),
        Depends(require_permission("view_customer_documents")),
    ],
)
def extract_customer_document(
    payload: CustomerDocumentExtractionRequest,
):
    try:
        image_bytes = decode_customer_document(payload.document_image_base64)
        return extract_customer_document_with_ai(
            payload.document_type,
            image_bytes,
        )
    except InvalidCustomerDocument as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except DocumentExtractionUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except DocumentExtractionFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post(
    "/check-document",
    response_model=CustomerDocumentCheckResponse,
    dependencies=[Depends(require_permission("manage_customers"))],
)
def check_customer_document(
    payload: CustomerDocumentCheck,
    db: Session = Depends(get_db),
):
    return {
        "exists": service.check_customer_document(
            db,
            payload.document_type,
            payload.document_number,
        )
    }


@router.get(
    "",
    response_model=list[CustomerResponse],
    dependencies=[Depends(require_permission("view_customers"))],
)
def get_customers(
    search: str | None = Query(default=None, max_length=100),
    branch_id: int | None = Query(default=None, gt=0),
    city: str | None = Query(default=None, max_length=100),
    document_type: DocumentType | None = None,
    customer_status: CustomerStatus | None = None,
    is_active: bool | None = None,
    created_from: date | None = Query(default=None, alias="from"),
    created_to: date | None = Query(default=None, alias="to"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    if (
        created_from is not None
        and created_to is not None
        and created_from > created_to
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Start date must be on or before end date",
        )
    if (
        current_user.role != "manager"
        and branch_id is not None
        and branch_id != current_user.branch_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only view customers from your branch",
        )
    effective_branch_id = (
        branch_id if current_user.role == "manager" else current_user.branch_id
    )
    created_from_datetime = (
        datetime.combine(created_from, time.min, tzinfo=timezone.utc)
        if created_from is not None
        else None
    )
    created_to_datetime = (
        datetime.combine(created_to, time.max, tzinfo=timezone.utc)
        if created_to is not None
        else None
    )
    customers = service.list_customers(
        db,
        search=search,
        branch_id=effective_branch_id,
        city=city,
        document_type=document_type,
        customer_status=customer_status,
        is_active=is_active,
        created_from=created_from_datetime,
        created_to=created_to_datetime,
        skip=skip,
        limit=limit,
    )
    return [_customer_response(customer, current_user) for customer in customers]


@router.post(
    "",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_permission("manage_customers")),
        Depends(require_permission("view_customer_documents")),
    ],
)
def create_customer(
    payload: CustomerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_customers")),
):
    try:
        customer = service.create_customer(
            db,
            payload,
            actor_user_id=current_user.user_id,
            branch_id=current_user.branch_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Customer data conflicts with database constraints",
        ) from exc
    return _customer_response(customer, current_user)


@router.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    dependencies=[Depends(require_permission("view_customers"))],
)
def get_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    return _customer_response(customer, current_user)


@router.get(
    "/{customer_id}/document",
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_customer_documents")),
    ],
)
def get_customer_document(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customer_documents")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    image_key = customer.document_image_path
    image_path = customer_document_path(image_key)
    if image_key is None or image_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer document image not found",
        )
    return FileResponse(
        image_path,
        media_type=customer_document_media_type(image_key),
        filename="customer-document",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch(
    "/{customer_id}",
    response_model=CustomerResponse,
    dependencies=[Depends(require_permission("manage_customers"))],
)
def update_customer(
    customer_id: int,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_customers")),
):
    if (
        payload.document_image_base64 is not None
        or payload.document_number is not None
        or payload.document_type is not None
    ) and not has_permission(current_user, "view_customer_documents"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may not update customer identity documents",
        )
    customer_before = service.get_customer(db, customer_id)
    if customer_before is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer_before, current_user)
    try:
        customer = service.update_customer(
            db,
            customer_id,
            payload,
            actor_user_id=current_user.user_id,
            branch_id=current_user.branch_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Customer data conflicts with database constraints",
        ) from exc
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    return _customer_response(customer, current_user)


@router.patch(
    "/{customer_id}/status",
    response_model=CustomerResponse,
    dependencies=[Depends(require_permission("manage_customers"))],
)
def update_customer_status(
    customer_id: int,
    payload: CustomerStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_customers")),
):
    existing = service.get_customer(db, customer_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(existing, current_user)
    customer = service.update_customer_status(
        db,
        customer_id,
        payload,
        actor_user_id=current_user.user_id,
        branch_id=current_user.branch_id,
    )
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    return _customer_response(customer, current_user)


@router.get(
    "/{customer_id}/statement",
    response_model=CustomerStatementResponse,
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_financial_reports")),
    ],
)
def get_customer_statement(
    customer_id: int,
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    transaction_type: str | None = Query(default=None, max_length=50),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    return _statement(
        customer_id,
        from_date=from_date,
        to_date=to_date,
        transaction_type=transaction_type,
        currency=currency,
        skip=skip,
        limit=limit,
        db=db,
    )


@router.get(
    "/{customer_id}/transactions",
    response_model=CustomerStatementResponse,
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_financial_reports")),
    ],
)
def get_customer_transactions(
    customer_id: int,
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    transaction_type: str | None = Query(default=None, max_length=50),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    return _statement(
        customer_id,
        from_date=from_date,
        to_date=to_date,
        transaction_type=transaction_type,
        currency=currency,
        skip=skip,
        limit=limit,
        db=db,
    )


@router.get(
    "/{customer_id}/statement/export",
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_financial_reports")),
    ],
)
def export_customer_statement(
    customer_id: int,
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    transaction_type: str | None = Query(default=None, max_length=50),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    statement_items = []
    offset = 0
    while True:
        statement = _statement(
            customer_id,
            from_date=from_date,
            to_date=to_date,
            transaction_type=transaction_type,
            currency=currency,
            skip=offset,
            limit=100,
            db=db,
        )
        statement_items.extend(statement["items"])
        if not statement["has_more"]:
            break
        offset += 100
        if offset >= 10_000:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Narrow the date range to export at most 10,000 rows",
            )
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Transaction ID",
            "Type",
            "Status",
            "Created at",
            "Amount",
            "From currency",
            "Converted amount",
            "To currency",
            "Exchange rate",
            "Transfer reference",
            "Payout status",
            "Branch",
            "Employee",
        ]
    )
    for item in statement_items:
        writer.writerow(
            [
                item["transaction_id"],
                item["transaction_type"],
                item["transaction_status"],
                item["created_at"],
                item["amount"],
                item["from_currency"],
                item["converted_amount"],
                item["to_currency"],
                item["exchange_rate"],
                item["transfer_reference"],
                item["payout_status"],
                item["branch_name"],
                item["employee_name"],
            ]
        )
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="customer-{customer_id}-statement.csv"'
            )
        },
    )


@router.get(
    "/{customer_id}/beneficiaries",
    response_model=list[BeneficiaryResponse],
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_customer_documents")),
    ],
)
def get_customer_beneficiaries(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    beneficiaries = service.list_beneficiaries(db, customer_id)
    if beneficiaries is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    return beneficiaries


@router.get(
    "/{customer_id}/beneficiaries/{beneficiary_id}",
    response_model=BeneficiaryResponse,
    dependencies=[
        Depends(require_permission("view_customers")),
        Depends(require_permission("view_customer_documents")),
    ],
)
def get_customer_beneficiary(
    customer_id: int,
    beneficiary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("view_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    beneficiary = service.get_beneficiary(db, customer_id, beneficiary_id)
    if beneficiary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Beneficiary not found for this customer",
        )
    return beneficiary


@router.post(
    "/{customer_id}/beneficiaries",
    response_model=BeneficiaryResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("manage_customers"))],
)
def create_customer_beneficiary(
    customer_id: int,
    payload: BeneficiaryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    if payload.customer_id != customer_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Customer ID in URL does not match request body",
        )
    try:
        return service.create_beneficiary(
            db,
            payload,
            actor_user_id=current_user.user_id,
            branch_id=current_user.branch_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Beneficiary data conflicts with database constraints",
        ) from exc


@router.patch(
    "/{customer_id}/beneficiaries/{beneficiary_id}",
    response_model=BeneficiaryResponse,
    dependencies=[Depends(require_permission("manage_customers"))],
)
def update_customer_beneficiary(
    customer_id: int,
    beneficiary_id: int,
    payload: BeneficiaryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_customers")),
):
    customer = service.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found",
        )
    _check_customer_branch(customer, current_user)
    try:
        beneficiary = service.update_beneficiary(
            db,
            customer_id,
            beneficiary_id,
            payload,
            actor_user_id=current_user.user_id,
            branch_id=current_user.branch_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Beneficiary data conflicts with database constraints",
        ) from exc
    if beneficiary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Beneficiary not found for this customer",
        )
    return beneficiary
