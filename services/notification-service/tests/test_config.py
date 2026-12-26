from notification_service.config import Settings

DOCUMENTED_ENV = [
    "DATABASE_URL",
    "JWT_SECRET",
    "JWT_ISSUER",
    "RABBITMQ_URL",
    "RABBITMQ_ENABLED",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "SMTP_FROM",
    "SMTP_STARTTLS",
    "LOG_LEVEL",
]


def test_settings_defaults_match_the_contract(monkeypatch):
    for name in DOCUMENTED_ENV:
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert (
        settings.database_url
        == "postgresql+psycopg://karvan:karvan@localhost:5432/karvan_notifications"
    )
    assert settings.jwt_issuer == "karvan-user-service"
    assert (
        settings.jwt_secret
        == "karvan-local-dev-jwt-secret-change-me-0123456789abcdef"
    )
    assert settings.rabbitmq_url == "amqp://karvan:karvan@localhost:5672/%2F"
    assert settings.rabbitmq_enabled is True
    assert settings.smtp_host == "localhost"
    assert settings.smtp_port == 1025
    assert settings.smtp_username is None
    assert settings.smtp_password is None
    assert settings.smtp_from == "Karvan <orders@karvan.local>"
    assert settings.smtp_starttls is False
    assert settings.smtp_max_attempts == 3
    assert settings.smtp_retry_base_seconds == 0.3


def test_settings_read_the_documented_environment_variables(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/testdb")
    monkeypatch.setenv("JWT_SECRET", "another-long-secret-for-tests-0123456789")
    monkeypatch.setenv("JWT_ISSUER", "issuer-from-env")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@rabbit:5672/%2F")
    monkeypatch.setenv("RABBITMQ_ENABLED", "false")
    monkeypatch.setenv("SMTP_HOST", "mailpit")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setenv("SMTP_FROM", "Karvan <no-reply@example.com>")
    monkeypatch.setenv("SMTP_STARTTLS", "true")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/testdb"
    assert settings.jwt_secret == "another-long-secret-for-tests-0123456789"
    assert settings.jwt_issuer == "issuer-from-env"
    assert settings.rabbitmq_url == "amqp://guest:guest@rabbit:5672/%2F"
    assert settings.rabbitmq_enabled is False
    assert settings.smtp_host == "mailpit"
    assert settings.smtp_port == 2525
    assert settings.smtp_username == "mailer"
    assert settings.smtp_password == "smtp-secret"
    assert settings.smtp_from == "Karvan <no-reply@example.com>"
    assert settings.smtp_starttls is True
    assert settings.log_level == "debug"
