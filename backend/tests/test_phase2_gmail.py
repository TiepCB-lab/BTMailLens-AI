from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _upgrade_db(db_url: str) -> None:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _authed_client(app) -> tuple[TestClient, dict[str, str]]:
    from app.config import get_settings
    from app.security import SESSION_COOKIE_NAME, issue_session_cookie_and_csrf

    settings = get_settings()
    cookie_val, csrf = issue_session_cookie_and_csrf("local-owner", settings.session_secret_key)
    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE_NAME, cookie_val)
    return client, {"X-CSRF-Token": csrf}


def test_t01_oauth_pkce_state_denied_encryption_and_expired_token(
    isolated_db_engine: Engine,
    test_db_url: str,
    monkeypatch,
) -> None:
    _upgrade_db(test_db_url)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret-value")

    from app.gmail.oauth import exchange_google_access_token_for_sync
    from app.main import create_app
    from app.models import Account

    def mock_oauth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            form = parse_qs(request.content.decode("utf-8"))
            if form.get("grant_type") == ["authorization_code"]:
                assert "code_verifier" in form
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.mock-access",
                        "refresh_token": "1//mock-refresh-secret-token",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                    },
                )
            if form.get("grant_type") == ["refresh_token"]:
                return httpx.Response(
                    400,
                    json={
                        "error": "invalid_grant",
                        "error_description": "Token has been expired or revoked.",
                    },
                )
        if request.url.path == "/oauth2/v3/userinfo":
            return httpx.Response(
                200,
                json={"sub": "google-sub-12345", "email": "testuser@gmail.com"},
            )
        return httpx.Response(404)

    app = create_app()
    app.state.oauth_transport = httpx.MockTransport(mock_oauth_handler)
    client, _csrf = _authed_client(app)

    with client:
        # 1. Start OAuth when no refresh token stored -> includes prompt=consent + PKCE + state
        start_resp = client.get("/api/v1/auth/google/start", follow_redirects=False)
        assert start_resp.status_code == 302
        loc = start_resp.headers["location"]
        parsed_qs = parse_qs(urlparse(loc).query)
        assert "https://www.googleapis.com/auth/gmail.readonly" in parsed_qs["scope"][0]
        assert "openid" in parsed_qs["scope"][0]
        assert "email" in parsed_qs["scope"][0]
        assert parsed_qs["code_challenge_method"] == ["S256"]
        assert parsed_qs.get("prompt") == ["consent"]
        state_val = parsed_qs["state"][0]

        # 2. Consent denied -> does NOT store token, stays DISCONNECTED
        denied = client.get(
            f"/api/v1/auth/google/callback?error=access_denied&state={state_val}",
            follow_redirects=False,
        )
        assert denied.status_code in {302, 400}
        with Session(isolated_db_engine) as db:
            acc = db.execute(select(Account)).scalar_one_or_none()
            assert acc is None or acc.encrypted_refresh_token is None

        # 3. Invalid state -> rejected 400
        start2 = client.get("/api/v1/auth/google/start", follow_redirects=False)
        good_state = parse_qs(urlparse(start2.headers["location"]).query)["state"][0]
        bad_cb = client.get(
            "/api/v1/auth/google/callback?code=auth-code-1&state=tampered-state",
            follow_redirects=False,
        )
        assert bad_cb.status_code == 400
        assert bad_cb.json()["code"] == "INVALID_OAUTH_STATE"

        # 4. Successful callback -> encrypted refresh token saved, status CONNECTED
        ok_cb = client.get(
            f"/api/v1/auth/google/callback?code=auth-code-1&state={good_state}",
            follow_redirects=False,
        )
        assert ok_cb.status_code in {200, 302}

        # 5. Next OAuth start while token already exists -> does NOT force prompt=consent (M03)
        start3 = client.get("/api/v1/auth/google/start", follow_redirects=False)
        qs3 = parse_qs(urlparse(start3.headers["location"]).query)
        assert "prompt" not in qs3

    with Session(isolated_db_engine) as db:
        acc = db.execute(select(Account)).scalar_one()
        assert acc.status == "CONNECTED"
        assert acc.encrypted_refresh_token is not None
        assert "1//mock-refresh-secret-token" not in acc.encrypted_refresh_token

        # 6. Expired refresh token (invalid_grant) -> RECONNECT_REQUIRED & clears token
        token = exchange_google_access_token_for_sync(
            db,
            acc,
            transport=httpx.MockTransport(mock_oauth_handler),
        )
        assert token is None
        db.refresh(acc)
        assert acc.status == "RECONNECT_REQUIRED"
        assert acc.encrypted_refresh_token is None


