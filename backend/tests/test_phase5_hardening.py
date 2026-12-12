from __future__ import annotations

import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_disconnect_during_oauth_refresh_remains_disconnected_after_retry(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job
    from app.security import encrypt_secret

    with Session(isolated_db_engine) as db:
        account = Account(
            google_subject="disconnect-refresh",
            email="disconnect-refresh@example.test",
            status="CONNECTED",
            encrypted_refresh_token=encrypt_secret(
                "fixture-old-refresh", get_settings().token_encryption_key
            ),
        )
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        with Session(isolated_db_engine) as db:
            account = db.get(Account, account_id)
            account.encrypted_refresh_token = None
            account.status = "DISCONNECTED"
            db.commit()
        return httpx.Response(400, json={"error": "invalid_grant"})

    first = run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=account_id,
        job_id=job_id,
        transport=httpx.MockTransport(oauth_handler),
    )
    assert first.status == "RETRY_WAIT"
    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        job.status = "RUNNING"
        job.attempts = 2
        db.commit()

    second = run_gmail_sync_for_account(isolated_db_engine, account_id=account_id, job_id=job_id)
    assert second.status == "FAILED"
    assert second.error_code == "GMAIL_NOT_CONNECTED"
    with Session(isolated_db_engine) as db:
        account = db.get(Account, account_id)
        assert account.status == "DISCONNECTED"
        assert account.encrypted_refresh_token is None


def test_concurrent_sync_requests_share_one_active_job(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from sqlalchemy import func, select

    from app.models import Account, Job
    from app.worker import enqueue_or_get_active_sync_job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="concurrent-sync", email="concurrent@example.test")
        db.add(account)
        db.commit()
        account_id = account.id

    start = threading.Barrier(2, timeout=5)

    def submit():
        with Session(isolated_db_engine) as db:
            start.wait()
            job, created = enqueue_or_get_active_sync_job(db, account_id)
            return job.id, created

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: submit(), range(2)))

    assert results[0][0] == results[1][0]
    assert sorted(created for _, created in results) == [False, True]
    with Session(isolated_db_engine) as db:
        assert db.execute(select(func.count()).select_from(Job)).scalar_one() == 1


def test_worker_error_log_does_not_include_exception_contents(monkeypatch) -> None:
    import logging

    from app.main import create_app
    from app.main import logger as app_logger

    raised = threading.Event()
    logged = threading.Event()
    messages = []

    class Capture(logging.Handler):
        def emit(self, record):
            messages.append(self.format(record))
            logged.set()

    handler = Capture()

    def fail_with_sensitive_fixture(*args, **kwargs):
        raised.set()
        raise RuntimeError("SENSITIVE-FIXTURE-DO-NOT-LOG")

    monkeypatch.setenv("WORKER_ENABLED", "true")
    monkeypatch.setattr("app.main.claim_and_run_next_job", fail_with_sensitive_fixture)
    monkeypatch.setattr(app_logger, "disabled", False)
    monkeypatch.setattr(app_logger, "level", logging.DEBUG)
    app_logger.addHandler(handler)
    try:
        with TestClient(create_app()):
            assert raised.wait(5)
            assert logged.wait(5)
    finally:
        app_logger.removeHandler(handler)
    assert any("Worker tick" in message for message in messages)
    assert all("SENSITIVE-FIXTURE-DO-NOT-LOG" not in message for message in messages)


def test_invalid_grant_from_old_token_preserves_new_connection(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job
    from app.security import encrypt_secret

    key = get_settings().token_encryption_key
    new_token = encrypt_secret("fixture-new-refresh", key)
    with Session(isolated_db_engine) as db:
        account = Account(
            google_subject="oauth-reconnected",
            email="reconnected@example.test",
            status="CONNECTED",
            encrypted_refresh_token=encrypt_secret("fixture-old-refresh", key),
        )
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        with Session(isolated_db_engine) as db:
            account = db.get(Account, account_id)
            account.encrypted_refresh_token = new_token
            account.status = "CONNECTED"
            db.commit()
        return httpx.Response(400, json={"error": "invalid_grant"})

    result = run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=account_id,
        job_id=job_id,
        transport=httpx.MockTransport(oauth_handler),
    )
    assert result.status == "RETRY_WAIT"
    with Session(isolated_db_engine) as db:
        account = db.get(Account, account_id)
        assert account.status == "CONNECTED"
        assert account.encrypted_refresh_token == new_token


