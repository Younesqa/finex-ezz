
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    IDEMPOTENCY_ENCRYPTION_KEY: str | None = None

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
