from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    database_url: str = f"sqlite:///{(ROOT_DIR / 'backend' / 'app.db').as_posix()}"
    frontend_dist: Path = ROOT_DIR / "frontend" / "dist"
    cors_origins: str = "http://localhost:5173"
    # Load data/*.csv (and data/email_results.json) on startup when the database has no startups.
    seed_on_start: bool = True

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from: str = ""
    # Test emails are only ever delivered to this address.
    my_email: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
