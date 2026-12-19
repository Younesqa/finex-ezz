from sqlalchemy.orm import Session

from app.models.exchange_rate import ExchangeRate
from app.models.exchange_rate_history import ExchangeRateHistory
from app.repositories import exchange_rate_repository as repo
from app.models.currency import Currency
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError


class ExchangeRateConflictError(ValueError):
    pass


# =========================
# Exchange Rates
# =========================
def _validate_active_currencies(
    db: Session,
    base_currency_id: int,
    quote_currency_id: int,
) -> None:
    if base_currency_id == quote_currency_id:
        raise ValueError("Base and quote currencies must be different")

    currency_ids = {base_currency_id, quote_currency_id}

    statement = select(Currency).where(
        Currency.currency_id.in_(currency_ids),
        Currency.is_active.is_(True),
    )

    active_currencies = db.execute(statement).scalars().all()

    if len(active_currencies) != 2:
        raise ValueError("Both currencies must exist and be active")


def list_exchange_rates(db: Session) -> list[ExchangeRate]:
    return repo.list_exchange_rates(db)


def get_exchange_rate(
    db: Session,
    rate_id: int,
) -> ExchangeRate | None:
    return repo.get_exchange_rate_by_id(db, rate_id)


def create_exchange_rate(
    db: Session,
    data,
    current_user_id: int,
) -> ExchangeRate:
    try:
        values = data.model_dump()
        _validate_active_currencies(
            db,
            values["base_currency_id"],
            values["quote_currency_id"],
        )

        if repo.get_exchange_rate_by_pair(
            db,
            values["base_currency_id"],
            values["quote_currency_id"],
        ):
            raise ExchangeRateConflictError("Exchange rate pair already exists")

        exchange_rate = ExchangeRate(
            **values,
            updated_by=current_user_id,
        )

        repo.create_exchange_rate(db, exchange_rate)

        db.commit()
        db.refresh(exchange_rate)

        return exchange_rate

    except IntegrityError as exc:
        db.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_exchange_rates_currency_pair":
            raise ExchangeRateConflictError(
                "Exchange rate pair already exists"
            ) from exc

        raise
    except Exception:
        db.rollback()
        raise


def update_exchange_rate(
    db: Session,
    rate_id: int,
    data,
    current_user_id: int,
) -> ExchangeRate | None:
    try:
        exchange_rate = repo.get_exchange_rate_by_id(
            db,
            rate_id,
            for_update=True,
        )

        if exchange_rate is None:
            db.rollback()
            return None

        values = data.model_dump(exclude_unset=True, exclude_none=True)
        _validate_active_currencies(
            db,
            exchange_rate.base_currency_id,
            exchange_rate.quote_currency_id,
        )

        if not values:
            raise ValueError("At least one rate value must be provided")

        if all(
            getattr(exchange_rate, field) == value for field, value in values.items()
        ):
            raise ValueError("New rates must differ from current rates")

        repo.update_exchange_rate(
            db,
            exchange_rate,
            {
                **values,
                "updated_by": current_user_id,
            },
        )

        db.commit()
        db.refresh(exchange_rate)

        return exchange_rate

    except Exception:
        db.rollback()
        raise


# =========================
# Exchange Rate History
# =========================


def list_exchange_rate_history(
    db: Session,
    rate_id: int,
    *,
    skip: int = 0,
    limit: int = 50,
) -> list[ExchangeRateHistory]:
    return repo.list_exchange_rate_history(
        db,
        rate_id,
        skip=skip,
        limit=limit,
    )
