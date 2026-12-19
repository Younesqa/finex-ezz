from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.exchange_rate import ExchangeRate
from app.models.exchange_rate_history import ExchangeRateHistory


# =========================
# Exchange Rates
# =========================

def get_exchange_rate_by_id(
    db: Session,
    rate_id: int,
    *,
    for_update: bool = False,
) -> ExchangeRate | None:
    statement = select(ExchangeRate).where(
        ExchangeRate.rate_id == rate_id
    )

    if for_update:
        statement = statement.with_for_update()

    return db.execute(statement).scalar_one_or_none()


def get_exchange_rate_by_pair(
    db: Session,
    base_currency_id: int,
    quote_currency_id: int,
    *,
    for_update: bool = False,
) -> ExchangeRate | None:
    statement = select(ExchangeRate).where(
        ExchangeRate.base_currency_id == base_currency_id,
        ExchangeRate.quote_currency_id == quote_currency_id,
    )

    if for_update:
        statement = statement.with_for_update()

    return db.execute(statement).scalar_one_or_none()


def list_exchange_rates(
    db: Session,
) -> list[ExchangeRate]:
    statement = (
        select(ExchangeRate)
        .order_by(ExchangeRate.rate_id.desc())
    )

    return db.execute(statement).scalars().all()


def create_exchange_rate(
    db: Session,
    exchange_rate: ExchangeRate,
) -> ExchangeRate:
    db.add(exchange_rate)
    db.flush()
    db.refresh(exchange_rate)
    return exchange_rate


def update_exchange_rate(
    db: Session,
    exchange_rate: ExchangeRate,
    values: dict,
) -> ExchangeRate:
    for field, value in values.items():
        setattr(exchange_rate, field, value)

    db.flush()
    db.refresh(exchange_rate)
    return exchange_rate


# =========================
# Exchange Rate History
# =========================

def create_exchange_rate_history(
    db: Session,
    history: ExchangeRateHistory,
) -> ExchangeRateHistory:
    db.add(history)
    db.flush()
    db.refresh(history)
    return history


def list_exchange_rate_history(
    db: Session,
    rate_id: int,
    *,
    skip: int = 0,
    limit: int = 50,
) -> list[ExchangeRateHistory]:
    statement = (
        select(ExchangeRateHistory)
        .where(ExchangeRateHistory.rate_id == rate_id)
        .order_by(ExchangeRateHistory.history_id.desc())
        .offset(skip)
        .limit(limit)
    )

    return db.execute(statement).scalars().all()
