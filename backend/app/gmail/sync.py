from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.agents.graph import analyze_single_email
from app.config import get_settings
from app.gmail.client import GmailInvalidPageTokenError, GmailRestClient
from app.gmail.oauth import OAuthCredentialsChanged, exchange_google_access_token_for_sync
from app.gmail.parser import normalize_email_content
from app.job_lease import JobLeaseLost, keep_job_lease, require_job_lease
from app.models import Account, AgentRun, Email, Job, Preference

OVERLAP_MINUTES = 5
INITIAL_SYNC_HOURS = 24


@dataclass(frozen=True)
class SyncRunResult:
    job_id: uuid.UUID
    status: str
    error_code: str | None = None


def _lock_current_job(db: Session, job_id: uuid.UUID, attempt: int | None) -> Job | None:
    return db.execute(
        select(Job)
        .where(
            Job.id == job_id,
            Job.status == "RUNNING",
            Job.attempts == attempt,
            or_(Job.lease_until.is_(None), Job.lease_until > datetime.now(UTC)),
        )
        .with_for_update()
    ).scalar_one_or_none()


def _mark_interrupted(
    engine: Engine, job_id: uuid.UUID, fetched: int, *, expected_attempt: int | None
) -> SyncRunResult:
    with Session(engine) as db:
        job = _lock_current_job(db, job_id, expected_attempt)
        if job is None:
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
        job.status = "RETRY_WAIT" if job.attempts < 3 else "FAILED"
        if job.status == "RETRY_WAIT":
            job.next_run_at = datetime.now(UTC) + timedelta(
                seconds=10 * (2 ** max(job.attempts - 1, 0))
            )
        job.error_code = "GMAIL_SYNC_INTERRUPTED"
        job.lease_until = None
        job.summary_counts = {"fetched": fetched}
        db.commit()
        return SyncRunResult(job_id=job_id, status=job.status, error_code=job.error_code)


