from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


def _upgrade_db(db_url: str) -> None:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _service_headers() -> dict[str, str]:
    from app.config import get_settings

    return {"Authorization": f"Bearer {get_settings().internal_service_token}"}


def test_important_email_list_after_two_fixture_syncs(
    isolated_db_engine: Engine, test_db_url: str
) -> None:
    _upgrade_db(test_db_url)
    from app.config import get_settings
    from app.main import create_app
    from app.security import SESSION_COOKIE_NAME, issue_session_cookie_and_csrf

    cookie, csrf = issue_session_cookie_and_csrf("local-owner", get_settings().session_secret_key)
    with TestClient(create_app()) as client:
        client.cookies.set(SESSION_COOKIE_NAME, cookie)
        for _ in range(2):
            response = client.post(
                "/api/v1/sync", headers={"X-CSRF-Token": csrf}, json={"source": "fixtures"}
            )
            assert response.status_code == 202
        result = client.get("/api/v1/emails", params={"priority": "HIGH", "status": "PROCESSED"})
        assert result.status_code == 200
        items = result.json()["items"]
        ids = [item["gmailMessageId"] for item in items]
        assert "fixture-02-urgent-academic" in ids
        assert "fixture-08-otp" not in ids
        assert len(ids) == len(set(ids))


def test_t11_t12_t18_two_scheduled_n8n_cycles_and_idempotent_claim_ack(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    _upgrade_db(test_db_url)
    from app.main import create_app
    from app.models import Account, Email, Notification, Preference

    with Session(isolated_db_engine) as db:
        acc = Account(
            google_subject="local-single-user",
            email="student@test.local",
            status="DISCONNECTED",
        )
        db.add(acc)
        db.flush()
        db.add(
            Preference(
                account_id=acc.id,
                language="vi",
                topics=["ACADEMIC", "CAREER", "COMPETITION", "TECHNOLOGY"],
                telegram_enabled=True,
                daily_limit=50,
            )
        )
        db.commit()

    app = create_app()
    headers = _service_headers()

    with TestClient(app) as client:
        # Cycle 1: n8n triggers internal sync (fixtures fallback mode) -> polls job -> claims outbox
        r_sync1 = client.post(
            "/api/v1/internal/sync",
            headers=headers,
            json={"source": "fixtures"},
        )
        assert r_sync1.status_code == 202
        job1_id = r_sync1.json()["jobId"]

        r_job1 = client.get(f"/api/v1/internal/jobs/{job1_id}", headers=headers)
        assert r_job1.status_code == 200
        assert r_job1.json()["status"] == "SUCCEEDED"

        r_claim1 = client.post(
            "/api/v1/internal/notifications/claim",
            headers=headers,
            json={"limit": 10},
        )
        assert r_claim1.status_code == 200
        claimed_items = r_claim1.json()["items"]
        # Urgent academic + career interview are HIGH -> claimed; OTP sensitive email NOT in outbox!
        assert len(claimed_items) == 2
        for item in claimed_items:
            assert "849201" not in item["safeText"]
            assert "OTP" not in item["safeText"]

        # T12: Immediate second claim while items are leased returns 0 items
        r_claim_dup = client.post(
            "/api/v1/internal/notifications/claim",
            headers=headers,
            json={"limit": 10},
        )
        assert r_claim_dup.status_code == 200
        assert r_claim_dup.json()["items"] == []

        # Wrong claimToken rejected with 409
        first = claimed_items[0]
        r_bad_ack = client.post(
            f"/api/v1/internal/notifications/{first['notificationId']}/ack",
            headers=headers,
            json={"claimToken": "wrong-claim-token", "providerMessageId": "tg-100"},
        )
        assert r_bad_ack.status_code == 409

        # Ack all claimed items (and verify repeat ack is idempotent -> T12)
        for idx, item in enumerate(claimed_items, start=1):
            r_ack = client.post(
                f"/api/v1/internal/notifications/{item['notificationId']}/ack",
                headers=headers,
                json={"claimToken": item["claimToken"], "providerMessageId": f"tg-{idx}"},
            )
            assert r_ack.status_code == 200
            assert r_ack.json()["status"] == "SENT"

        r_ack_repeat = client.post(
            f"/api/v1/internal/notifications/{first['notificationId']}/ack",
            headers=headers,
            json={"claimToken": first["claimToken"], "providerMessageId": "tg-1"},
        )
        assert r_ack_repeat.status_code == 200
        assert r_ack_repeat.json()["status"] == "SENT"

        r_ack_wrong_token = client.post(
            f"/api/v1/internal/notifications/{first['notificationId']}/ack",
            headers=headers,
            json={"claimToken": "wrong-claim-token", "providerMessageId": "tg-1"},
        )
        assert r_ack_wrong_token.status_code == 409

        # T18 Cycle 2: Next 10-minute scheduled run -> no duplicate emails, 0 new notifications!
        r_sync2 = client.post(
            "/api/v1/internal/sync",
            headers=headers,
            json={"source": "fixtures"},
        )
        assert r_sync2.status_code == 202
        r_claim2 = client.post(
            "/api/v1/internal/notifications/claim",
            headers=headers,
            json={"limit": 10},
        )
        assert r_claim2.status_code == 200
        assert r_claim2.json()["items"] == []

    # T11 double-check: OTP email exists in emails as SKIPPED_SENSITIVE and has 0 notifications
    with Session(isolated_db_engine) as db:
        otp_em = db.execute(
            select(Email).where(Email.gmail_message_id == "fixture-08-otp")
        ).scalar_one()
        assert otp_em.status == "SKIPPED_SENSITIVE"
        otp_notif = db.execute(
            select(Notification).where(Notification.email_id == otp_em.id)
        ).scalar_one_or_none()
        assert otp_notif is None


def test_t13_retryable_permanent_and_ambiguous_unknown_outcomes(
    isolated_db_engine: Engine,
    test_db_url: str,
) -> None:
    _upgrade_db(test_db_url)
    from app.main import create_app
    from app.models import Account, Email, Notification
    from app.outbox import recover_expired_notification_claims

    now = datetime.now(UTC)
    with Session(isolated_db_engine) as db:
        acc = Account(google_subject="sub-outbox", email="o@test.local", status="CONNECTED")
        db.add(acc)
        db.flush()
        em1 = Email(
            account_id=acc.id,
            gmail_message_id="m-out-1",
            sender="a@test.local",
            subject="High 1",
            received_at=now,
            body_hash="h1",
            status="PROCESSED",
        )
        em2 = Email(
            account_id=acc.id,
            gmail_message_id="m-out-2",
            sender="a@test.local",
            subject="High 2",
            received_at=now,
            body_hash="h2",
            status="PROCESSED",
        )
        em3 = Email(
            account_id=acc.id,
            gmail_message_id="m-out-3",
            sender="a@test.local",
            subject="High 3",
            received_at=now,
            body_hash="h3",
            status="PROCESSED",
        )
        db.add_all([em1, em2, em3])
        db.flush()
        n_retry = Notification(
            email_id=em1.id,
            dedupe_key="high:1",
            safe_text="Safe alert 1",
            status="PENDING",
            next_run_at=now - timedelta(seconds=1),
        )
        n_unknown = Notification(
            email_id=em2.id,
            dedupe_key="high:2",
            safe_text="Safe alert 2",
            status="PENDING",
            next_run_at=now - timedelta(seconds=1),
        )
        n_expired = Notification(
            email_id=em3.id,
            dedupe_key="high:3",
            safe_text="Safe alert 3",
            status="CLAIMED",
            claim_token="expired-tok",
            attempts=1,
            lease_until=now - timedelta(seconds=10),
            next_run_at=now - timedelta(minutes=5),
        )
        db.add_all([n_retry, n_unknown, n_expired])
        db.commit()
        n_expired_id = n_expired.id

        # Expired claim lease must transition to UNKNOWN (send may have occurred!)
        recovered = recover_expired_notification_claims(db, now_utc=now)
        assert recovered == 1
        exp_row = db.get(Notification, n_expired_id)
        assert exp_row is not None
        assert exp_row.status == "UNKNOWN"

    app = create_app()
    headers = _service_headers()
    with TestClient(app) as client:
        claimed = client.post(
            "/api/v1/internal/notifications/claim",
            headers=headers,
            json={"limit": 10},
        ).json()["items"]
        assert len(claimed) == 2

        by_key = {c["dedupeKey"]: c for c in claimed}

        # 1. Definite 429/5xx -> RETRYABLE -> RETRY_WAIT
        c1 = by_key["high:1"]
        r_fail_retry = client.post(
            f"/api/v1/internal/notifications/{c1['notificationId']}/fail",
            headers=headers,
            json={
                "claimToken": c1["claimToken"],
                "outcome": "RETRYABLE",
                "errorCode": "TELEGRAM_429",
            },
        )
        assert r_fail_retry.status_code == 200
        assert r_fail_retry.json()["status"] == "RETRY_WAIT"

        # 2. T13: Ambiguous network timeout -> UNKNOWN -> never blindly reclaimed!
        c2 = by_key["high:2"]
        r_fail_unk = client.post(
            f"/api/v1/internal/notifications/{c2['notificationId']}/fail",
            headers=headers,
            json={
                "claimToken": c2["claimToken"],
                "outcome": "UNKNOWN",
                "errorCode": "TELEGRAM_NETWORK_TIMEOUT",
            },
        )
        assert r_fail_unk.status_code == 200
        assert r_fail_unk.json()["status"] == "UNKNOWN"

        # Claim again immediately -> UNKNOWN is NOT reclaimed, RETRY_WAIT waits for next_run_at
        reclaim = client.post(
            "/api/v1/internal/notifications/claim",
            headers=headers,
            json={"limit": 10},
        ).json()["items"]
        assert all(item["dedupeKey"] != "high:2" for item in reclaim)


def test_wf01_n8n_export_valid_and_credential_free() -> None:
    wf_path = REPO_ROOT / "automation" / "workflows" / "WF01-email-monitoring.json"
    assert wf_path.is_file(), "WF01-email-monitoring.json must exist"
    raw = wf_path.read_text(encoding="utf-8")
    wf = json.loads(raw)

    assert wf["name"]
    nodes = wf["nodes"]
    node_types = {n["type"] for n in nodes}
    assert "n8n-nodes-base.scheduleTrigger" in node_types
    assert "n8n-nodes-base.manualTrigger" in node_types
    assert "n8n-nodes-base.httpRequest" in node_types
    assert "n8n-nodes-base.telegram" not in node_types
    sync_node = next(n for n in nodes if n["name"] == "Trigger Internal Sync")
    assert sync_node.get("onError", "stopWorkflow") == "stopWorkflow"
    assert sync_node["parameters"]["options"]["timeout"] >= 600_000
    assert (
        wf["settings"]["executionTimeout"]
        > sync_node["parameters"]["options"]["timeout"] / 1000 + 50
    )
    assert wf["settings"]["saveDataSuccessExecution"] == "all"

    # Must contain zero hardcoded credentials or real tokens
    lowered = raw.lower()
    assert "test-internal-service-token" not in lowered
    assert "/internal/sync" in raw
    assert "/internal/jobs/" in raw
    assert "/internal/notifications/claim" not in raw
    assert "/ack" not in raw
    assert "/fail" not in raw
