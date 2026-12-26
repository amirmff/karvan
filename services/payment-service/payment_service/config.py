from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://karvan:karvan@localhost:5432/karvan_payments"
    jwt_secret: str = "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    jwt_issuer: str = "karvan-user-service"
    payment_timeout_delay_seconds: float = Field(default=4.0, ge=0)
    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
