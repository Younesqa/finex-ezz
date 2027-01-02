import base64
import json
import logging
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import settings
from app.schemas.customer import validate_document
from app.services.customer_document_service import prepare_customer_document_image


logger = logging.getLogger(__name__)

EXTRACTED_FIELDS = ("full_name_ar", "full_name_en", "document_number", "country", "city")

# A value that Gemini is less sure of is left for the employee to type.
MIN_CONFIDENCE = 0.35


class DocumentExtractionUnavailable(RuntimeError):
    pass


class DocumentExtractionFailed(RuntimeError):
    pass


def _clean_text(value: Any, maximum_length: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split()).strip()
    return cleaned[:maximum_length] or None


def _confidence(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return min(1.0, max(0.0, float(value)))


def _response_object(content: str) -> dict[str, Any]:
    """The JSON object in the answer, also when there is text around it."""
    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        try:
            # It reads one object from the first brace and ignores what follows.
            result, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
        except ValueError as error:
            raise DocumentExtractionFailed(
                "تعذر تحليل استجابة خدمة استخراج الوثيقة."
            ) from error
    if not isinstance(result, dict):
        raise DocumentExtractionFailed(
            "استجابة خدمة استخراج الوثيقة ليست بالصيغة المتوقعة."
        )
    return result


def _provider_error_message(error: HTTPError, secrets: tuple[str, ...]) -> str | None:
    try:
        body = json.loads(error.read())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict) or not isinstance(body.get("error"), dict):
        return None
    message = _clean_text(body["error"].get("message"), 300)
    if message is None:
        return None
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[redacted]")
    return message


def _mrz_check_digit(value: str) -> str | None:
    weights = (7, 3, 1)
    total = 0
    for index, character in enumerate(value):
        if character == "<":
            number = 0
        elif character.isdigit():
            number = int(character)
        elif "A" <= character <= "Z":
            number = ord(character) - ord("A") + 10
        else:
            return None
        total += number * weights[index % len(weights)]
    return str(total % 10)


def _verified_td3_passport_number(mrz: str | None) -> str | None:
    if not mrz:
        return None
    lines = re.findall(r"[A-Z0-9<]+", mrz.upper())
    if len(lines) == 1 and len(lines[0]) == 88:
        lines = [lines[0][:44], lines[0][44:]]
    if len(lines) != 2 or any(len(line) != 44 for line in lines):
        return None
    second_line = lines[1]
    number_field = second_line[:9]
    if _mrz_check_digit(number_field) != second_line[9]:
        return None
    if _mrz_check_digit(second_line[13:19]) != second_line[19]:
        return None
    if _mrz_check_digit(second_line[21:27]) != second_line[27]:
        return None
    if _mrz_check_digit(second_line[28:42]) != second_line[42]:
        return None
    composite_fields = second_line[:10] + second_line[13:20] + second_line[21:43]
    if _mrz_check_digit(composite_fields) != second_line[43]:
        return None
    return number_field.replace("<", "").strip() or None


def _refusal_message(error: HTTPError, api_key: str) -> str:
    """What to tell the employee when Gemini refuses the request."""
    if error.code == 403:
        detail = "رفض Gemini الطلب بسبب قيود الصلاحيات (HTTP 403)."
        provider_message = _provider_error_message(error, (api_key,))
        if provider_message:
            detail = f"{detail} تفاصيل Gemini: {provider_message}"
        return detail
    if error.code == 401:
        return "رفض Gemini مفتاح API (HTTP 401). تحقق من GEMINI_API_KEY."
    if error.code == 429:
        return (
            "تجاوز طلب Gemini حد الاستخدام أو الحصة المتاحة "
            "(HTTP 429). تحقق من حدود الاستخدام في Google AI Studio "
            "وانتظر قبل إعادة المحاولة."
        )
    return f"فشلت خدمة Gemini لاستخراج الوثيقة (HTTP {error.code})."


def _gemini_payload(prompt: str, image_base64: str, mime_type: str) -> dict[str, Any]:
    return {
        "contents": [{
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": image_base64
                    }
                }
            ]
        }],
        "generationConfig": {
            "temperature": 0.1,
            "topK": 32,
            "topP": 1,
            "maxOutputTokens": 1024,
            "responseMimeType": "application/json"
        },
        "safetySettings": [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
        ]
    }


