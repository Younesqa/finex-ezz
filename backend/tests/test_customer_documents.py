import base64
import json
import logging
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.customer import CustomerCreate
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


def test_extraction_requires_configured_groq_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", None)

    with pytest.raises(DocumentExtractionUnavailable):
        ocr_service.extract_customer_document("palestinian_id", _png_bytes())


def test_extraction_logs_network_failure_reason_without_changing_client_error(
    monkeypatch,
    caplog,
):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "unit-test-key")

    def fail_urlopen(*_args, **_kwargs):
        raise URLError("temporary network failure")

    monkeypatch.setattr(ocr_service, "urlopen", fail_urlopen)

    with caplog.at_level(logging.ERROR, logger=ocr_service.__name__):
        with pytest.raises(
            ocr_service.DocumentExtractionFailed,
            match=r"تعذر الاتصال بخدمة Groq لاستخراج الوثائق \(str\)",
        ):
            ocr_service.extract_customer_document("palestinian_id", _png_bytes())

    assert "temporary network failure" in caplog.text


def test_extraction_retries_once_after_groq_503(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "unit-test-key")
    generated = {
        "full_name_ar": "أحمد محمد",
        "document_number": "123456789",
        "country": "فلسطين",
        "city": "الخليل",
        "confidence": {
            "full_name_ar": 0.9,
            "document_number": 0.9,
            "country": 0.9,
            "city": 0.9,
        },
    }
    response_body = json.dumps(
        {
            "choices": [
                {"message": {"content": json.dumps(generated, ensure_ascii=False)}}
            ]
        }
    ).encode("utf-8")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return response_body

    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        if len(calls) == 1:
            raise HTTPError(
                request.full_url,
                503,
                "Service Unavailable",
                None,
                BytesIO(),
            )
        return FakeResponse()

    sleeps = []
    monkeypatch.setattr(ocr_service, "urlopen", fake_urlopen)
    monkeypatch.setattr(ocr_service.time, "sleep", sleeps.append)

    result = ocr_service.extract_customer_document(
        "palestinian_id",
        _png_bytes(),
    )

    assert len(calls) == 2
    assert sleeps == [1]
    assert result["full_name_ar"] == "أحمد محمد"


def test_extraction_reports_groq_429_without_retry(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "unit-test-key")
    calls = []

    def fail_with_rate_limit(request, timeout):
        calls.append((request, timeout))
        raise HTTPError(
            request.full_url,
            429,
            "Too Many Requests",
            None,
            BytesIO(),
        )

    monkeypatch.setattr(ocr_service, "urlopen", fail_with_rate_limit)

    with pytest.raises(
        DocumentExtractionFailed,
        match=r"تجاوز طلب Groq حد الاستخدام أو الحصة المتاحة \(HTTP 429\)",
    ):
        ocr_service.extract_customer_document("palestinian_id", _png_bytes())

    assert len(calls) == 1


def test_extraction_shows_groq_403_reason_without_exposing_key(monkeypatch):
    api_key = "private-test-key"
    monkeypatch.setattr(settings, "GROQ_API_KEY", api_key)

    def fail_with_permission_error(request, timeout):
        body = json.dumps(
            {
                "error": {
                    "message": f"Access denied for {api_key}",
                    "type": "permission_error",
                }
            }
        ).encode("utf-8")
        raise HTTPError(
            request.full_url,
            403,
            "Forbidden",
            None,
            BytesIO(body),
        )

    monkeypatch.setattr(ocr_service, "urlopen", fail_with_permission_error)

    with pytest.raises(DocumentExtractionFailed) as exc_info:
        ocr_service.extract_customer_document("palestinian_id", _png_bytes())

    assert "Access denied for [redacted]" in str(exc_info.value)
    assert api_key not in str(exc_info.value)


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


def test_ocr_discards_invalid_id_and_returns_per_field_confidence(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "unit-test-key")
    generated = {
        "full_name_ar": "أحمد محمد حسن الخطيب",
        "document_number": "12A456789",
        "country": "فلسطين",
        "city": "الخليل",
        "place_of_birth": "غزة",
        "mrz": None,
        "confidence": {
            "full_name_ar": 0.96,
            "document_number": 0.82,
            "country": 0.99,
            "city": 0.91,
        },
    }
    response_body = json.dumps(
        {
            "choices": [
                {"message": {"content": json.dumps(generated, ensure_ascii=False)}}
            ]
        }
    ).encode("utf-8")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return response_body

    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return FakeResponse()

    monkeypatch.setattr(ocr_service, "urlopen", fake_urlopen)
    extracted = ocr_service.extract_customer_document(
        "palestinian_id",
        _png_bytes(),
    )

    assert len(calls) == 1
    request, timeout = calls[0]
    assert timeout == 60
    assert request.full_url == "https://api.groq.com/openai/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer unit-test-key"
    payload = json.loads(request.data)
    assert payload["model"] == "qwen/qwen3.8-27b"
    assert payload["response_format"] == {"type": "json_object"}
    image = payload["messages"][1]["content"][1]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")
    assert extracted["document_number"] is None
    assert extracted["full_name_ar"] == "أحمد محمد حسن الخطيب"
    assert extracted["country"] == "فلسطين"
    assert extracted["city"] == "الخليل"
    assert extracted["city"] != "غزة"
    assert extracted["confidence"]["full_name_ar"] == 0.96
    assert extracted["needs_review"] is True
