from fastapi import FastAPI, Depends
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.api.auth import router as auth_router
from app.api.cashboxes import router as cashboxes_router
from app.api.customers import router as customers_router
from app.core.config import settings
from app.core.db_actor import ActorProofRefused
from app.core.startup import check_database_account
from app.db.session import get_db
from app.services.push_service import PushNotInstalled
from app.api.exchange_rates import router as exchange_rates_router
from app.api.currency_predictions import router as currency_predictions_router
from app.api.exchanges import router as exchanges_router
from app.api.payout_authorizations import router as payout_authorizations_router
from app.api.transfers import router as transfers_router
from app.api.valuation_rates import router as valuation_rates_router
from app.api.branches import router as branches_router
from app.api.users import router as users_router
from app.api.employee_transfers import router as employee_transfers_router
from app.api.attendance import router as attendance_router
from app.api.notifications import router as notifications_router
from app.api.push import router as push_router
from app.api.reports import router as reports_router
from app.api.vouchers import router as vouchers_router
from app.api.vault import router as vault_router
from app.api.system_settings import router as system_settings_router
from app.api.cashbox_closings import router as cashbox_closings_router

# Increase max body size for large image uploads (10MB)
class MaxBodySizeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        content_length = request.headers.get('content-length')
        if content_length and int(content_length) > 10 * 1024 * 1024:
            return Response(
                content='{"detail": "Request body too large. Max size is 10MB."}',
                status_code=413,
                media_type='application/json'
            )
        return await call_next(request)

app = FastAPI(
    title="FinEx API",
    version="1.0.0",
    description="FinEx Currency Exchange Backend",
    lifespan=check_database_account,
    # The documentation lists every route; in production nobody needs it.
    **({"docs_url": None, "redoc_url": None, "openapi_url": None}
       if settings.is_production else {}),
)

app.add_middleware(MaxBodySizeMiddleware)
if settings.allowed_hosts:
    # The two local names serve the health check of the container.
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=[*settings.allowed_hosts, "localhost", "127.0.0.1"])

app.include_router(auth_router)
app.include_router(auth_router, prefix="/api")
app.include_router(cashboxes_router)
app.include_router(customers_router)
app.include_router(customers_router, prefix="/api")
app.include_router(exchange_rates_router)
app.include_router(currency_predictions_router)
app.include_router(exchanges_router)
app.include_router(transfers_router)
app.include_router(payout_authorizations_router)
app.include_router(valuation_rates_router)
app.include_router(branches_router)
app.include_router(users_router)
app.include_router(employee_transfers_router)
app.include_router(attendance_router)
app.include_router(notifications_router)
app.include_router(push_router)
app.include_router(reports_router)
app.include_router(vouchers_router)
app.include_router(vault_router)
app.include_router(system_settings_router)
app.include_router(cashbox_closings_router)

@app.exception_handler(ActorProofRefused)
def actor_proof_refused(_request: Request, _error: ActorProofRefused):
    # A deployment error: app/install_actor_key.py was not run for this SECRET_KEY.
    return JSONResponse(
        status_code=503,
        content={"detail": "تعذّر التحقق من هوية المستخدم في قاعدة البيانات. راجع مسؤول النظام."},
    )


@app.exception_handler(PushNotInstalled)
def push_not_installed(_request: Request, _error: PushNotInstalled):
    return JSONResponse(
        status_code=503,
        content={"detail": "التنبيهات الفورية غير مفعّلة على الخادم بعد."},
    )


@app.get("/")
def root():
    return {
        "message": "Welcome to FinEx API",
        "status": "running",
    }


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))

    return {
        "status": "healthy",
        "database": "connected",
    }