def _call_gemini_api(api_key: str, model: str, prompt: str, image_base64: str, mime_type: str) -> dict[str, Any]:
    """Call Gemini API with image and prompt."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    request = Request(
        url,
        data=json.dumps(_gemini_payload(prompt, image_base64, mime_type)).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )

    for attempt in range(2):
        try:
            with urlopen(request, timeout=60) as response:
                response_body = json.loads(response.read())
            break
        except HTTPError as error:
            if error.code == 503 and attempt == 0:
                logger.warning("Gemini OCR returned HTTP 503; retrying once.")
                time.sleep(1)
                continue
            raise DocumentExtractionFailed(_refusal_message(error, api_key)) from error
        except (URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", error)
            logger.error(
                "Gemini OCR connection failed (%s): %s",
                type(reason).__name__,
                reason,
            )
            raise DocumentExtractionFailed(
                "تعذر الاتصال بخدمة Gemini لاستخراج الوثائق "
                f"({type(reason).__name__})."
            ) from error
        except json.JSONDecodeError as error:
            raise DocumentExtractionFailed(
                "استجابة Gemini لاستخراج الوثائق غير صالحة."
            ) from error

    try:
        content = response_body["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as error:
        raise DocumentExtractionFailed(
            "استجابة Gemini لاستخراج الوثيقة ناقصة."
        ) from error

    if not isinstance(content, str) or not content.strip():
        raise DocumentExtractionFailed(
            "لم تُرجع Gemini نصاً قابلاً للمعالجة."
        )

    return _response_object(content)


def _extraction_prompt(document_type: str) -> str:
    document_label = (
        "Palestinian national identity card (هوية فلسطينية)"
        if document_type == "palestinian_id"
        else "passport (جواز سفر)"
    )

    passport_instruction = (
        " For passports, also return mrz copied exactly when legible for "
        "server-side check-digit validation."
        if document_type == "passport"
        else ""
    )

    return (
        "Read the attached identity document image carefully. Return ONLY a valid JSON object with "
        "these keys: full_name_ar, full_name_en, document_number, country, city, confidence"
        f"{', mrz' if document_type == 'passport' else ''}. Each data value "
        "must be a string or null. confidence must map full_name_ar, full_name_en, "
        "document_number, country, and city to numbers from 0 to 1. Extract "
        "only values printed on the document; do not guess missing or "
        "unreadable values. Use null and confidence 0 when a value is absent. "
        "For full_name_ar, join the printed given name, father's name, "
        "grandfather's name, and family name in their original order as one "
        "Arabic full name (الاسم الرباعي بالعربي). "
        "For full_name_en, transliterate the Arabic full name to English (Latin characters) "
        "using standard Arabic-to-English transliteration (e.g., محمد → Mohammed, أحمد → Ahmed, "
        "عبدالله → Abdullah, علي → Ali, حسن → Hassan, حسين → Hussein, "
        "فاطمة → Fatima, خديجة → Khadija, عائشة → Aisha). "
        "For a Palestinian ID, read exactly 9 English digits for document_number. "
        "Return country in Arabic as printed on the card. "
        "For city, read only the city of residence (مكان السكن) from the residence/address "
        "section; never use place of birth (مكان الولادة) or place of issue (مكان الإصدار) as the residence "
        "city. The document is a "
        f"{document_label}.{passport_instruction}"
    )


def _valid_document_number(document_type: str, number: str | None) -> str | None:
    """Without spaces, or None if no such document can have this number."""
    if number is None:
        return None
    number = number.replace(" ", "").upper()
    try:
        validate_document(document_type, number)
    except ValueError:
        return None
    return number


def extract_customer_document(
    document_type: str,
    image_bytes: bytes,
) -> dict[str, Any]:
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        raise DocumentExtractionUnavailable(
            "خدمة استخراج الوثائق غير مهيأة. أضف GEMINI_API_KEY إلى ملف .env."
        )

    # Use Gemini 3.5 Flash Lite - fast, free tier, good vision
    model = "gemini-3.5-flash-lite"

    prepared_image, extension = prepare_customer_document_image(image_bytes)
    mime_type = "image/png" if extension == "png" else "image/jpeg"
    image_data = base64.b64encode(prepared_image).decode("ascii")

    extracted = _call_gemini_api(
        api_key, model, _extraction_prompt(document_type), image_data, mime_type
    )

    raw_confidence = extracted.get("confidence")
    if not isinstance(raw_confidence, dict):
        raw_confidence = {}

    confidence = {
        field: _confidence(raw_confidence.get(field))
        for field in EXTRACTED_FIELDS
    }

    mrz = _clean_text(extracted.get("mrz"), 100)

    result: dict[str, Any] = {
        "full_name_ar": _clean_text(extracted.get("full_name_ar"), 200),
        "full_name_en": _clean_text(extracted.get("full_name_en"), 200),
        "document_number": _clean_text(extracted.get("document_number"), 50),
        "country": _clean_text(extracted.get("country"), 100),
        "city": _clean_text(extracted.get("city"), 100),
        "confidence": confidence,
        "needs_review": True,
    }

    result["document_number"] = _valid_document_number(
        document_type, result["document_number"]
    )
    if document_type == "passport" and mrz is not None:
        # The check digits of a passport prove its number, or show that it was misread.
        verified_number = _verified_td3_passport_number(mrz)
        result["document_number"] = verified_number
        confidence["document_number"] = 0.0 if verified_number is None else 1.0

    for field in EXTRACTED_FIELDS:
        if confidence[field] < MIN_CONFIDENCE:
            result[field] = None

    return result