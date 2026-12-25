import base64
import json
import logging
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from app.api import customers as customers_api
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.permissions import PERMISSION_FIELDS
from app.db.session import get_db
from app.models.customer import Customer
from app.schemas.customer import (
    CustomerCreate,
    CustomerDocumentExtractionRequest,
)
from app.services import customer_document_ocr_service as ocr_service
from app.services.customer_document_ocr_service import (
    DocumentExtractionFailed,
    DocumentExtractionUnavailable,
    _response_object,
    _verified_td3_passport_number,
)
from app.services.customer_document_service import (
    InvalidCustomerDocument,
    customer_document_path,
    remove_customer_document_image,
    store_customer_document_image,
)


def _png_bytes() -> bytes:
    image = Image.new("RGB", (160, 120), color="white")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_customer_document_is_validated_and_stored_privately(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(settings, "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR", tmp_path)
    encoded = base64.b64encode(_png_bytes()).decode("ascii")

    key = store_customer_document_image(encoded)
    path = customer_document_path(key)

    assert path is not None
    assert path.parent == tmp_path
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    remove_customer_document_image(key)
    assert customer_document_path(key) is None


def test_customer_document_rejects_non_image_content(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR", tmp_path)
    encoded = base64.b64encode(b"not an image").decode("ascii")

    with pytest.raises(InvalidCustomerDocument):
        store_customer_document_image(encoded)
    assert list(tmp_path.iterdir()) == []


def test_customer_create_requires_document_image_and_valid_id():
    valid_fields = {
        "full_name_ar": "أحمد محمد",
        "phone": "0591234567",
        "document_type": "palestinian_id",
        "document_number": "123456789",
    }

    with pytest.raises(ValidationError):
        CustomerCreate(**valid_fields)

    with pytest.raises(ValidationError):
        CustomerCreate(
            **{
                **valid_fields,
                "document_number": "12A456789",
            },
            document_image_base64=base64.b64encode(_png_bytes()).decode("ascii"),
        )


API_KEY = "unit-test-gemini-key"
GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-3.5-flash-lite:generateContent"
)

# A TD3 specimen (ICAO 9303) with valid check digits.
MRZ_LINE_ONE = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
MRZ_LINE_TWO = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"


@pytest.fixture(autouse=True)
def gemini_without_network(monkeypatch):
    """Every test gets a dummy key and no network: a test that forgets to
    replace urlopen fails instead of calling the real Gemini service."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", API_KEY)

    def refuse_network(*_args, **_kwargs):
        raise AssertionError("tests must not reach the real Gemini service")

    monkeypatch.setattr(ocr_service, "urlopen", refuse_network)
    monkeypatch.setattr(ocr_service.time, "sleep", lambda _seconds: None)


class FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self._body


def _gemini_body(text) -> bytes:
    """A generateContent response whose first candidate carries [text]."""
    return json.dumps(
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": text}]},
                    "finishReason": "STOP",
                }
            ]
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _extracted(**fields) -> str:
    return json.dumps(fields, ensure_ascii=False)


def _http_error(request, code: int, body: bytes = b"") -> HTTPError:
    return HTTPError(request.full_url, code, "error", None, BytesIO(body))


def _serve(monkeypatch, *replies):
    """Replaces urlopen: each reply is response bytes or an exception factory
    taking the request. Returns the list of (request, timeout) calls."""
    calls = []
    pending = list(replies)

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        reply = pending.pop(0)
        if callable(reply):
            raise reply(request)
        return FakeResponse(reply)

    monkeypatch.setattr(ocr_service, "urlopen", fake_urlopen)
    return calls


def _extract(document_type: str = "palestinian_id"):
    return ocr_service.extract_customer_document(document_type, _png_bytes())


# --- configuration ---------------------------------------------------------


@pytest.mark.parametrize("key", [None, "", "   "])
def test_extraction_requires_configured_gemini_key(monkeypatch, key):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", key)
    calls = _serve(monkeypatch)

    with pytest.raises(DocumentExtractionUnavailable, match="GEMINI_API_KEY"):
        _extract()
    assert calls == []


def test_extraction_rejects_non_image_before_calling_gemini(monkeypatch):
    calls = _serve(monkeypatch)

    with pytest.raises(InvalidCustomerDocument):
        ocr_service.extract_customer_document("palestinian_id", b"not an image")
    assert calls == []


# --- request ---------------------------------------------------------------


def test_request_sends_the_image_and_instructions_to_gemini(monkeypatch):
    calls = _serve(monkeypatch, _gemini_body(_extracted(full_name_ar=None)))

    _extract()

    assert len(calls) == 1
    request, timeout = calls[0]
    assert timeout == 60
    assert request.get_method() == "POST"
    assert request.full_url.split("?")[0] == GEMINI_URL
    assert request.get_header("Content-type") == "application/json"
    assert (
        API_KEY in request.full_url
        or request.get_header("X-goog-api-key") == API_KEY
    )
    payload = json.loads(request.data)
    prompt, image = payload["contents"][0]["parts"]
    assert image["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(image["inline_data"]["data"]).startswith(
        b"\x89PNG\r\n\x1a\n"
    )
    assert payload["generationConfig"]["responseMimeType"] == "application/json"
    assert "Palestinian national identity card" in prompt["text"]
    assert "never use place of birth" in prompt["text"]
    assert "mrz" not in prompt["text"].split("confidence")[0]


def test_passport_request_asks_for_the_mrz(monkeypatch):
    calls = _serve(monkeypatch, _gemini_body(_extracted(full_name_ar=None)))

    _extract("passport")

    prompt = json.loads(calls[0][0].data)["contents"][0]["parts"][0]["text"]
    assert "passport" in prompt
    assert "mrz" in prompt


# --- successful extraction -------------------------------------------------


def test_ocr_discards_invalid_id_and_returns_per_field_confidence(monkeypatch):
    generated = _extracted(
        full_name_ar="أحمد محمد حسن الخطيب",
        full_name_en="Ahmed Mohammed Hassan Al-Khatib",
        document_number="12A456789",
        country="فلسطين",
        city="الخليل",
        place_of_birth="غزة",
        mrz=None,
        confidence={
            "full_name_ar": 0.96,
            "full_name_en": 0.9,
            "document_number": 0.82,
            "country": 0.99,
            "city": 0.91,
        },
    )
    calls = _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract()

    assert len(calls) == 1
    assert extracted["document_number"] is None
    assert extracted["full_name_ar"] == "أحمد محمد حسن الخطيب"
    assert extracted["full_name_en"] == "Ahmed Mohammed Hassan Al-Khatib"
    assert extracted["country"] == "فلسطين"
    assert extracted["city"] == "الخليل"
    assert extracted["city"] != "غزة"
    assert "place_of_birth" not in extracted
    assert extracted["confidence"]["full_name_ar"] == 0.96
    assert extracted["needs_review"] is True


def test_ocr_keeps_a_valid_id_and_normalises_spacing(monkeypatch):
    generated = _extracted(
        full_name_ar="  أحمد   محمد  ",
        document_number="123 456 789",
        confidence={"full_name_ar": 0.9, "document_number": 0.9},
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract()

    assert extracted["document_number"] == "123456789"
    assert extracted["full_name_ar"] == "أحمد محمد"


def test_ocr_drops_fields_below_the_confidence_threshold(monkeypatch):
    generated = _extracted(
        full_name_ar="أحمد",
        document_number="123456789",
        country="فلسطين",
        city="الخليل",
        confidence={
            "full_name_ar": 0.34,
            "document_number": 0.35,
            "country": True,
            "city": "0.99",
        },
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract()

    assert extracted["full_name_ar"] is None
    assert extracted["document_number"] == "123456789"
    assert extracted["country"] is None, "booleans are not confidences"
    assert extracted["city"] is None, "strings are not confidences"
    assert extracted["confidence"]["country"] == 0.0


def test_ocr_without_a_confidence_map_returns_nothing(monkeypatch):
    generated = _extracted(
        full_name_ar="أحمد",
        document_number="123456789",
        confidence="high",
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract()

    assert extracted["full_name_ar"] is None
    assert extracted["document_number"] is None
    assert set(extracted["confidence"].values()) == {0.0}
    assert extracted["needs_review"] is True


def test_ocr_clamps_confidence_and_ignores_non_string_values(monkeypatch):
    generated = _extracted(
        full_name_ar=["أحمد"],
        country="فلسطين",
        confidence={"full_name_ar": 0.9, "country": 7},
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract()

    assert extracted["full_name_ar"] is None
    assert extracted["confidence"]["country"] == 1.0


def test_passport_number_comes_from_a_valid_mrz(monkeypatch):
    generated = _extracted(
        document_number="X1234567",
        mrz=f"{MRZ_LINE_ONE}\n{MRZ_LINE_TWO}",
        confidence={"document_number": 0.4},
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract("passport")

    assert extracted["document_number"] == "L898902C3"
    assert extracted["confidence"]["document_number"] == 1.0
    assert "mrz" not in extracted


def test_passport_number_is_dropped_when_the_mrz_fails_its_checks(monkeypatch):
    broken = f"{MRZ_LINE_TWO[:9]}0{MRZ_LINE_TWO[10:]}"
    generated = _extracted(
        document_number="L898902C3",
        mrz=f"{MRZ_LINE_ONE}\n{broken}",
        confidence={"document_number": 0.99},
    )
    _serve(monkeypatch, _gemini_body(generated))

    extracted = _extract("passport")

    assert extracted["document_number"] is None
    assert extracted["confidence"]["document_number"] == 0.0


def test_passport_number_with_symbols_is_discarded(monkeypatch):
    generated = _extracted(
        document_number="AB-12345",
        confidence={"document_number": 0.95},
    )
    _serve(monkeypatch, _gemini_body(generated))

    assert _extract("passport")["document_number"] is None


def test_gemini_text_wrapped_in_markdown_is_accepted(monkeypatch):
    text = (
        "```json\n"
        + _extracted(city="الخليل", confidence={"city": 0.8})
        + "\n```"
    )
    _serve(monkeypatch, _gemini_body(text))

    assert _extract()["city"] == "الخليل"


# --- invalid responses -----------------------------------------------------


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"<html>not json</html>", "استجابة Gemini لاستخراج الوثائق غير صالحة"),
        (
            json.dumps({"promptFeedback": {"blockReason": "SAFETY"}}).encode(),
            "استجابة Gemini لاستخراج الوثيقة ناقصة",
        ),
        (json.dumps({"candidates": []}).encode(), "ناقصة"),
        (
            json.dumps({"candidates": [{"finishReason": "SAFETY"}]}).encode(),
            "ناقصة",
        ),
        (json.dumps({"candidates": [{"content": {"parts": []}}]}).encode(), "ناقصة"),
        (json.dumps(["unexpected"]).encode(), "ناقصة"),
        (_gemini_body("   "), "لم تُرجع Gemini نصاً قابلاً للمعالجة"),
        (_gemini_body(42), "لم تُرجع Gemini نصاً قابلاً للمعالجة"),
        (_gemini_body("لم أتمكن من قراءة الوثيقة."), "تعذر تحليل استجابة"),
        (_gemini_body('["a", "b"]'), "ليست بالصيغة المتوقعة"),
        (_gemini_body('{"full_name_ar": "أحمد"'), "تعذر تحليل استجابة"),
    ],
    ids=[
        "body-not-json",
        "prompt-blocked",
        "no-candidates",
        "candidate-without-content",
        "no-parts",
        "body-is-a-list",
        "blank-text",
        "text-not-a-string",
        "text-not-json",
        "json-not-an-object",
        "truncated-json",
    ],
)
def test_invalid_gemini_response_is_reported(monkeypatch, body, message):
    calls = _serve(monkeypatch, body)

    with pytest.raises(DocumentExtractionFailed, match=message) as exc_info:
        _extract()

    assert len(calls) == 1, "an invalid answer is not retried"
    assert API_KEY not in str(exc_info.value)


# --- provider and network errors -------------------------------------------


def test_extraction_logs_network_failure_reason_without_changing_client_error(
    monkeypatch,
    caplog,
):
    _serve(monkeypatch, lambda _request: URLError("temporary network failure"))

    with caplog.at_level(logging.ERROR, logger=ocr_service.__name__):
        with pytest.raises(
            DocumentExtractionFailed,
            match=r"تعذر الاتصال بخدمة Gemini لاستخراج الوثائق \(str\)",
        ) as exc_info:
            _extract()

    assert "temporary network failure" in caplog.text
    assert "temporary network failure" not in str(exc_info.value)
    assert API_KEY not in caplog.text


def test_extraction_reports_a_timeout(monkeypatch):
    _serve(monkeypatch, lambda _request: TimeoutError("timed out"))

    with pytest.raises(DocumentExtractionFailed, match=r"\(TimeoutError\)"):
        _extract()


def test_extraction_retries_once_after_gemini_503(monkeypatch, caplog):
    sleeps = []
    monkeypatch.setattr(ocr_service.time, "sleep", sleeps.append)
    calls = _serve(
        monkeypatch,
        lambda request: _http_error(request, 503),
        _gemini_body(
            _extracted(
                full_name_ar="أحمد محمد",
                document_number="123456789",
                confidence={"full_name_ar": 0.9, "document_number": 0.9},
            )
        ),
    )

    with caplog.at_level(logging.WARNING, logger=ocr_service.__name__):
        result = _extract()

    assert len(calls) == 2
    assert calls[0][0].data == calls[1][0].data
    assert sleeps == [1]
    assert result["full_name_ar"] == "أحمد محمد"
    assert result["document_number"] == "123456789"
    assert API_KEY not in caplog.text


def test_extraction_gives_up_after_a_second_gemini_503(monkeypatch):
    calls = _serve(
        monkeypatch,
        lambda request: _http_error(request, 503),
        lambda request: _http_error(request, 503),
    )

    with pytest.raises(DocumentExtractionFailed, match=r"\(HTTP 503\)"):
        _extract()
    assert len(calls) == 2


def test_extraction_reports_gemini_429_without_retry(monkeypatch):
    calls = _serve(monkeypatch, lambda request: _http_error(request, 429))

    with pytest.raises(
        DocumentExtractionFailed,
        match=r"تجاوز طلب Gemini حد الاستخدام أو الحصة المتاحة \(HTTP 429\)",
    ):
        _extract()
    assert len(calls) == 1


def test_extraction_reports_a_rejected_gemini_key(monkeypatch):
    calls = _serve(monkeypatch, lambda request: _http_error(request, 401))

    with pytest.raises(DocumentExtractionFailed, match=r"HTTP 401.*GEMINI_API_KEY"):
        _extract()
    assert len(calls) == 1


def test_extraction_shows_gemini_403_reason_without_exposing_key(monkeypatch):
    body = json.dumps(
        {
            "error": {
                "code": 403,
                "message": f"Method doesn't allow unregistered callers: {API_KEY}",
                "status": "PERMISSION_DENIED",
            }
        }
    ).encode("utf-8")
    calls = _serve(monkeypatch, lambda request: _http_error(request, 403, body))

    with pytest.raises(DocumentExtractionFailed) as exc_info:
        _extract()

    message = str(exc_info.value)
    assert "HTTP 403" in message
    assert "unregistered callers: [redacted]" in message
    assert API_KEY not in message
    assert len(calls) == 1


@pytest.mark.parametrize(
    "body",
    [b"", b"<html>Forbidden</html>", json.dumps({"error": "denied"}).encode()],
    ids=["empty", "not-json", "error-not-an-object"],
)
def test_gemini_403_without_a_readable_reason(monkeypatch, body):
    _serve(monkeypatch, lambda request: _http_error(request, 403, body))

    with pytest.raises(DocumentExtractionFailed) as exc_info:
        _extract()

    assert str(exc_info.value) == (
        "رفض Gemini الطلب بسبب قيود الصلاحيات (HTTP 403)."
    )


@pytest.mark.parametrize("code", [400, 404, 500])
def test_other_gemini_errors_are_reported_without_retry(monkeypatch, code):
    calls = _serve(
        monkeypatch,
        lambda request: _http_error(request, code, f"secret {API_KEY}".encode()),
    )

    with pytest.raises(DocumentExtractionFailed) as exc_info:
        _extract()

    assert str(exc_info.value) == (
        f"فشلت خدمة Gemini لاستخراج الوثيقة (HTTP {code})."
    )
    assert len(calls) == 1


# --- API endpoint ----------------------------------------------------------


def _extraction_request(image: bytes | None = None):
    encoded = base64.b64encode(image or _png_bytes()).decode("ascii")
    return CustomerDocumentExtractionRequest(
        document_type="palestinian_id",
        document_image_base64=encoded,
    )


def test_endpoint_returns_the_extracted_fields(monkeypatch):
    _serve(
        monkeypatch,
        _gemini_body(
            _extracted(
                full_name_ar="أحمد",
                document_number="123456789",
                confidence={"full_name_ar": 0.9, "document_number": 0.9},
            )
        ),
    )

    result = customers_api.extract_customer_document(_extraction_request())

    assert result["full_name_ar"] == "أحمد"
    assert result["document_number"] == "123456789"
    assert result["needs_review"] is True


@pytest.mark.parametrize(
    ("setup", "status_code", "detail"),
    [
        ("no-key", 503, "GEMINI_API_KEY"),
        ("provider-error", 502, "HTTP 429"),
        ("invalid-answer", 502, "ناقصة"),
        ("not-an-image", 400, "JPEG أو PNG"),
    ],
)
def test_endpoint_maps_failures_to_http_errors(
    monkeypatch, setup, status_code, detail
):
    image = None
    if setup == "no-key":
        monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    elif setup == "provider-error":
        _serve(monkeypatch, lambda request: _http_error(request, 429))
    elif setup == "invalid-answer":
        _serve(monkeypatch, json.dumps({"candidates": []}).encode())
    else:
        image = b"GIF89a not accepted"

    with pytest.raises(HTTPException) as exc_info:
        customers_api.extract_customer_document(_extraction_request(image))

    assert exc_info.value.status_code == status_code
    assert detail in exc_info.value.detail
    assert API_KEY not in exc_info.value.detail


@pytest.fixture
def plain_employee(monkeypatch):
    """HTTP calls of an employee without a single permission; records what is created."""
    user = SimpleNamespace(
        user_id=7,
        branch_id=3,
        role="employee",
        **{field: False for field in PERMISSION_FIELDS.values()},
    )
    created = []

    def create(db, data, *, actor_user_id, branch_id):
        created.append((actor_user_id, branch_id))
        values = data.model_dump(exclude={"document_image_base64"})
        return Customer(
            **values,
            customer_id=1,
            branch_id=branch_id,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(customers_api.service, "create_customer", create)
    monkeypatch.setattr(
        customers_api.service,
        "check_customer_document",
        lambda *_, actor_user_id, branch_id: (actor_user_id, branch_id) != (7, 3),
    )
    api = FastAPI()
    api.include_router(customers_api.router)
    api.dependency_overrides[get_db] = lambda: None
    api.dependency_overrides[get_current_user] = lambda: user
    return SimpleNamespace(http=TestClient(api), api=api, created=created, user=user)


NEW_CUSTOMER = {
    "full_name_ar": "أحمد محمد علي حسن",
    "document_type": "palestinian_id",
    "document_number": "123456789",
    "phone": "0591234567",
    "country": "فلسطين",
    "document_image_base64": base64.b64encode(b"image").decode(),
}


BENEFICIARY = {
    "customer_id": 1,
    "full_name_ar": "سمير خالد",
    "phone": "0591234567",
    "city": "نابلس",
    "country": "فلسطين",
}


def test_every_employee_registers_customers_of_the_own_branch(plain_employee):
    http = plain_employee.http
    checked = http.post(
        "/customers/check-document",
        json={"document_type": "palestinian_id", "document_number": "123456789"},
    )
    assert (checked.status_code, checked.json()) == (200, {"exists": False})
    response = http.post("/customers", json=NEW_CUSTOMER)
    assert response.status_code == 201, response.text
    assert plain_employee.created == [(7, 3)]
    assert response.json()["document_number"] == "123456789"
    # An invalid image is refused by the reader, not by a permission.
    extracted = http.post(
        "/customers/extract-document",
        json={
            "document_type": "palestinian_id",
            "document_image_base64": NEW_CUSTOMER["document_image_base64"],
        },
    )
    assert extracted.status_code == 400, extracted.text


CUSTOMER_CALLS = (
    ("GET", "/1", None),
    ("GET", "/1/document", None),
    ("PATCH", "/1", {"city": "الخليل"}),
    ("PATCH", "/1", {"document_number": "987654321"}),
    ("PATCH", "/1/status", {"is_active": False}),
    ("GET", "/1/statement", None),
    ("GET", "/1/transactions", None),
    ("GET", "/1/statement/export", None),
    ("GET", "/1/beneficiaries", None),
    ("GET", "/1/beneficiaries/5", None),
    ("POST", "/1/beneficiaries", BENEFICIARY),
    ("PATCH", "/1/beneficiaries/5", {"city": "الخليل"}),
)


@pytest.mark.parametrize("role", ("employee", "manager"))
@pytest.mark.parametrize(("method", "path", "body"), CUSTOMER_CALLS)
def test_an_employee_does_what_a_manager_does_within_the_branch(
    plain_employee, monkeypatch, method, path, body, role
):
    plain_employee.user.role = role
    service = customers_api.service
    customer = Customer(
        **{k: v for k, v in NEW_CUSTOMER.items() if k != "document_image_base64"},
        customer_id=1,
        branch_id=3,
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    reached = []

    def record(name, result):
        def call(*args, **kwargs):
            reached.append(name)
            return result

        monkeypatch.setattr(service, name, call)

    monkeypatch.setattr(
        service,
        "get_customer",
        lambda *_, actor_user_id, branch_id: (
            customer if (actor_user_id, customer.branch_id) == (7, branch_id) else None
        ),
    )
    record("update_customer", customer)
    record("update_customer_status", customer)
    # Nothing found: 404, but only after the permission and the branch were accepted.
    for name in (
        "get_customer_statement",
        "list_beneficiaries",
        "get_beneficiary",
        "create_beneficiary",
        "update_beneficiary",
    ):
        record(name, None)
    http = TestClient(plain_employee.api, raise_server_exceptions=False)

    assert http.request(method, f"/customers{path}", json=body).status_code != 403
    if path not in ("/1", "/1/document") or method == "PATCH":
        assert len(reached) == 1, reached

    reached.clear()
    customer.branch_id = 4
    response = http.request(method, f"/customers{path}", json=body)
    assert (response.status_code, reached) == (404, []), response.text


@pytest.mark.parametrize("role", ("employee", "manager"))
def test_everybody_lists_the_customers_of_the_own_branch_only(
    plain_employee, monkeypatch, role
):
    plain_employee.user.role = role
    asked = []
    monkeypatch.setattr(
        customers_api.service,
        "list_customers",
        lambda db, **filters: asked.append(filters["branch_id"]) or [],
    )
    assert plain_employee.http.get("/customers").status_code == 200
    assert plain_employee.http.get("/customers?branch_id=4").status_code == 403
    assert asked == [3]


def test_registering_customers_needs_a_session(plain_employee):
    del plain_employee.api.dependency_overrides[get_current_user]
    for path in ("", "/check-document", "/extract-document"):
        response = plain_employee.http.post(f"/customers{path}", json=NEW_CUSTOMER)
        assert response.status_code in (401, 403), response.text
    assert plain_employee.created == []


# --- response parsing and MRZ (no network) ---------------------------------


@pytest.mark.parametrize(
    "content",
    [
        '{"full_name_ar":"أحمد","city":"الخليل"}',
        '```json\n{"full_name_ar":"أحمد","city":"الخليل"}\n```',
        'نتيجة الاستخراج:\n{"full_name_ar":"أحمد","city":"الخليل"}',
    ],
)
def test_response_object_accepts_wrapped_json(content):
    assert _response_object(content) == {
        "full_name_ar": "أحمد",
        "city": "الخليل",
    }


def test_response_object_rejects_non_json_text():
    with pytest.raises(DocumentExtractionFailed):
        _response_object("لم أتمكن من قراءة الوثيقة.")


def test_passport_mrz_requires_valid_check_digits():
    line_one = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
    line_two = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"

    assert _verified_td3_passport_number(f"{line_one} {line_two}") == "L898902C3"
    assert _verified_td3_passport_number(
        f"{line_one} {line_two[:9]}0{line_two[10:]}"
    ) is None
