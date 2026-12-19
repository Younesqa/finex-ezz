from fastapi import FastAPI, Depends
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.api.auth import router as auth_router
from app.api.cashboxes import router as cashboxes_router
from app.api.customers import router as customers_router
from app.db.session import get_db
from app.api.exchange_rates import router as exchange_rates_router
from app.api.transfers import router as transfers_router
from app.api.branches import router as branches_router
from app.api.users import router as users_router
from app.api.attendance import router as attendance_router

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
)

app.add_middleware(MaxBodySizeMiddleware)

app.include_router(auth_router)
app.include_router(auth_router, prefix="/api")
app.include_router(cashboxes_router)
app.include_router(customers_router)
app.include_router(customers_router, prefix="/api")
app.include_router(exchange_rates_router)
app.include_router(transfers_router)
app.include_router(branches_router)
app.include_router(users_router)
app.include_router(attendance_router)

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
