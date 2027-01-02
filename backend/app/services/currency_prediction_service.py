"""Which way the exchange rates are expected to move, as Google Gemini sees it.

The model is asked at most once a day for each pair, by the first user who looks, and the
answer is kept in ai_predictions for everybody. It is given the rates of the managers and
their latest changes: no customer, no employee and no amount leaves the server.
"""

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Literal
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.core.config import settings
from app.models.ai_prediction import AiPrediction
from app.models.currency import Currency
from app.models.exchange_rate import ExchangeRate
from app.repositories.exchange_rate_repository import list_exchange_rate_history


logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo("Asia/Hebron")
HORIZONS = (1, 2)
HISTORY_LENGTH = 30
REQUEST_TIMEOUT = 25  # seconds; the app waits 35
RETRY_AFTER = 300  # seconds without a new request after one that failed

_INSUFFICIENT_PRIVILEGE = "42501"

INSTRUCTIONS = """\
You assess the short-term direction of exchange rates for a currency exchange office in
Palestine. You are given today's date and, for each pair, the office's current buy and sell
rate and its latest rate changes, newest first. A pair BASE/QUOTE is the price of one BASE in
QUOTE: "up" means that BASE gets more expensive.

For every pair given, and for each horizon of 1 and 2 days, return exactly one prediction:
- direction: "up", "down", or "stable" when you expect a move of less than 0.2 percent.
- confidence: from 0 to 1. Be honest: daily moves are close to random, so values above 0.7 are
  rare, and sparse or old data must lower the confidence.
- explanation: one or two short sentences in simple Arabic, based only on the data given and on
  lasting facts, such as the peg of JOD to USD. You have no access to news: never claim any, and
  never name a future price.
Keep related pairs consistent with each other."""


class PredictionsUnavailable(RuntimeError):
    """The message is meant for the user."""


class _Prediction(BaseModel):
    pair: str
    days: Literal[1, 2]
    direction: Literal["up", "down", "stable"]
    confidence: float = Field(ge=0, le=1)
    explanation: str = Field(min_length=1)


class _Answer(BaseModel):
    predictions: list[_Prediction]


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "predictions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pair": {"type": "string"},
                    "days": {"type": "integer"},
                    "direction": {"type": "string", "enum": ["up", "down", "stable"]},
                    "confidence": {"type": "number"},
                    "explanation": {"type": "string"},
                },
                "required": ["pair", "days", "direction", "confidence", "explanation"],
            },
        }
    },
    "required": ["predictions"],
}

# One request to the model at a time. Nobody waits for it: a dashboard that every employee
# opens in the morning must not hold all threads of the server.
_asking = threading.Lock()
_last_failure: tuple[float, str] | None = None


def _today():
    return datetime.now(TIMEZONE).date()


def _rates(db: Session) -> dict[str, ExchangeRate]:
    base, quote = aliased(Currency), aliased(Currency)
    rows = db.execute(
        select(base.currency_code, quote.currency_code, ExchangeRate)
        .join(base, base.currency_id == ExchangeRate.base_currency_id)
        .join(quote, quote.currency_id == ExchangeRate.quote_currency_id)
        .where(base.is_active, quote.is_active)
        .order_by(ExchangeRate.rate_id)
    )
    return {f"{b}/{q}": rate for b, q, rate in rows}


def _stored(db: Session, rates: dict[str, ExchangeRate], today) -> list[dict]:
    pairs = {(r.base_currency_id, r.quote_currency_id): pair for pair, r in rates.items()}
    rows = db.scalars(
        select(AiPrediction)
        .where(or_(*(
            and_(AiPrediction.prediction_days == days,
                 AiPrediction.target_date == today + timedelta(days=days))
            for days in HORIZONS
        )))
        .order_by(AiPrediction.prediction_id)
    )
    return [
        {
            "pair": pairs[key],
            "days": row.prediction_days,
            "direction": row.predicted_direction,
            "confidence": None if row.confidence_score is None
            else float(row.confidence_score) / 100,
            "explanation": row.explanation,
            "target_date": row.target_date,
            "predicted_at": row.predicted_at,
        }
        for row in rows
        if (key := (row.base_currency_id, row.quote_currency_id)) in pairs
    ]


def _market(db: Session, rates: dict[str, ExchangeRate]) -> list[dict]:
    """What the model is told. Nothing but pairs, rates and times."""
    return [
        {
            "pair": pair,
            "buy": str(rate.buy_rate),
            "sell": str(rate.sell_rate),
            "updated_at": rate.updated_at.isoformat(),
            "changes": [
                {
                    "at": change.changed_at.isoformat(),
                    "buy": str(change.new_buy_rate),
                    "sell": str(change.new_sell_rate),
                }
                for change in list_exchange_rate_history(db, rate.rate_id, limit=HISTORY_LENGTH)
            ],
        }
        for pair, rate in rates.items()
    ]


def _send(request: Request) -> bytes:
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            return response.read()
    except HTTPError as error:
        if error.code != 503:
            raise
    # Overloaded, which often lasts for a moment only.
    time.sleep(1)
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return response.read()


