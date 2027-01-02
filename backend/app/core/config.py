
import os
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    EMPLOYEE_ID_IMAGE_STORAGE_DIR: Path = (
        PROJECT_ROOT / "private_data" / "employee_id_images"
    )
    CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR: Path = (
        PROJECT_ROOT / "private_data" / "customer_document_images"
    )
    GROQ_API_KEY: str | None = None
    GROQ_VISION_MODEL: str = "llama-3.2-90b-vision-preview"
    GEMINI_API_KEY: str | None = None
    GEMINI_PREDICTION_MODEL: str = "gemini-3.5-flash-lite"
    IDEMPOTENCY_ENCRYPTION_KEY: str | None = None
    # "production" turns the checks below on and the API documentation off.
    FINEX_ENVIRONMENT: Literal["development", "production"] = "development"
    # The names under which the API is reached, separated by commas. Empty: any.
    FINEX_ALLOWED_HOSTS: str = ""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.FINEX_ENVIRONMENT == "production"

    @property
    def allowed_hosts(self) -> list[str]:
        return [host.strip() for host in self.FINEX_ALLOWED_HOSTS.split(",") if host.strip()]

    @model_validator(mode="after")
    def _safe_for_production(self):
        """The server does not start with a setting that is only fit for development. The
        messages name settings, never their values."""
        if not self.is_production:
            return self
        problems = []
        if len(self.SECRET_KEY) < 32 or "replace" in self.SECRET_KEY.lower():
            problems.append("SECRET_KEY must be random, with at least 32 characters")
        if len(self.IDEMPOTENCY_ENCRYPTION_KEY or "") < 32:
            problems.append("IDEMPOTENCY_ENCRYPTION_KEY needs at least 32 characters")
        elif self.IDEMPOTENCY_ENCRYPTION_KEY == self.SECRET_KEY:
            problems.append("IDEMPOTENCY_ENCRYPTION_KEY must differ from SECRET_KEY")
        if not self.allowed_hosts or "*" in self.allowed_hosts:
            problems.append("FINEX_ALLOWED_HOSTS must name the hosts of the API")
        if make_url(self.DATABASE_URL).username != "finex_app_login":
            problems.append("DATABASE_URL must use finex_app_login, never the owner")
        if os.environ.get("POSTGRES_PASSWORD"):
            problems.append("POSTGRES_PASSWORD, of the owner, must not be given to the API")
        if problems:
            raise ValueError("; ".join(problems))
        return self


settings = Settings()