def test_email_whitespace_normalization_handles_long_untrusted_line_quickly() -> None:
    code = (
        "from app.gmail.parser import normalize_email_content; "
        "r=normalize_email_content(plain_text='x'+' '*160000+'y',html_text=None); "
        "assert r.text == 'x y'"
    )
    subprocess.run(  # noqa: S603 - fixed interpreter and fixed test code
        [sys.executable, "-c", code], cwd=BACKEND_ROOT, check=True, timeout=3
    )


def test_agent_does_not_start_second_model_call_after_losing_lease(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from app.agents.graph import analyze_single_email
    from app.agents.llm import DeterministicLocalRunner
    from app.agents.validators import validate_intelligence_output
    from app.models import Account, Email, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-second-call", email="fixture@example.test")
        db.add(account)
        db.flush()
        email = Email(
            account_id=account.id,
            gmail_message_id="fixture-stale-second",
            sender="fixture",
            subject="fixture",
            received_at=datetime.now(UTC),
            body_text="Hello fixture",
            body_hash="fixture",
            status="NEW",
        )
        db.add(email)
        db.flush()
        job = Job(
            account_id=account.id, email_id=email.id, type="SYNC", status="RUNNING", attempts=1
        )
        db.add(job)
        db.commit()
        email_id, job_id = email.id, job.id

    def lose_after_intelligence(*args, **kwargs):
        result = validate_intelligence_output(*args, **kwargs)
        with Session(isolated_db_engine) as db:
            db.get(Job, job_id).attempts = 2
            db.commit()
        return result

    class CountingRunner(DeterministicLocalRunner):
        assistant_calls = 0

        def run_assistant(self, **kwargs):
            self.assistant_calls += 1
            return super().run_assistant(**kwargs)

    monkeypatch.setattr("app.agents.graph.validate_intelligence_output", lose_after_intelligence)
    runner = CountingRunner()
    result = analyze_single_email(
        isolated_db_engine, email_id=email_id, job_id=job_id, runner=runner, expected_attempt=1
    )
    assert result.error_code == "JOB_LEASE_LOST"
    assert runner.assistant_calls == 0


def test_worker_does_not_finalize_new_attempt_with_stale_agent_result(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from types import SimpleNamespace

    from app.models import Account, Email, Job
    from app.worker import claim_and_run_next_job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-worker", email="worker@example.test")
        db.add(account)
        db.flush()
        email = Email(
            account_id=account.id,
            gmail_message_id="fixture-stale-worker",
            sender="fixture",
            subject="fixture",
            received_at=datetime.now(UTC),
            body_text="fixture",
            body_hash="fixture",
            status="NEW",
        )
        db.add(email)
        db.flush()
        job = Job(
            account_id=account.id, email_id=email.id, type="ANALYZE", status="QUEUED", attempts=0
        )
        db.add(job)
        db.commit()
        job_id = job.id

    def stale_analyze(*args, **kwargs):
        with Session(isolated_db_engine) as db:
            db.get(Job, job_id).attempts = 2
            db.commit()
        return SimpleNamespace(status="PROCESSED", error_code=None)

    monkeypatch.setattr("app.worker.analyze_single_email", stale_analyze)
    assert claim_and_run_next_job(isolated_db_engine) == job_id
    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        assert job.status == "RUNNING"
        assert job.attempts == 2


def test_delayed_sync_does_not_adopt_a_newer_attempt(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="delayed-sync", email="delay@example.test")
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=2)
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id

    def should_not_exchange(*args, **kwargs):
        raise AssertionError("Stale attempt must not contact OAuth")

    monkeypatch.setattr("app.gmail.sync.exchange_google_access_token_for_sync", should_not_exchange)
    result = run_gmail_sync_for_account(
        isolated_db_engine, account_id=account_id, job_id=job_id, expected_attempt=1
    )
    assert result.error_code == "JOB_LEASE_LOST"


def test_agent_cannot_persist_result_after_losing_lease_during_model_call(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from sqlalchemy import func, select

    from app.agents.graph import analyze_single_email
    from app.agents.llm import DeterministicLocalRunner
    from app.models import Account, AgentRun, Analysis, Email, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-output", email="stale-output@example.test")
        db.add(account)
        db.flush()
        email = Email(
            account_id=account.id,
            gmail_message_id="fixture-stale-output",
            sender="fixture",
            subject="fixture",
            received_at=datetime.now(UTC),
            body_text="Hello fixture",
            body_hash="fixture",
            status="NEW",
        )
        db.add(email)
        db.flush()
        job = Job(
            account_id=account.id, email_id=email.id, type="SYNC", status="RUNNING", attempts=1
        )
        db.add(job)
        db.commit()
        email_id, job_id = email.id, job.id

    class LosingRunner(DeterministicLocalRunner):
        def run_intelligence(self, **kwargs):
            result = super().run_intelligence(**kwargs)
            with Session(isolated_db_engine) as db:
                db.get(Job, job_id).attempts = 2
                db.commit()
            return result

    outcome = analyze_single_email(
        isolated_db_engine,
        email_id=email_id,
        job_id=job_id,
        runner=LosingRunner(),
        expected_attempt=1,
    )
    assert outcome.error_code == "JOB_LEASE_LOST"
    with Session(isolated_db_engine) as db:
        assert db.execute(select(func.count()).select_from(Analysis)).scalar_one() == 0
        assert db.execute(select(func.count()).select_from(AgentRun)).scalar_one() == 0


def test_stale_oauth_invalid_grant_does_not_delete_refresh_token(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job
    from app.security import encrypt_secret

    with Session(isolated_db_engine) as db:
        account = Account(
            google_subject="oauth-fence",
            email="oauth-fence@example.test",
            status="CONNECTED",
            encrypted_refresh_token=encrypt_secret("fixture", get_settings().token_encryption_key),
        )
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id
        original_token = account.encrypted_refresh_token

    def oauth_handler(request: httpx.Request) -> httpx.Response:
        with Session(isolated_db_engine) as db:
            db.get(Job, job_id).attempts = 2
            db.commit()
        return httpx.Response(400, json={"error": "invalid_grant"})

    result = run_gmail_sync_for_account(
        isolated_db_engine,
        account_id=account_id,
        job_id=job_id,
        transport=httpx.MockTransport(oauth_handler),
    )
    assert result.error_code == "JOB_LEASE_LOST"
    with Session(isolated_db_engine) as db:
        account = db.get(Account, account_id)
        assert account.status == "CONNECTED"
        assert account.encrypted_refresh_token == original_token


def test_stale_agent_cannot_write_email_after_attempt_changes(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from app.agents.graph import analyze_single_email
    from app.gmail.parser import normalize_email_content
    from app.models import Account, Email, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="agent-fence", email="agent-fence@example.test")
        db.add(account)
        db.flush()
        email = Email(
            account_id=account.id,
            gmail_message_id="fixture-fence",
            sender="fixture",
            subject="fixture",
            received_at=datetime.now(UTC),
            body_text="",
            body_hash="x",
            status="NEW",
        )
        db.add(email)
        db.flush()
        job = Job(
            account_id=account.id, email_id=email.id, type="SYNC", status="RUNNING", attempts=1
        )
        db.add(job)
        db.commit()
        email_id, job_id = email.id, job.id

    def lose_lease(**kwargs):
        with Session(isolated_db_engine) as db:
            db.get(Job, job_id).attempts = 2
            db.commit()
        return normalize_email_content(**kwargs)

    monkeypatch.setattr("app.agents.graph.normalize_email_content", lose_lease)
    outcome = analyze_single_email(
        isolated_db_engine, email_id=email_id, job_id=job_id, expected_attempt=1
    )
    assert outcome.error_code == "JOB_LEASE_LOST"
    with Session(isolated_db_engine) as db:
        assert db.get(Email, email_id).status == "PROCESSING"


def test_stale_gmail_failure_does_not_replace_newer_job_attempt(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.gmail.sync import _mark_interrupted
    from app.models import Account, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-attempt", email="stale@example.test")
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=2)
        db.add(job)
        db.commit()
        job_id = job.id

    _mark_interrupted(isolated_db_engine, job_id, 0, expected_attempt=1)

    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        assert job.status == "RUNNING"
        assert job.attempts == 2
        assert job.error_code is None


def test_stale_oauth_result_does_not_fail_newer_job(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-oauth", email="oauth-stale@example.test")
        db.add(account)
        db.flush()
        job = Job(account_id=account.id, type="SYNC", status="RUNNING", attempts=1)
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id

    def stale_exchange(*args, **kwargs):
        with Session(isolated_db_engine) as db:
            db.get(Job, job_id).attempts = 2
            db.commit()

    monkeypatch.setattr("app.gmail.sync.exchange_google_access_token_for_sync", stale_exchange)
    result = run_gmail_sync_for_account(isolated_db_engine, account_id=account_id, job_id=job_id)
    assert result.error_code == "JOB_LEASE_LOST"
    with Session(isolated_db_engine) as db:
        assert db.get(Job, job_id).status == "RUNNING"


@pytest.mark.parametrize("loss_reason", ["new_attempt", "expired_lease"])
def test_stale_sync_does_not_advance_gmail_cursor(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch, loss_reason: str
) -> None:
    _upgrade_db(test_db_url)
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="stale-cursor", email="cursor@example.test")
        db.add(account)
        db.flush()
        job = Job(
            account_id=account.id,
            type="SYNC",
            status="RUNNING",
            attempts=1,
            lease_until=datetime.now(UTC) + timedelta(minutes=30),
        )
        db.add(job)
        db.commit()
        account_id, job_id = account.id, job.id

    monkeypatch.setattr(
        "app.gmail.sync.exchange_google_access_token_for_sync", lambda *a, **k: "fixture"
    )

    class GmailFixture:
        def __init__(self, **kwargs):
            pass

        def list_inbox_message_ids(self, **kwargs):
            with Session(isolated_db_engine) as db:
                if loss_reason == "new_attempt":
                    db.get(Job, job_id).attempts = 2
                else:
                    db.get(Job, job_id).lease_until = datetime.now(UTC) - timedelta(seconds=1)
                db.commit()
            return [], None

    monkeypatch.setattr("app.gmail.sync.GmailRestClient", GmailFixture)
    result = run_gmail_sync_for_account(isolated_db_engine, account_id=account_id, job_id=job_id)
    assert result.error_code == "JOB_LEASE_LOST"
    with Session(isolated_db_engine) as db:
        assert db.get(Account, account_id).sync_cursor_at is None
        assert db.get(Job, job_id).status == "RUNNING"


def test_running_job_lease_is_renewed_and_stops_after_ownership_changes(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.job_lease import keep_job_lease
    from app.models import Account, Job

    with Session(isolated_db_engine) as db:
        account = Account(google_subject="lease-test", email="lease@example.test")
        db.add(account)
        db.flush()
        initial = datetime.now(UTC) + timedelta(seconds=1)
        job = Job(
            account_id=account.id, type="SYNC", status="RUNNING", attempts=1, lease_until=initial
        )
        db.add(job)
        db.commit()
        job_id = job.id

    with keep_job_lease(isolated_db_engine, job_id, interval_seconds=0.05, lease_seconds=30):
        time.sleep(0.25)
        with Session(isolated_db_engine) as db:
            job = db.get(Job, job_id)
            assert job.lease_until > initial
            job.attempts = 2
            job.lease_until = initial
            db.commit()
        time.sleep(0.2)
        with Session(isolated_db_engine) as db:
            assert db.get(Job, job_id).lease_until == initial


@pytest.mark.parametrize("status_code", [429, 503])
def test_google_token_exchange_transient_http_error(
    isolated_db_engine: Engine, test_db_url: str, status_code: int
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.gmail.oauth import exchange_google_access_token_for_sync
    from app.models import Account
    from app.security import encrypt_secret

    settings = get_settings()
    transport = httpx.MockTransport(lambda request: httpx.Response(status_code))
    with Session(isolated_db_engine) as db:
        account = Account(
            google_subject="oauth-transient",
            email="oauth@example.test",
            status="CONNECTED",
            encrypted_refresh_token=encrypt_secret(
                "fixture-refresh", settings.token_encryption_key
            ),
        )
        db.add(account)
        db.commit()
        with pytest.raises(httpx.HTTPStatusError):
            exchange_google_access_token_for_sync(
                db, account, settings=settings, transport=transport
            )
        assert account.status == "CONNECTED"


def test_gmail_token_exchange_network_failure_is_retried(
    isolated_db_engine: Engine, test_db_url: str, monkeypatch
) -> None:
    _upgrade_db(test_db_url)
    from app.gmail.sync import run_gmail_sync_for_account
    from app.models import Account, Job
    from app.worker import enqueue_or_get_active_sync_job

    with Session(isolated_db_engine) as db:
        account = Account(
            google_subject="retry-sub", email="retry@example.test", status="CONNECTED"
        )
        db.add(account)
        db.commit()
        account_id = account.id
        job, _ = enqueue_or_get_active_sync_job(db, account_id)
        job_id = job.id

    def fail_exchange(*args, **kwargs):
        raise httpx.ConnectError("fixture network failure")

    monkeypatch.setattr("app.gmail.sync.exchange_google_access_token_for_sync", fail_exchange)
    result = run_gmail_sync_for_account(isolated_db_engine, account_id=account_id, job_id=job_id)
    assert result.status == "RETRY_WAIT"
    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        assert job.attempts == 1
        assert job.next_run_at > datetime.now(UTC)
        assert job.lease_until is None

    from app.worker import claim_and_run_next_job

    assert claim_and_run_next_job(isolated_db_engine) is None
    monkeypatch.setattr("app.worker.run_gmail_sync_for_account", run_gmail_sync_for_account)
    assert (
        claim_and_run_next_job(isolated_db_engine, now_utc=datetime.now(UTC) + timedelta(minutes=1))
        == job_id
    )
    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        assert job.status == "RETRY_WAIT"
        assert job.attempts == 2
    assert (
        claim_and_run_next_job(isolated_db_engine, now_utc=datetime.now(UTC) + timedelta(minutes=1))
        == job_id
    )
    with Session(isolated_db_engine) as db:
        job = db.get(Job, job_id)
        assert job.status == "FAILED"
        assert job.attempts == 3


def _upgrade_db(db_url: str) -> None:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _authed_client(app) -> tuple[TestClient, dict[str, str]]:
    from app.config import get_settings
    from app.security import SESSION_COOKIE_NAME, issue_session_cookie_and_csrf

    settings = get_settings()
    cookie_val, csrf = issue_session_cookie_and_csrf("local-owner", settings.session_secret_key)
    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE_NAME, cookie_val)
    return client, {"X-CSRF-Token": csrf}


def test_t16_strict_account_ownership_and_request_id_sanitization(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    _upgrade_db(test_db_url)
    from app.main import create_app
    from app.models import Account, Email, Job, Preference

    now = datetime.now(UTC)
    with Session(isolated_db_engine) as db:
        owner = Account(google_subject="owner-sub", email="owner@test.local", status="CONNECTED")
        foreign = Account(
            google_subject="foreign-sub",
            email="other-user@test.local",
            status="CONNECTED",
        )
        db.add_all([owner, foreign])
        db.flush()
        db.add(Preference(account_id=owner.id, language="vi"))
        foreign_email = Email(
            account_id=foreign.id,
            gmail_message_id="foreign-secret-msg",
            sender="secret@foreign.example",
            subject="CONFIDENTIAL FOREIGN ACCOUNT SUBJECT",
            received_at=now,
            body_text="Top secret body belonging to another account_id.",
            body_hash="fh-1",
            status="PROCESSED",
        )
        db.add(foreign_email)
        db.flush()
        foreign_job = Job(
            account_id=foreign.id,
            email_id=foreign_email.id,
            type="ANALYZE",
            status="SUCCEEDED",
        )
        db.add(foreign_job)
        db.commit()
        foreign_email_id = foreign_email.id
        foreign_job_id = foreign_job.id

    app = create_app()
    client, csrf = _authed_client(app)
    with client:
        # Malicious X-Request-ID header must be rejected and replaced with a clean UUID
        h_resp = client.get("/api/v1/health", headers={"X-Request-ID": "evil<script>id!!"})
        assert h_resp.status_code == 200
        returned_req_id = h_resp.headers["X-Request-ID"]
        assert "evil" not in returned_req_id
        uuid.UUID(returned_req_id)

        # T16: Foreign email & job IDs return 404 without leaking any foreign content
        r_detail = client.get(f"/api/v1/emails/{foreign_email_id}")
        assert r_detail.status_code == 404
        assert "CONFIDENTIAL" not in r_detail.text

        r_analyze = client.post(f"/api/v1/emails/{foreign_email_id}/analyze", headers=csrf)
        assert r_analyze.status_code == 404

        r_trans = client.post(
            f"/api/v1/emails/{foreign_email_id}/translations",
            headers=csrf,
            json={"language": "vi"},
        )
        assert r_trans.status_code == 404

        r_prio = client.patch(
            f"/api/v1/emails/{foreign_email_id}/priority",
            headers=csrf,
            json={"priority": "HIGH"},
        )
        assert r_prio.status_code == 404

        r_job = client.get(f"/api/v1/jobs/{foreign_job_id}")
        assert r_job.status_code == 404

        # List emails returns 0 rows for owner (foreign email excluded)
        r_list = client.get("/api/v1/emails")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 0


def test_worker_lease_recovery_and_nfr09_expired_body_translation_guard(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.main import create_app
    from app.models import Account, Email, Job, Preference
    from app.worker import claim_and_run_next_job, recover_expired_job_leases

    now = datetime.now(UTC)
    with Session(isolated_db_engine) as db:
        acc = Account(google_subject="worker-sub", email="w@test.local", status="CONNECTED")
        db.add(acc)
        db.flush()
        db.add(Preference(account_id=acc.id, language="vi"))
        em = Email(
            account_id=acc.id,
            gmail_message_id="fixture-worker-1",
            sender="Kaggle <noreply@kaggle.example>",
            subject="AI Competition Notice",
            received_at=now - timedelta(days=9),
            body_text=(
                "We invite you to play 32 browser games across 10 genres.\n"
                "Total Prize Pool: $50,000 USD.\nEntry Deadline: February 22, 2027."
            ),
            body_hash="wh-1",
            status="NEW",
        )
        db.add(em)
        db.flush()
        stalled_job = Job(
            account_id=acc.id,
            email_id=em.id,
            type="ANALYZE",
            status="RUNNING",
            attempts=1,
            lease_until=now - timedelta(minutes=2),
            next_run_at=now - timedelta(minutes=10),
        )
        db.add(stalled_job)
        db.commit()
        em_id = em.id
        job_id = stalled_job.id

    # 1. Expired job lease recovered to RETRY_WAIT and executed by worker
    recovered = recover_expired_job_leases(isolated_db_engine, now_utc=now)
    assert recovered == 1
    claimed_id = claim_and_run_next_job(isolated_db_engine, now_utc=now)
    assert claimed_id == job_id

    with Session(isolated_db_engine) as db:
        assert db.get(Job, job_id).status == "SUCCEEDED"
        assert db.get(Email, em_id).status == "PROCESSED"

    # 2. NFR09: Run retention cleanup via internal maintenance API -> 9-day-old body cleared
    app = create_app()
    client, csrf = _authed_client(app)
    svc_headers = {"Authorization": f"Bearer {get_settings().internal_service_token}"}
    with client:
        ret_resp = client.post("/api/v1/internal/maintenance/retention", headers=svc_headers)
        assert ret_resp.status_code == 200
        assert ret_resp.json()["bodies_cleared"] == 1

        # Requesting uncached translation on expired body returns 409 EMAIL_BODY_UNAVAILABLE
        tr_resp = client.post(
            f"/api/v1/emails/{em_id}/translations",
            headers=csrf,
            json={"language": "en"},
        )
        assert tr_resp.status_code == 409
        assert tr_resp.json()["code"] == "EMAIL_BODY_UNAVAILABLE"
