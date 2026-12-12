from __future__ import annotations

import base64
import os
from collections.abc import Generator
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

TEST_AES_KEY_B64 = base64.urlsafe_b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii")


def _default_test_db_url() -> str:
    return URL.create(
        drivername="postgresql+psycopg",
        username=os.environ.get("POSTGRES_USER", "btmaillens"),
        password=os.environ.get("POSTGRES_PASSWORD", "btmaillens_dev_local"),
        host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.environ.get("POSTGRES_PORT", "5435")),
        database=os.environ.get("TEST_POSTGRES_DB", "btmaillens_test"),
    ).render_as_string(hide_password=False)


def _assert_safe_test_database_url(db_url: str) -> str:
    parsed = urlparse(db_url)
    db_name = (parsed.path or "").lstrip("/")
    if not db_name.endswith("_test"):
        msg = f"Refusing to run destructive tests against non-test database: {db_name!r}"
        raise RuntimeError(msg)
    if parsed.hostname not in {"127.0.0.1", "localhost", "postgres"}:
        msg = f"Refusing to run tests against non-local host: {parsed.hostname!r}"
        raise RuntimeError(msg)
    return db_name


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or _default_test_db_url()
    _assert_safe_test_database_url(url)
    return url


@pytest.fixture(autouse=True)
def configure_test_env(monkeypatch: pytest.MonkeyPatch, test_db_url: str) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("DATABASE_URL", test_db_url)
    monkeypatch.setenv("SESSION_SECRET_KEY", "test-session-secret-key-at-least-32-bytes-long")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "test-internal-service-token-32-bytes")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", TEST_AES_KEY_B64)
    monkeypatch.setenv("BOOTSTRAP_LOCAL_SESSION_ENABLED", "false")


@pytest.fixture()
def isolated_db_engine(test_db_url: str) -> Generator[Engine, None, None]:
    expected_db = _assert_safe_test_database_url(test_db_url)
    engine = create_engine(test_db_url, pool_pre_ping=True)
    with engine.begin() as conn:
        actual_db = conn.execute(text("SELECT current_database()")).scalar_one()
        if actual_db != expected_db or not actual_db.endswith("_test"):
            msg = f"Connected database {actual_db!r} failed _test isolation guard!"
            raise RuntimeError(msg)
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    try:
        yield engine
    finally:
        engine.dispose()
