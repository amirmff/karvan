from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://karvan:karvan@localhost:5432/karvan_users"
    jwt_secret: str = "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    jwt_issuer: str = "karvan-user-service"
    access_token_ttl_seconds: int = 1800
    refresh_token_ttl_seconds: int = 604800
    seed_admin: bool = True
    admin_email: str = "admin@karvan.store"
    admin_password: str = "KarvanAdmin!2026"
    admin_name: str = "Karvan Admin"
    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
