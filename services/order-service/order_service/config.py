from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://karvan:karvan@localhost:5432/karvan_orders"
    jwt_secret: str = "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    jwt_issuer: str = "karvan-user-service"
    product_service_url: str = "http://localhost:8002"
    payment_service_url: str = "http://localhost:8004"
    upstream_timeout_seconds: float = 1.5
    product_max_attempts: int = 2
    payment_max_attempts: int = 3
    payment_backoff_base_seconds: float = 0.2
    circuit_failure_threshold: int = 3
    circuit_recovery_seconds: float = 15.0
    shipping_flat_cents: int = 599
    free_shipping_threshold_cents: int = 10000
    outbox_publisher_enabled: bool = True
    outbox_poll_interval_seconds: float = 1.0
    rabbitmq_url: str = "amqp://karvan:karvan@localhost:5672/%2F"
    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