def _local_day_utc_bounds(now_utc: datetime, tz_name: str) -> tuple[datetime, datetime]:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
    local_now = now_utc.astimezone(tz)
    start_local = datetime.combine(local_now.date(), time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def count_llm_emails_processed_today(
    db: Session,
    *,
    account_id: uuid.UUID,
    now_utc: datetime,
    tz_name: str,
) -> int:
    day_start, day_end = _local_day_utc_bounds(now_utc, tz_name)
    stmt = (
        select(func.count(func.distinct(AgentRun.email_id)))
        .join(Email, Email.id == AgentRun.email_id)
        .where(
            Email.account_id == account_id,
            AgentRun.agent_name == "INTELLIGENCE",
            AgentRun.created_at >= day_start,
            AgentRun.created_at < day_end,
        )
    )
    return int(db.execute(stmt).scalar_one() or 0)


def run_gmail_sync_for_account(
    engine: Engine,
    *,
    account_id: uuid.UUID,
    job_id: uuid.UUID,
    transport: httpx.BaseTransport | None = None,
    now_utc: datetime | None = None,
    expected_attempt: int | None = None,
) -> SyncRunResult:
    with keep_job_lease(engine, job_id, expected_attempt=expected_attempt) as attempt:
        return _run_gmail_sync_for_account(
            engine,
            account_id=account_id,
            job_id=job_id,
            transport=transport,
            now_utc=now_utc,
            expected_attempt=attempt,
        )


def _run_gmail_sync_for_account(
    engine: Engine,
    *,
    account_id: uuid.UUID,
    job_id: uuid.UUID,
    transport: httpx.BaseTransport | None = None,
    now_utc: datetime | None = None,
    expected_attempt: int | None,
) -> SyncRunResult:
    settings = get_settings()
    effective_now = now_utc or datetime.now(UTC)

    with Session(engine) as db:
        account = db.get(Account, account_id)
        if account is None:
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="ACCOUNT_NOT_FOUND")
        if _lock_current_job(db, job_id, expected_attempt) is None:
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
        db.commit()

        def fence_account_change() -> None:
            if expected_attempt is None:
                raise JobLeaseLost
            require_job_lease(db, job_id, expected_attempt)

        try:
            access_token = exchange_google_access_token_for_sync(
                db,
                account,
                settings=settings,
                transport=transport,
                before_account_change=fence_account_change,
            )
        except JobLeaseLost:
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
        except OAuthCredentialsChanged:
            db.rollback()
            return _mark_interrupted(engine, job_id, 0, expected_attempt=expected_attempt)
        except (httpx.RequestError, httpx.HTTPStatusError):
            return _mark_interrupted(engine, job_id, 0, expected_attempt=expected_attempt)
        if not access_token:
            job_row = _lock_current_job(db, job_id, expected_attempt)
            if job_row is None:
                return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
            error_code = (
                "GMAIL_NOT_CONNECTED"
                if account.status == "DISCONNECTED"
                else "OAUTH_RECONNECT_REQUIRED"
            )
            job_row.status = "FAILED"
            job_row.error_code = error_code
            job_row.lease_until = None
            db.commit()
            return SyncRunResult(
                job_id=job_id,
                status="FAILED",
                error_code=error_code,
            )

        if account.sync_page_token and account.sync_upper_bound_at:
            upper_bound = account.sync_upper_bound_at
        else:
            if _lock_current_job(db, job_id, expected_attempt) is None:
                return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
            upper_bound = effective_now
            account.sync_upper_bound_at = upper_bound
            db.commit()

        lower_bound = (
            account.sync_cursor_at - timedelta(minutes=OVERLAP_MINUTES)
            if account.sync_cursor_at is not None
            else upper_bound - timedelta(hours=INITIAL_SYNC_HOURS)
        )
        page_token = account.sync_page_token
        pref = db.get(Preference, account_id)
        daily_limit = pref.daily_limit if pref else settings.daily_llm_limit
        tz_name = pref.timezone if pref else settings.app_timezone

    client = GmailRestClient(access_token=access_token, transport=transport)
    after_sec = max(int(lower_bound.timestamp()), 0)
    before_sec = int(upper_bound.timestamp()) + 1
    fetched_new = 0

    try:
        while True:
            try:
                msg_ids, next_page_token = client.list_inbox_message_ids(
                    after_epoch_seconds=after_sec,
                    before_epoch_seconds=before_sec,
                    max_results=settings.sync_batch_size,
                    page_token=page_token,
                )
            except GmailInvalidPageTokenError:
                page_token = None
                msg_ids, next_page_token = client.list_inbox_message_ids(
                    after_epoch_seconds=after_sec,
                    before_epoch_seconds=before_sec,
                    max_results=settings.sync_batch_size,
                    page_token=None,
                )

            with Session(engine) as db:
                existing_ids = (
                    set(
                        db.execute(
                            select(Email.gmail_message_id).where(
                                Email.account_id == account_id,
                                Email.gmail_message_id.in_(msg_ids),
                            )
                        ).scalars()
                    )
                    if msg_ids
                    else set()
                )

            new_messages = [
                client.get_message_full(mid) for mid in msg_ids if mid not in existing_ids
            ]

            with Session(engine) as db:
                active_job = _lock_current_job(db, job_id, expected_attempt)
                if active_job is None:
                    return SyncRunResult(
                        job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST"
                    )
                acc_row = db.get(Account, account_id)
                if acc_row is None:
                    return SyncRunResult(
                        job_id=job_id,
                        status="FAILED",
                        error_code="ACCOUNT_NOT_FOUND",
                    )
                for msg in new_messages:
                    dup = db.execute(
                        select(Email.id).where(
                            Email.account_id == account_id,
                            Email.gmail_message_id == msg.gmail_message_id,
                        )
                    ).scalar_one_or_none()
                    if dup is not None:
                        continue
                    norm = normalize_email_content(
                        plain_text=msg.plain_text,
                        html_text=msg.html_text,
                    )
                    db.add(
                        Email(
                            account_id=account_id,
                            gmail_message_id=msg.gmail_message_id,
                            thread_id=msg.thread_id,
                            sender=msg.sender,
                            subject=msg.subject,
                            received_at=msg.received_at,
                            body_text=norm.text if not norm.is_empty else "",
                            body_hash=norm.body_hash,
                            truncated=norm.truncated,
                            status="NEW",
                        )
                    )
                    fetched_new += 1

                if next_page_token:
                    acc_row.sync_page_token = next_page_token
                    db.commit()
                    page_token = next_page_token
                else:
                    acc_row.sync_page_token = None
                    acc_row.sync_cursor_at = upper_bound
                    acc_row.sync_upper_bound_at = None
                    db.commit()
                    break
    except Exception:
        return _mark_interrupted(engine, job_id, fetched_new, expected_attempt=expected_attempt)

    with Session(engine) as db:
        used_today = count_llm_emails_processed_today(
            db,
            account_id=account_id,
            now_utc=effective_now,
            tz_name=tz_name,
        )
        remaining_quota = max(daily_limit - used_today, 0)
        pending_emails = (
            list(
                db.execute(
                    select(Email)
                    .where(Email.account_id == account_id, Email.status == "NEW")
                    .order_by(Email.received_at.asc())
                    .limit(remaining_quota)
                ).scalars()
            )
            if remaining_quota > 0
            else []
        )
        total_pending_after = int(
            db.execute(
                select(func.count())
                .select_from(Email)
                .where(Email.account_id == account_id, Email.status == "NEW")
            ).scalar_one()
            or 0
        )

    processed = 0
    skipped = 0
    failed = 0
    for em in pending_emails:
        outcome = analyze_single_email(
            engine, email_id=em.id, job_id=job_id, expected_attempt=expected_attempt
        )
        if outcome.error_code == "JOB_LEASE_LOST":
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
        if outcome.status == "PROCESSED":
            processed += 1
        elif outcome.status.startswith("SKIPPED"):
            skipped += 1
        else:
            failed += 1

    quota_deferred = max(total_pending_after - len(pending_emails), 0)
    final_status = (
        "PARTIAL"
        if failed > 0 and (processed + skipped) > 0
        else ("FAILED" if failed > 0 else "SUCCEEDED")
    )
    with Session(engine) as db:
        job_row = _lock_current_job(db, job_id, expected_attempt)
        if job_row is not None:
            job_row.status = final_status
            job_row.error_code = None
            job_row.lease_until = None
            job_row.summary_counts = {
                "fetched": fetched_new,
                "processed": processed,
                "skipped": skipped,
                "failed": failed,
                "quotaDeferred": quota_deferred,
            }
            db.commit()
        else:
            return SyncRunResult(job_id=job_id, status="FAILED", error_code="JOB_LEASE_LOST")
    return SyncRunResult(job_id=job_id, status=final_status)


def enforce_retention_policy(
    db: Session,
    *,
    body_retention_days: int = 7,
    metadata_retention_days: int = 30,
    now_utc: datetime | None = None,
) -> dict[str, int]:
    ref_now = now_utc or datetime.now(UTC)
    body_cutoff = ref_now - timedelta(days=body_retention_days)
    meta_cutoff = ref_now - timedelta(days=metadata_retention_days)

    del_res = db.execute(delete(Email).where(Email.received_at < meta_cutoff))
    emails_deleted = int(del_res.rowcount or 0)

    upd_res = db.execute(
        update(Email)
        .where(Email.received_at < body_cutoff, Email.body_text.is_not(None))
        .values(body_text=None)
    )
    bodies_cleared = int(upd_res.rowcount or 0)
    db.commit()
    return {"bodies_cleared": bodies_cleared, "emails_deleted": emails_deleted}