def test_t02_t03_t04_gmail_pagination_crash_recovery_dedupe_and_mime(
    isolated_db_engine: Engine,
    test_db_url: str,
    monkeypatch,
) -> None:
    _upgrade_db(test_db_url)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret-value")

    from app.config import get_settings
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Email, Job, Preference
    from app.security import encrypt_secret
    from app.worker import enqueue_or_get_active_sync_job

    settings = get_settings()
    now_ms = int(datetime(2026, 12, 10, 3, 0, tzinfo=UTC).timestamp() * 1000)

    messages_payloads = {
        "gm-msg-1": {
            "id": "gm-msg-1",
            "threadId": "th-1",
            "internalDate": str(now_ms - 60_000),
            "payload": {
                "mimeType": "multipart/mixed",
                "headers": [
                    {"name": "From", "value": "Kaggle <noreply@kaggle.example>"},
                    {"name": "Subject", "value": "AI Game Agents Challenge"},
                ],
                "parts": [
                    {
                        "mimeType": "multipart/alternative",
                        "parts": [
                            {
                                "mimeType": "text/html",
                                "body": {
                                    "data": _b64url(
                                        "<html><script>evil()</script><body>"
                                        "<p>Build agents for 32 browser games across 10 genres.</p>"
                                        "<p>Prize pool: $50,000. "
                                        "Entry Deadline: February 22, 2027.</p>"
                                        "</body></html>"
                                    )
                                },
                            }
                        ],
                    },
                    {
                        "mimeType": "application/octet-stream",
                        "filename": "dangerous.exe",
                        "body": {"data": _b64url("MALWARE_BYTES_SHOULD_BE_IGNORED")},
                    },
                ],
            },
        },
        "gm-msg-2": {
            "id": "gm-msg-2",
            "threadId": "th-2",
            "internalDate": str(now_ms - 30_000),
            "payload": {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "From", "value": "Phòng Đào tạo <acad@uni.example>"},
                    {"name": "Subject", "value": "[KHẨN] Bắt buộc xác nhận lịch bảo vệ"},
                ],
                "body": {
                    "data": _b64url(
                        "Sinh viên bắt buộc xác nhận lịch bảo vệ khóa luận.\nHạn chót: 2026-12-15."
                    )
                },
            },
        },
    }

    crash_on_second_page = {"enabled": True}

    def gmail_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com" and request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "ya29.valid", "expires_in": 3600})
        if request.url.path.endswith("/users/me/messages"):
            page_tok = request.url.params.get("pageToken")
            if not page_tok:
                return httpx.Response(
                    200,
                    json={"messages": [{"id": "gm-msg-1"}], "nextPageToken": "page-2-token"},
                )
            if page_tok == "page-2-token":
                if crash_on_second_page["enabled"]:
                    raise httpx.ConnectError("Simulated network crash mid-pagination")
                return httpx.Response(
                    200,
                    json={"messages": [{"id": "gm-msg-1"}, {"id": "gm-msg-2"}]},
                )
        for mid, body in messages_payloads.items():
            if request.url.path.endswith(f"/users/me/messages/{mid}"):
                return httpx.Response(200, json=body)
        return httpx.Response(404)

    transport = httpx.MockTransport(gmail_handler)

    with Session(isolated_db_engine) as db:
        acc = Account(
            google_subject="sub-gmail-sync",
            email="syncuser@gmail.com",
            encrypted_refresh_token=encrypt_secret(
                "1//valid-refresh", settings.token_encryption_key
            ),
            cloud_llm_opt_in=True,
            status="CONNECTED",
        )
        db.add(acc)
        db.flush()
        db.add(Preference(account_id=acc.id, language="vi", topics=["ACADEMIC", "COMPETITION"]))
        db.commit()
        acc_id = acc.id

        # T02: Concurrent sync enqueue returns exact same active job
        j1, created1 = enqueue_or_get_active_sync_job(db, acc_id)
        j2, created2 = enqueue_or_get_active_sync_job(db, acc_id)
        assert created1 is True
        assert created2 is False
        assert j1.id == j2.id
        assert j1.status == "RUNNING"
        assert j1.attempts == 1
        assert j1.lease_until is not None

    # T03: First sync crashes on page 2 -> page 1 persisted, page_token saved, cursor NOT advanced
    res_crash = run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=acc_id,
        job_id=j1.id,
        transport=transport,
    )
    assert res_crash.status in {"RETRY_WAIT", "PARTIAL", "FAILED"}

    with Session(isolated_db_engine) as db:
        retry_job = db.get(Job, j1.id)
        assert retry_job.status == "RETRY_WAIT"
        assert retry_job.next_run_at > datetime.now(UTC)
        same_job, created = enqueue_or_get_active_sync_job(db, acc_id)
        assert not created
        assert same_job.id == j1.id
        acc_mid = db.get(Account, acc_id)
        assert acc_mid is not None
        assert acc_mid.sync_page_token == "page-2-token"
        assert acc_mid.sync_cursor_at is None
        count_mid = db.execute(select(func.count()).select_from(Email)).scalar_one()
        assert count_mid == 1

    # Resume after crash -> completes page 2, dedupes gm-msg-1, advances cursor, clears page_token
    crash_on_second_page["enabled"] = False
    with Session(isolated_db_engine) as db:
        j_resume = Job(
            account_id=acc_id,
            type="SYNC",
            status="RUNNING",
            attempts=1,
            error_code="GMAIL_SYNC_INTERRUPTED",
            lease_until=datetime.now(UTC) + timedelta(minutes=5),
        )
        db.add(j_resume)
        db.commit()
        j_resume_id = j_resume.id

    res_ok = run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=acc_id,
        job_id=j_resume_id,
        transport=transport,
    )
    assert res_ok.status == "SUCCEEDED"

    with Session(isolated_db_engine) as db:
        resumed_job = db.get(Job, j_resume_id)
        assert resumed_job is not None
        assert resumed_job.error_code is None
        assert resumed_job.lease_until is None
        acc_done = db.get(Account, acc_id)
        assert acc_done is not None
        assert acc_done.sync_page_token is None
        assert acc_done.sync_cursor_at is not None
        emails = list(db.execute(select(Email).order_by(Email.gmail_message_id)).scalars())
        assert [e.gmail_message_id for e in emails] == ["gm-msg-1", "gm-msg-2"]
        assert "MALWARE_BYTES" not in (emails[0].body_text or "")
        assert "evil()" not in (emails[0].body_text or "")
        assert all(e.status == "PROCESSED" for e in emails)


