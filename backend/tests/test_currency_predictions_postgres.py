"""PostgreSQL tests of /currency-predictions and migration d1b7e4a9f362. Gemini is replaced."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.main import app
from app.services import currency_prediction_service as service
from tests.test_employee_cashboxes_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
    staff,
)

PATH = "/currency-predictions"


@pytest.fixture
def model(staff, engine, monkeypatch):  # noqa: F811
    """At least one rate, no prediction, and a model that says what the test wants."""
    def clean():
        staff.execute("DELETE FROM ai_predictions")

    clean()
    added = staff.execute(
        """INSERT INTO exchange_rates
               (base_currency_id, quote_currency_id, buy_rate, sell_rate, updated_by)
           SELECT b.currency_id, q.currency_id, 3.6, 3.7, :u FROM currencies b, currencies q
           WHERE b.currency_code = 'USD' AND q.currency_code = 'ILS'
           ON CONFLICT DO NOTHING RETURNING rate_id""", u=staff.sender.user_id)
    staff.calls, staff.error = [], None

    def ask(market, today):
        staff.calls.append(market)
        if staff.error:
            raise service.PredictionsUnavailable(staff.error)
        return [service._Prediction(pair=item["pair"], days=days, direction="up",
                                    confidence=0.55, explanation=" شرح \n قصير ")
                for item in market for days in service.HORIZONS]

    monkeypatch.setattr(service, "_ask_gemini", ask)
    monkeypatch.setattr(service, "_last_failure", None)
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "test-key")
    staff.user_now = staff.user(staff.colleague_id)
    yield staff
    clean()
    if added:
        staff.execute("DELETE FROM exchange_rate_history WHERE rate_id = :r", r=added)
        staff.execute("DELETE FROM exchange_rates WHERE rate_id = :r", r=added)


def test_model_is_asked_once_a_day_for_everybody(model, api, monkeypatch):  # noqa: F811
    first = api.get(PATH, model.user_now)
    assert first.status_code == 200, first.text
    pairs = model.scalar("SELECT count(*) FROM exchange_rates")
    assert len(first.json()) == 2 * pairs
    one = next(p for p in first.json() if (p["pair"], p["days"]) == ("USD/ILS", 1))
    assert (one["direction"], one["confidence"], one["explanation"]) == ("up", 0.55, "شرح قصير")
    assert one["target_date"] == (service._today() + timedelta(days=1)).isoformat()

    assert api.get(PATH, model.user(model.receiver.user_id)).json() == first.json()
    assert len(model.calls) == 1
    # Nothing but rates is sent.
    assert {key for item in model.calls[0] for key in item} == {
        "pair", "buy", "sell", "updated_at", "changes"}

    tomorrow = service._today() + timedelta(days=1)
    monkeypatch.setattr(service, "_today", lambda: tomorrow)
    assert len(api.get(PATH, model.user_now).json()) == 2 * pairs
    assert len(model.calls) == 2


def test_failure_is_told_and_not_repeated_at_once(model, api, monkeypatch):  # noqa: F811
    model.error = "سبب"
    for _ in range(2):
        response = api.get(PATH, model.user_now)
        assert (response.status_code, response.json()["detail"]) == (503, "سبب")
    assert len(model.calls) == 1
    assert model.scalar("SELECT count(*) FROM ai_predictions") == 0

    model.error = None
    monkeypatch.setattr(service, "RETRY_AFTER", 0)
    assert api.get(PATH, model.user_now).status_code == 200


def test_nobody_waits_for_the_request_of_another(model, api):  # noqa: F811
    with service._asking:
        response = api.get(PATH, model.user_now)
    assert response.status_code == 503
    assert model.calls == []


def test_without_a_key(model, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "")
    response = api.get(PATH, model.user_now)
    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_only_for_signed_in_users():
    assert TestClient(app).get(PATH).status_code == 401


def test_api_account_only_adds_predictions(model, api, app_engine, engine):  # noqa: F811
    if app_engine.url.username == engine.url.username:
        pytest.skip("FINEX_TEST_APP_DB_URL does not name the restricted login")
    assert api.get(PATH, model.user_now).status_code == 200
    for statement in ("UPDATE ai_predictions SET explanation = 'x'",
                      "DELETE FROM ai_predictions"):
        with app_engine.connect() as connection:
            with pytest.raises(ProgrammingError, match="permission denied"):
                connection.execute(text(statement))
