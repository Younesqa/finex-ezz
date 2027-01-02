"""What is sent to Gemini for a prediction, and what is accepted from it. No network."""

import json
from datetime import date
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from app.services import currency_prediction_service as service


TODAY = date(2027, 1, 2)
MARKET = [{"pair": "USD/ILS", "buy": "3.60", "sell": "3.70", "updated_at": "x", "changes": []}]


def prediction(**changes):
    return {"pair": "USD/ILS", "days": 1, "direction": "up", "confidence": 0.5,
            "explanation": "شرح", **changes}


COMPLETE = [prediction(), prediction(days=2, direction="stable")]


def answer(predictions, **part):
    return json.dumps({"candidates": [{"content": {"parts": [
        {"text": json.dumps({"predictions": predictions}), **part}]}}]}).encode()


@pytest.fixture
def gemini(monkeypatch):
    """Answers each request with [reply]: bytes, or an exception to raise."""
    requests = []
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", " test-key ")

    def reply_with(reply):
        def urlopen(request, timeout):
            requests.append(request)
            if isinstance(reply, Exception):
                raise reply
            return BytesIO(reply)
        monkeypatch.setattr(service, "urlopen", urlopen)
        return requests

    return reply_with


def test_request_and_complete_answer(gemini):
    requests = gemini(answer([*COMPLETE, prediction(pair="GBP/ILS")]))
    found = service._ask_gemini(MARKET, TODAY)
    # A pair that nobody asked for is dropped.
    assert [(p.pair, p.days, p.direction) for p in found] == [
        ("USD/ILS", 1, "up"), ("USD/ILS", 2, "stable")]
    (request,) = requests
    assert request.get_header("X-goog-api-key") == "test-key"
    assert "test-key" not in request.full_url
    sent = json.loads(request.data)
    assert json.loads(sent["contents"][0]["parts"][0]["text"]) == {
        "today": "2027-01-02", "pairs": MARKET}


@pytest.mark.parametrize("reply", [
    b"<html>", b"[]", b"{}", json.dumps({"candidates": []}).encode(),
    answer(COMPLETE, thought=True),
    answer(COMPLETE[:1]),
    answer([prediction(direction="sideways"), COMPLETE[1]]),
    answer([prediction(confidence=7), COMPLETE[1]]),
    answer([prediction(days=3), COMPLETE[1]]),
])
def test_unusable_answers_are_refused(gemini, reply):
    gemini(reply)
    with pytest.raises(service.PredictionsUnavailable, match="استجابة نموذج التوقع"):
        service._ask_gemini(MARKET, TODAY)


@pytest.mark.parametrize(("error", "message"), [
    (HTTPError("u", 403, "", None, BytesIO(b"test-key")), "GEMINI_API_KEY"),
    (HTTPError("u", 404, "", None, BytesIO()), "GEMINI_PREDICTION_MODEL"),
    (HTTPError("u", 429, "", None, BytesIO()), "حد استخدام"),
    (HTTPError("u", 500, "", None, BytesIO()), "HTTP 500"),
    (URLError("no route"), "تعذر الاتصال"),
    (TimeoutError(), "تعذر الاتصال"),
])
def test_provider_errors_are_explained_without_the_key(gemini, error, message):
    gemini(error)
    with pytest.raises(service.PredictionsUnavailable, match=message) as refused:
        service._ask_gemini(MARKET, TODAY)
    assert "test-key" not in str(refused.value)


def test_an_overloaded_model_is_asked_once_more(gemini, monkeypatch):
    monkeypatch.setattr(service.time, "sleep", lambda _seconds: None)
    requests = gemini(HTTPError("u", 503, "", None, BytesIO()))
    with pytest.raises(service.PredictionsUnavailable, match="HTTP 503"):
        service._ask_gemini(MARKET, TODAY)
    assert len(requests) == 2
