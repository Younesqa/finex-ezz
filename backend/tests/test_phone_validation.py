"""Every schema and endpoint that accepts a phone number enforces its rule."""

import base64
import importlib
import pkgutil
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
import app.schemas
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app as api
from app.schemas.branch import BranchCreate, BranchUpdate
from app.schemas.customer import (
    BeneficiaryCreate,
    BeneficiaryUpdate,
    CustomerCreate,
    CustomerUpdate,
)
from app.models.beneficiary import Beneficiary
from app.models.branch import Branch
from app.models.customer import Customer
from app.models.user import User
from app.schemas.phone import (
    LANDLINE_PATTERN,
    MOBILE_MESSAGE,
    MOBILE_OR_LANDLINE_MESSAGE,
    MOBILE_PATTERN,
    LandlinePhone,
)
from app.schemas.system_settings import SystemSettingsUpdate
from app.schemas.user import UserCreate, UserUpdate


VALID = "0591234567"
INVALID = [
    "",
    "059123456",
    "05912345678",
    "591234567",
    "0691234567",
    "+970591234567",
    "00970591234567",
    "05 91234567",
    " 0591234567",
    "0591234567 ",
    "0591234567\n",
    "059-123456",
    "AB91234567",
    "059123456a",
    "٠٥٩١٢٣٤٥٦٧",
    591234567,
]
LANDLINES = ["022345678", "042345678", "082345678", "092345678"]
INVALID_LANDLINES = [
    "",
    "02234567",
    "0223456789",
    "22345678",
    "012345678",
    "032345678",
    "052345678",
    "+97022345678",
    "02 2345678",
    "02-2345678",
    "0223456AB",
    "٠٢٢٣٤٥٦٧٨",
]

CUSTOMER = {
    "full_name_ar": "أحمد محمد",
    "document_type": "palestinian_id",
    "document_number": "123456789",
    "document_image_base64": "aGVsbG8=",
}
EMPLOYEE = {
    "full_name_ar": "عز الموظف",
    "identity_number": "123456789",
    "id_image_base64": "aGVsbG8=",
    "address": "Hebron",
    "branch_id": 1,
    "username": "ezz.employee",
    "initial_password": "SecureInitialPass123",
    "hourly_wage_ils": "10.00",
}
SCHEMAS = {
    CustomerCreate: CUSTOMER,
    CustomerUpdate: {},
    BeneficiaryCreate: {"customer_id": 1, "full_name_ar": "محمد"},
    BeneficiaryUpdate: {},
    UserCreate: EMPLOYEE,
    UserUpdate: {},
    BranchCreate: {"branch_name": "North", "location": "Main Street"},
    BranchUpdate: {},
}
LANDLINE_SCHEMAS = {BranchCreate, BranchUpdate}
ENDPOINTS = [
    ("POST", "/customers", CustomerCreate),
    ("PATCH", "/customers/1", CustomerUpdate),
    ("POST", "/customers/1/beneficiaries", BeneficiaryCreate),
    ("PATCH", "/customers/1/beneficiaries/1", BeneficiaryUpdate),
    ("POST", "/api/customers", CustomerCreate),
    ("PATCH", "/api/customers/1", CustomerUpdate),
    ("POST", "/api/customers/1/beneficiaries", BeneficiaryCreate),
    ("PATCH", "/api/customers/1/beneficiaries/1", BeneficiaryUpdate),
    ("POST", "/api/users", UserCreate),
    ("PATCH", "/api/users/1", UserUpdate),
    ("POST", "/api/branches", BranchCreate),
    ("PATCH", "/api/branches/1", BranchUpdate),
]


@pytest.mark.parametrize("schema", SCHEMAS, ids=lambda schema: schema.__name__)
def test_schema_accepts_a_valid_number_unchanged(schema):
    assert schema(**SCHEMAS[schema], phone=VALID).phone == VALID


@pytest.mark.parametrize("phone", INVALID, ids=repr)
@pytest.mark.parametrize("schema", SCHEMAS, ids=lambda schema: schema.__name__)
def test_schema_refuses_an_invalid_number(schema, phone):
    with pytest.raises(ValidationError) as error:
        schema(**SCHEMAS[schema], phone=phone)
    assert [item["loc"] for item in error.value.errors()] == [("phone",)]