def _ask_gemini(market: list[dict], today) -> list[_Prediction]:
    request = Request(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_PREDICTION_MODEL}:generateContent",
        data=json.dumps({
            "systemInstruction": {"parts": [{"text": INSTRUCTIONS}]},
            "contents": [{"role": "user", "parts": [
                {"text": json.dumps({"today": today.isoformat(), "pairs": market})}
            ]}],
            "generationConfig": {
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
                "responseJsonSchema": ANSWER_SCHEMA,
            },
        }).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "x-goog-api-key": (settings.GEMINI_API_KEY or "").strip()},
        method="POST",
    )
    try:
        body = json.loads(_send(request))
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        answer = _Answer.model_validate_json(text)
    except HTTPError as error:
        logger.error("Gemini refused the currency predictions: HTTP %s", error.code)
        reason = {
            400: "رفض Gemini الطلب. تحقق من GEMINI_API_KEY ومن اسم النموذج.",
            401: "رفض Gemini مفتاح API. تحقق من GEMINI_API_KEY.",
            403: "رفض Gemini مفتاح API. تحقق من GEMINI_API_KEY.",
            404: "نموذج Gemini غير موجود. تحقق من GEMINI_PREDICTION_MODEL.",
            429: "تم تجاوز حد استخدام Gemini. حاول لاحقاً.",
        }.get(error.code, f"خدمة التوقع غير متاحة حالياً (HTTP {error.code}).")
        raise PredictionsUnavailable(reason) from error
    except (ValidationError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        logger.error("Gemini gave no usable currency predictions: %s", type(error).__name__)
        raise PredictionsUnavailable("استجابة نموذج التوقع غير صالحة.") from error
    except OSError as error:  # also URLError and timeouts
        logger.error("Gemini could not be reached: %s", getattr(error, "reason", error))
        raise PredictionsUnavailable("تعذر الاتصال بخدمة التوقع.") from error

    wanted = {(item["pair"], days) for item in market for days in HORIZONS}
    found = {(p.pair, p.days): p for p in answer.predictions if (p.pair, p.days) in wanted}
    if found.keys() != wanted:
        logger.error("Gemini left out %s currency predictions", len(wanted - found.keys()))
        raise PredictionsUnavailable("استجابة نموذج التوقع غير مكتملة.")
    return list(found.values())


def _predict(db: Session, rates: dict[str, ExchangeRate], today) -> None:
    ids = {pair: (r.base_currency_id, r.quote_currency_id) for pair, r in rates.items()}
    market = _market(db, rates)
    # Gives the connection back: the answer of the model may take many seconds.
    db.rollback()
    predictions = _ask_gemini(market, today)
    try:
        db.execute(
            insert(AiPrediction).on_conflict_do_nothing(),
            [
                {
                    "base_currency_id": ids[p.pair][0],
                    "quote_currency_id": ids[p.pair][1],
                    "prediction_days": p.days,
                    "predicted_direction": p.direction,
                    "confidence_score": round(p.confidence * 100, 2),
                    "model_name": settings.GEMINI_PREDICTION_MODEL[:100],
                    "explanation": " ".join(p.explanation.split())[:500],
                    "target_date": today + timedelta(days=p.days),
                }
                for p in predictions
            ],
        )
        db.commit()
    except DBAPIError as error:
        db.rollback()
        if getattr(error.orig, "sqlstate", None) == _INSUFFICIENT_PRIVILEGE:
            logger.error("Migration d1b7e4a9f362 is missing: predictions cannot be stored")
            raise PredictionsUnavailable(
                "قاعدة البيانات غير محدّثة لحفظ التوقعات. راجع مسؤول النظام."
            ) from error
        raise


def current_predictions(db: Session) -> list[dict]:
    """The predictions of today. Those that are missing are asked for first.

    Raises [PredictionsUnavailable] only when there is nothing to show.
    """
    global _last_failure
    today = _today()
    rates = _rates(db)
    stored = _stored(db, rates, today)
    complete = {(item["pair"], item["days"]) for item in stored}
    if all((pair, days) in complete for pair in rates for days in HORIZONS):
        return stored

    problem = None
    if not (settings.GEMINI_API_KEY or "").strip():
        problem = "خدمة التوقع غير مهيأة. أضف GEMINI_API_KEY إلى إعدادات الخادم."
    elif _last_failure and time.monotonic() - _last_failure[0] < RETRY_AFTER:
        problem = _last_failure[1]
    elif not _asking.acquire(blocking=False):
        problem = "يجري إعداد التوقع الآن. أعد المحاولة بعد لحظات."
    else:
        try:
            # Another request may have finished since the first look.
            db.rollback()
            rates = _rates(db)
            stored = _stored(db, rates, today)
            complete = {(item["pair"], item["days"]) for item in stored}
            missing = {pair: rate for pair, rate in rates.items()
                       if any((pair, days) not in complete for days in HORIZONS)}
            if missing:
                _predict(db, missing, today)
                stored = _stored(db, _rates(db), today)
            _last_failure = None
        except PredictionsUnavailable as error:
            problem = str(error)
            _last_failure = (time.monotonic(), problem)
        finally:
            _asking.release()
    if problem and not stored:
        raise PredictionsUnavailable(problem)
    return stored
