from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://fly:fly@localhost:5432/fly"
    jwt_secret: str = "dev-only-change-me"
    jwt_hours: int = 12
    cors_origins: str = "http://localhost:5173"
    hold_minutes: int = 10
    hold_sweeper: bool = True
    payment_webhook_secret: str = "dev-webhook-secret"
    ticket_secret: str = "dev-ticket-secret"
    payment_demo: bool = True
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""

    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")


settings = Settings()