@pytest.mark.parametrize("phone", LANDLINES)
def test_a_landline_is_valid_by_its_own_rule(phone):
    assert TypeAdapter(LandlinePhone).validate_python(phone) == phone


@pytest.mark.parametrize("phone", [*INVALID_LANDLINES, VALID])
def test_an_invalid_landline_is_refused(phone):
    with pytest.raises(ValidationError):
        TypeAdapter(LandlinePhone).validate_python(phone)


@pytest.mark.parametrize("phone", LANDLINES)
@pytest.mark.parametrize("schema", SCHEMAS, ids=lambda schema: schema.__name__)
def test_only_a_branch_accepts_a_landline(schema, phone):
    if schema in LANDLINE_SCHEMAS:
        assert schema(**SCHEMAS[schema], phone=phone).phone == phone
    else:
        with pytest.raises(ValidationError):
            schema(**SCHEMAS[schema], phone=phone)


@pytest.mark.parametrize("phone", INVALID_LANDLINES)
@pytest.mark.parametrize("schema", [BranchCreate, BranchUpdate])
def test_a_branch_refuses_an_invalid_landline(schema, phone):
    with pytest.raises(ValidationError):
        schema(**SCHEMAS[schema], phone=phone)


@pytest.mark.parametrize("schema", [CustomerCreate, UserCreate, BranchCreate])
def test_a_required_phone_cannot_be_null_on_creation(schema):
    with pytest.raises(ValidationError):
        schema(**SCHEMAS[schema], phone=None)


@pytest.mark.parametrize("schema", [CustomerUpdate, UserUpdate, BranchUpdate])
def test_a_required_phone_cannot_be_erased(schema):
    with pytest.raises(ValidationError):
        schema(phone=None)


def test_a_beneficiary_phone_stays_optional():
    assert BeneficiaryCreate(**SCHEMAS[BeneficiaryCreate]).phone is None
    assert BeneficiaryCreate(**SCHEMAS[BeneficiaryCreate], phone=None).phone is None


def test_the_company_phone_follows_the_rule_of_a_branch():
    for phone in (VALID, *LANDLINES, None):
        assert SystemSettingsUpdate(company_phone=phone).company_phone == phone
    for phone in (*INVALID, *INVALID_LANDLINES):
        # Blanks around it are removed first, as in every text of the settings.
        if str(phone).strip() not in (VALID, *LANDLINES):
            with pytest.raises(ValidationError):
                SystemSettingsUpdate(company_phone=phone)


def test_no_input_schema_bypasses_the_shared_rule():
    """Fails when a new phone field is added without the shared type."""
    for module in pkgutil.iter_modules(app.schemas.__path__):
        importlib.import_module(f"app.schemas.{module.name}")

    def subclasses(model):
        for child in model.__subclasses__():
            yield child
            yield from subclasses(child)

    def is_validated(field):
        return MOBILE_PATTERN in repr(field)

    checked = set()
    for model in subclasses(BaseModel):
        # Responses and views show stored numbers, old ones included.
        if not model.__module__.startswith("app.schemas") or model.__name__.endswith(
            ("Response", "View")
        ):
            continue
        for name, field in model.model_fields.items():
            if any(word in name for word in ("phone", "mobile", "whatsapp")):
                assert is_validated(field), f"{model.__name__}.{name}"
                assert (LANDLINE_PATTERN in repr(field)) == (
                    model in LANDLINE_SCHEMAS | {SystemSettingsUpdate})
                checked.add(model)
            else:
                assert not is_validated(field), f"{model.__name__}.{name}"
    # The tests above exercise the behaviour of exactly these schemas.
    assert checked == {*SCHEMAS, SystemSettingsUpdate}


@pytest.fixture
def client():
    def no_database():
        yield None

    api.dependency_overrides[get_db] = no_database
    api.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        user_id=1, branch_id=1, role="manager"
    )
    with TestClient(api) as test_client:
        yield test_client
    api.dependency_overrides.pop(get_db, None)
    api.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize("phone", ["059123456", "05912345678", "+970591234567", "AB91234567"])
@pytest.mark.parametrize(("method", "path", "schema"), ENDPOINTS)
def test_endpoint_answers_422_with_a_clear_message(client, method, path, schema, phone):
    response = client.request(method, path, json={**SCHEMAS[schema], "phone": phone})

    assert response.status_code == 422, response.text
    (error,) = response.json()["detail"]
    assert error["loc"] == ["body", "phone"]
    assert error["msg"] == (
        MOBILE_OR_LANDLINE_MESSAGE if schema in LANDLINE_SCHEMAS else MOBILE_MESSAGE
    )


