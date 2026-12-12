from fastapi import FastAPI, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.api.auth import router as auth_router
from app.api.cashboxes import router as cashboxes_router
from app.db.session import get_db

app = FastAPI(
    title="FinEx API",
    version="1.0.0",
    description="FinEx Currency Exchange Backend",
)

app.include_router(auth_router)
app.include_router(cashboxes_router)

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
