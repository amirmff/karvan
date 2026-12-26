from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mongo_url: str = "mongodb://localhost:27017"
    mongo_db: str = "karvan_products"
    jwt_secret: str = "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    jwt_issuer: str = "karvan-user-service"
    seed_catalog: bool = True
    log_level: str = "INFO"
    mongo_timeout_ms: int = 3000
    startup_retry_seconds: float = 20.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )
