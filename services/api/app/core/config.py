"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# services/api/app/core/config.py -> repo root is 4 parents up
REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    """Typed runtime settings. Never embed real credentials here."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    civilai_env: str = "development"
    civilai_log_level: str = "INFO"
    civilai_secret_key: str = "CHANGE_ME_GENERATE_RANDOM_SECRET"
    civilai_access_token_expire_minutes: int = 60
    civilai_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = "postgresql+psycopg://civilai:CHANGE_ME_LOCAL_DB_PASSWORD@localhost:5432/civilai"

    civilai_storage_root: str = str(REPO_ROOT / "data" / "artifacts")
    civilai_max_upload_mb: int = Field(default=50, ge=1, le=500)

    civilai_opensees_worker_url: str = ""
    civilai_photogrammetry_worker_url: str = ""
    civilai_llm_enabled: bool = False
    civilai_llm_provider: str = ""
    civilai_llm_model: str = "gemini-2.0-flash"
    civilai_llm_api_key: str = ""

    @field_validator("civilai_storage_root", mode="after")
    @classmethod
    def _resolve_storage_root(cls, value: str) -> str:
        p = Path(value)
        if not p.is_absolute():
            return str((REPO_ROOT / p).resolve())
        return str(p)

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.civilai_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