@pytest.fixture
def database(client):
    """An empty database behind the API; gives a session factory."""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    sessions = sessionmaker(bind=engine)

    def open_session():
        with sessions() as session:
            yield session

    api.dependency_overrides[get_db] = open_session
    yield sessions
    engine.dispose()


def test_customer_and_beneficiary_are_created_and_updated(
    client, database, tmp_path, monkeypatch
):
    """Valid numbers are stored as sent; a refused update changes nothing."""
    monkeypatch.setattr(settings, "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR", tmp_path)
    image = BytesIO()
    Image.new("RGB", (160, 120), color="white").save(image, format="PNG")

    created = client.post(
        "/customers",
        json={
            **CUSTOMER,
            "document_image_base64": base64.b64encode(image.getvalue()).decode(),
            "phone": VALID,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["phone"] == VALID
    customer = f"/customers/{created.json()['customer_id']}"

    created = client.post(
        f"{customer}/beneficiaries",
        json={
            "customer_id": int(customer.rsplit("/", 1)[1]),
            "full_name_ar": "محمد",
            "phone": VALID,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["phone"] == VALID
    beneficiary = f"{customer}/beneficiaries/{created.json()['beneficiary_id']}"

    for path in (customer, beneficiary):
        assert client.patch(path, json={"phone": "059123"}).status_code == 422
        assert client.get(path).json()["phone"] == VALID
        updated = client.patch(path, json={"phone": "0597654321"})
        assert updated.status_code == 200, updated.text
        assert client.get(path).json()["phone"] == "0597654321"

        # A request without the phone keeps the stored number.
        kept = client.patch(path, json={"city": "Hebron"})
        assert kept.status_code == 200, kept.text
        assert client.get(path).json()["city"] == "Hebron"
        assert client.get(path).json()["phone"] == "0597654321"

    # null is refused for a customer, and nothing else in the request is saved.
    refused = client.patch(customer, json={"phone": None, "city": "Jenin"})
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["msg"] == "رقم هاتف الزبون إلزامي ولا يمكن حذفه"
    assert client.get(customer).json()["phone"] == "0597654321"
    assert client.get(customer).json()["city"] == "Hebron"

    # A beneficiary's number is optional: null deletes it.
    deleted = client.patch(beneficiary, json={"phone": None})
    assert deleted.status_code == 200, deleted.text
    assert client.get(beneficiary).json()["phone"] is None


@pytest.mark.parametrize("old", ["+970591234567", "123456", None])
def test_an_old_record_is_edited_once_its_number_is_replaced(client, database, old):
    with database() as db:
        db.add(Branch(branch_id=1, branch_name="A", location="x", phone=old or "0"))
        db.flush()
        db.add(
            User(
                user_id=1, branch_id=1, full_name="مدير", username="manager",
                password_hash="x", role="manager", is_active=True, phone=old,
            )
        )
        db.add(
            Customer(
                customer_id=1, full_name_ar="أحمد", branch_id=1, phone=old,
                document_type="palestinian_id", document_number="123456789",
                is_active=True,
            )
        )
        db.flush()
        db.add(
            Beneficiary(
                beneficiary_id=1, customer_id=1, full_name_ar="محمد",
                country="Palestine", phone=old,
            )
        )
        db.commit()

    for path, model, new, other in [
        ("/customers/1", Customer, VALID, {"city": "Hebron"}),
        ("/customers/1/beneficiaries/1", Beneficiary, VALID, {"city": "Hebron"}),
        ("/api/users/1", User, VALID, {"address": "Hebron"}),
        ("/api/branches/1", Branch, "022345678", {"location": "Hebron"}),
    ]:
        # Reading and editing other fields never touch the stored number.
        response = client.patch(path, json=other)
        assert response.status_code == 200, response.text
        with database() as db:
            assert db.get(model, 1).phone == (old or ("0" if model is Branch else None))

        response = client.patch(path, json={**other, "phone": "059123"})
        assert response.status_code == 422
        response = client.patch(path, json={**other, "phone": new})
        assert response.status_code == 200, response.text
        with database() as db:
            assert db.get(model, 1).phone == new