def test_t19_t20_quota_retention_disconnect_and_purge(
    isolated_db_engine: Engine,
    test_db_url: str,
    monkeypatch,
) -> None:
    _upgrade_db(test_db_url)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret-value")

    from app.config import get_settings
    from app.gmail.sync import enforce_retention_policy, run_gmail_sync_for_account
    from app.main import create_app
    from app.models import Account, AgentRun, Email, Job, Preference
    from app.security import encrypt_secret

    settings = get_settings()
    now_utc = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)
    now_ms = int(now_utc.timestamp() * 1000)

    def four_msgs_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29.valid", "expires_in": 3600})
        if request.url.path.endswith("/users/me/messages"):
            return httpx.Response(
                200,
                json={"messages": [{"id": f"q-msg-{i}"} for i in range(1, 5)]},
            )
        for i in range(1, 5):
            if request.url.path.endswith(f"/users/me/messages/q-msg-{i}"):
                return httpx.Response(
                    200,
                    json={
                        "id": f"q-msg-{i}",
                        "threadId": f"th-{i}",
                        "internalDate": str(now_ms - i * 1000),
                        "payload": {
                            "mimeType": "text/plain",
                            "headers": [
                                {"name": "From", "value": "Sender <s@test.example>"},
                                {"name": "Subject", "value": f"Tech update #{i} Python FastAPI"},
                            ],
                            "body": {
                                "data": _b64url(
                                    f"Python FastAPI LangGraph technical article #{i}.\n"
                                    "Helpful engineering summary details inside."
                                )
                            },
                        },
                    },
                )
        return httpx.Response(404)

    transport = httpx.MockTransport(four_msgs_handler)

    with Session(isolated_db_engine) as db:
        acc = Account(
            google_subject="sub-quota",
            email="quota@gmail.com",
            encrypted_refresh_token=encrypt_secret("1//refresh-q", settings.token_encryption_key),
            cloud_llm_opt_in=True,
            status="CONNECTED",
        )
        db.add(acc)
        db.flush()
        # T20: daily_limit = 2 -> only 2 of 4 emails processed today, 2 stay NEW
        db.add(Preference(account_id=acc.id, language="vi", daily_limit=2))
        job = Job(account_id=acc.id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job)
        db.commit()
        acc_id, job_id = acc.id, job.id

    run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=acc_id,
        job_id=job_id,
        transport=transport,
        now_utc=now_utc,
    )

    with Session(isolated_db_engine) as db:
        statuses = list(db.execute(select(Email.status)).scalars())
        assert statuses.count("PROCESSED") == 2
        assert statuses.count("NEW") == 2

        # Agent run timestamps must follow the same clock as the simulated sync.
        for run in db.execute(select(AgentRun)).scalars():
            run.created_at = now_utc
        db.commit()

        # Next day resumes and drains remaining 2 pending emails
        job_next = Job(account_id=acc_id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job_next)
        db.commit()
        job_next_id = job_next.id

    run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=acc_id,
        job_id=job_next_id,
        transport=transport,
        now_utc=now_utc + timedelta(days=1),
    )

    with Session(isolated_db_engine) as db:
        statuses_day2 = list(db.execute(select(Email.status)).scalars())
        assert statuses_day2.count("PROCESSED") == 4

        # T19: Retention -> 8-day-old email loses body_text; 31-day-old email deleted
        all_emails = list(db.execute(select(Email).order_by(Email.gmail_message_id)).scalars())
        all_emails[0].received_at = now_utc - timedelta(days=8)
        all_emails[1].received_at = now_utc - timedelta(days=31)
        db.commit()

        purged_stats = enforce_retention_policy(db, now_utc=now_utc)
        assert purged_stats["bodies_cleared"] >= 1
        assert purged_stats["emails_deleted"] >= 1

    # T19: Disconnect & explicit account data purge via REST API
    app = create_app()
    app.state.oauth_transport = transport
    client, csrf = _authed_client(app)
    with client:
        disc = client.delete("/api/v1/account/connection", headers=csrf)
        assert disc.status_code == 204

        blocked_sync = client.post("/api/v1/sync", headers=csrf, json={"source": "gmail"})
        assert blocked_sync.status_code == 409

        purge_resp = client.request(
            "DELETE",
            "/api/v1/account/data",
            headers=csrf,
            json={"confirm": "DELETE"},
        )
        assert purge_resp.status_code == 204

    with Session(isolated_db_engine) as db:
        assert db.execute(select(func.count()).select_from(Email)).scalar_one() == 0
        acc_after = db.get(Account, acc_id)
        assert acc_after is not None
        assert acc_after.encrypted_refresh_token is None
        assert acc_after.status == "DISCONNECTED"
