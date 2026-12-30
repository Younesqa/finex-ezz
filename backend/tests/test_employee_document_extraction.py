"""Employees reuse the customers' OCR service behind their own permission."""

import base64
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api import customers as customers_api
from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.main import app
from app.services.customer_document_ocr_service import (
    DocumentExtractionFailed,
    DocumentExtractionUnavailable,
)

URL = "/api/users/extract-document"
EXTRACTED = {
    "full_name_ar": "أحمد محمد حسن الخطيب",
    "full_name_en": "Ahmed Mohammed Hassan Alkhatib",
    "document_number": "123456789",
    "country": "فلسطين",
    "city": "الخليل",
    "confidence": {"full_name_ar": 0.9},
    "needs_review": True,
}


def _image() -> str:
    output = BytesIO()
    Image.new("RGB", (160, 120), color="white").save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


def _user(**granted):
    permissions = dict.fromkeys(
        ("can_manage_users", "can_manage_customers", "can_view_customer_documents"),
        False,
    )
    return SimpleNamespace(
        user_id=1, branch_id=1, role="employee", **{**permissions, **granted}
    )


@pytest.fixture
def ocr(monkeypatch):
    """Stands in for the shared service and records its calls."""
    state = SimpleNamespace(calls=[], error=None, user=_user(can_manage_users=True))

    def extract(document_type, image_bytes):
        state.calls.append((document_type, image_bytes))
        if state.error is not None:
            raise state.error
        return EXTRACTED

    def no_database():
        # Extraction must not touch the database at all.
        raise AssertionError("extraction must not open a database session")
        yield

    monkeypatch.setattr(customers_api, "extract_customer_document_with_ai", extract)
    app.dependency_overrides[get_db] = no_database
    app.dependency_overrides[get_current_user] = lambda: state.user
    with TestClient(app) as client:
        state.client = client
        yield state
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_user_manager_extracts_without_customer_permissions(ocr):
    response = ocr.client.post(URL, json={"document_image_base64": _image()})

    assert response.status_code == 200, response.text
    assert response.json() == EXTRACTED
    assert ocr.calls == [("palestinian_id", base64.b64decode(_image()))]


def test_extraction_requires_manage_users(ocr):
    ocr.user = _user(can_manage_customers=True, can_view_customer_documents=True)

    response = ocr.client.post(URL, json={"document_image_base64": _image()})

    assert response.status_code == 403
    assert ocr.calls == []


def test_customer_endpoint_is_open_to_every_employee(ocr):
    payload = {"document_type": "passport", "document_image_base64": _image()}
    ocr.user = _user()
    response = ocr.client.post("/customers/extract-document", json=payload)
    assert response.status_code == 200, response.text
    assert [call[0] for call in ocr.calls] == ["passport"]


def test_only_a_palestinian_id_is_accepted_for_employees(ocr):
    response = ocr.client.post(
        URL, json={"document_type": "passport", "document_image_base64": _image()}
    )
    assert response.status_code == 422
    assert ocr.calls == []


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (DocumentExtractionUnavailable("غير مهيأة"), 503),
        (DocumentExtractionFailed("تعذر الاستخراج"), 502),
    ],
)
def test_ocr_failures_are_reported(ocr, error, status_code):
    ocr.error = error
    response = ocr.client.post(URL, json={"document_image_base64": _image()})
    assert response.status_code == status_code
    assert response.json()["detail"] == str(error)


def test_an_undecodable_image_is_refused(ocr):
    response = ocr.client.post(URL, json={"document_image_base64": "%%%"})
    assert response.status_code == 400
    assert ocr.calls == []
