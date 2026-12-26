from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://karvan:karvan@localhost:5432/karvan_notifications"
    jwt_secret: str = "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    jwt_issuer: str = "karvan-user-service"

    rabbitmq_url: str = "amqp://karvan:karvan@localhost:5672/%2F"
    rabbitmq_enabled: bool = True
    rabbitmq_reconnect_seconds: float = 2.0
    rabbitmq_requeue_delay_seconds: float = 1.0

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "Karvan <orders@karvan.local>"
    smtp_starttls: bool = False
    smtp_timeout_seconds: float = 10.0
    smtp_max_attempts: int = 3
    smtp_retry_base_seconds: float = 0.3

    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
