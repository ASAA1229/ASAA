import pytest
from pydantic import ValidationError

from asaa_ap.config import Settings


def test_local_frontend_cors_defaults_to_port_5173(monkeypatch):
    monkeypatch.delenv("ASAA_AP_CORS_ORIGINS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_production_rejects_sqlite_database():
    with pytest.raises(ValidationError, match="Production requires a PostgreSQL database URL"):
        Settings(environment="production", database_url="sqlite:///./production.db")


def test_production_accepts_postgresql_database():
    settings = Settings(
        environment="production",
        database_url="postgresql+psycopg://user:password@db.example.invalid/asaa",
    )
    assert settings.environment == "production"


def test_production_names_the_variable_when_database_url_is_unset(monkeypatch):
    monkeypatch.delenv("ASAA_AP_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, environment="production")
    message = str(error.value)
    assert "set ASAA_AP_DATABASE_URL" in message
    assert "is not set" in message


def test_production_rejection_never_echoes_the_database_url(monkeypatch):
    monkeypatch.setenv("ASAA_AP_ENVIRONMENT", "production")
    monkeypatch.setenv("ASAA_AP_DATABASE_URL", "postgres://u:pw@h/d")
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    message = str(error.value)
    assert "does not start with postgresql+psycopg://" in message
    assert "postgres://" not in message and "input_value" not in message
