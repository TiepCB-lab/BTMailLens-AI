from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TABLES = {
    "accounts",
    "preferences",
    "emails",
    "analyses",
    "deadlines",
    "translations",
    "jobs",
    "agent_runs",
    "notifications",
}


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_and_downgrade_on_isolated_test_db(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    cfg = _alembic_config(test_db_url)
    command.upgrade(cfg, "head")

    inspector = inspect(isolated_db_engine)
    tables = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(tables)

    account_cols = {c["name"] for c in inspector.get_columns("accounts")}
    assert {
        "google_subject",
        "encrypted_refresh_token",
        "cloud_llm_opt_in",
        "sync_cursor_at",
        "sync_page_token",
        "sync_upper_bound_at",
    }.issubset(account_cols)

    analysis_cols = {c["name"] for c in inspector.get_columns("analyses")}
    assert {
        "requires_action",
        "warnings",
        "safe_notification_text",
        "ai_priority",
        "user_priority",
    }.issubset(analysis_cols)

    job_cols = {c["name"] for c in inspector.get_columns("jobs")}
    assert {"summary_counts", "lease_until", "next_run_at", "error_code"}.issubset(job_cols)

    notif_cols = {c["name"] for c in inspector.get_columns("notifications")}
    assert {
        "dedupe_key",
        "safe_text",
        "claim_token",
        "lease_until",
        "provider_message_id",
        "error_code",
    }.issubset(notif_cols)

    email_uniques = [set(u["column_names"]) for u in inspector.get_unique_constraints("emails")]
    assert {"account_id", "gmail_message_id"} in email_uniques

    trans_uniques = [
        set(u["column_names"]) for u in inspector.get_unique_constraints("translations")
    ]
    assert {"email_id", "language", "body_hash"} in trans_uniques

    command.downgrade(cfg, "base")
    after_down = set(inspect(isolated_db_engine).get_table_names())
    assert EXPECTED_TABLES.isdisjoint(after_down)

    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES.issubset(set(inspect(isolated_db_engine).get_table_names()))


def test_health_endpoints_and_error_envelope(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    command.upgrade(_alembic_config(test_db_url), "head")
    from app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        for path in ("/health", "/api/v1/health"):
            resp = client.get(path, headers={"X-Request-ID": "req-health-001"})
            assert resp.status_code == 200
            assert resp.headers["X-Request-ID"] == "req-health-001"
            body = resp.json()
            assert body["status"] == "ok"
            assert body["database"] == "up"
            assert body["version"] == "0.3.0"

        missing = client.get("/api/v1/does-not-exist")
        assert missing.status_code in {401, 404}
        err = missing.json()
        assert {"code", "message", "requestId"} == set(err.keys())
        assert err["requestId"]


def test_browser_endpoints_fail_closed_and_enforce_csrf(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    command.upgrade(_alembic_config(test_db_url), "head")
    from app.config import get_settings
    from app.main import create_app
    from app.security import SESSION_COOKIE_NAME, issue_session_cookie_and_csrf

    app = create_app()
    settings = get_settings()

    with TestClient(app) as client:
        for method, path in (
            ("GET", "/api/v1/account"),
            ("GET", "/api/v1/settings"),
            ("GET", "/api/v1/emails"),
            ("POST", "/api/v1/sync"),
            ("DELETE", "/api/v1/account/connection"),
        ):
            r = client.request(method, path)
            assert r.status_code == 401, f"{method} {path} did not fail closed"
            assert r.json()["code"] == "UNAUTHENTICATED"

        session_value, csrf_token = issue_session_cookie_and_csrf(
            subject="local-owner",
            secret_key=settings.session_secret_key,
        )
        client.cookies.set(SESSION_COOKIE_NAME, session_value)

        acc_resp = client.get("/api/v1/account")
        assert acc_resp.status_code == 200
        assert acc_resp.json()["status"] == "DISCONNECTED"
        assert acc_resp.json()["csrfToken"] == csrf_token

        no_csrf = client.post("/api/v1/sync")
        assert no_csrf.status_code == 403
        assert no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

        bad_csrf = client.post("/api/v1/sync", headers={"X-CSRF-Token": "wrong-token"})
        assert bad_csrf.status_code == 403
        assert bad_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"


def test_internal_endpoints_fail_closed_and_reject_cookies(
    isolated_db_engine: Engine,
    test_db_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(_alembic_config(test_db_url), "head")
    from app.config import get_settings
    from app.main import create_app
    from app.security import SESSION_COOKIE_NAME, issue_session_cookie_and_csrf

    job_id = uuid.uuid4()
    notif_id = uuid.uuid4()
    internal_calls = [
        ("POST", "/api/v1/internal/sync", None),
        ("POST", "/api/v1/internal/maintenance/retention", None),
        ("GET", f"/api/v1/internal/jobs/{job_id}", None),
        ("POST", "/api/v1/internal/notifications/claim", {"limit": 10}),
        (
            "POST",
            f"/api/v1/internal/notifications/{notif_id}/ack",
            {"claimToken": "tok", "providerMessageId": "1"},
        ),
        (
            "POST",
            f"/api/v1/internal/notifications/{notif_id}/fail",
            {"claimToken": "tok", "outcome": "UNKNOWN", "errorCode": "TIMEOUT"},
        ),
    ]

    app = create_app()
    settings = get_settings()
    session_value, csrf_token = issue_session_cookie_and_csrf(
        subject="local-owner",
        secret_key=settings.session_secret_key,
    )

    with TestClient(app) as client:
        client.cookies.set(SESSION_COOKIE_NAME, session_value)
        for method, path, payload in internal_calls:
            r_cookie_only = client.request(
                method,
                path,
                json=payload,
                headers={"X-CSRF-Token": csrf_token},
            )
            assert r_cookie_only.status_code == 401
            assert r_cookie_only.json()["code"] == "INTERNAL_AUTH_REQUIRED"

            r_bad_token = client.request(
                method,
                path,
                json=payload,
                headers={"Authorization": "Bearer wrong-token"},
            )
            assert r_bad_token.status_code == 403
            assert r_bad_token.json()["code"] == "INVALID_SERVICE_TOKEN"

        r_valid_job = client.get(
            f"/api/v1/internal/jobs/{job_id}",
            headers={"Authorization": f"Bearer {settings.internal_service_token}"},
        )
        assert r_valid_job.status_code == 404
        assert r_valid_job.json()["code"] == "JOB_NOT_FOUND"

    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "")
    app_unconfigured = create_app()
    with TestClient(app_unconfigured) as client2:
        r_unconfigured = client2.post(
            "/api/v1/internal/sync",
            headers={"Authorization": "Bearer anything"},
        )
        assert r_unconfigured.status_code == 503
        assert r_unconfigured.json()["code"] == "SERVICE_AUTH_NOT_CONFIGURED"


def test_aes_gcm_encryption_roundtrip_and_tamper_detection() -> None:
    from app.config import get_settings
    from app.security import TokenEncryptionError, decrypt_secret, encrypt_secret

    key_b64 = get_settings().token_encryption_key
    plaintext = "1//0g-synthetic-refresh-token-value"
    c1 = encrypt_secret(plaintext, key_b64)
    c2 = encrypt_secret(plaintext, key_b64)
    assert c1 != c2
    assert plaintext not in c1
    assert decrypt_secret(c1, key_b64) == plaintext

    tampered = c1[:-4] + ("AAAA" if not c1.endswith("AAAA") else "BBBB")
    with pytest.raises(TokenEncryptionError):
        decrypt_secret(tampered, key_b64)


def test_database_url_fails_closed_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import get_settings

    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    with pytest.raises(RuntimeError, match="Database credentials are not configured"):
        get_settings().resolved_database_url()
