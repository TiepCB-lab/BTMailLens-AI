from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.agents.graph import analyze_single_email
from app.gmail.sync import run_gmail_sync_for_account
from app.job_lease import JobLeaseLost, keep_job_lease, require_job_lease
from app.models import Account, Job

JOB_LEASE_SECONDS = 1800
MAX_JOB_ATTEMPTS = 3


def enqueue_or_get_active_sync_job(db: Session, account_id: uuid.UUID) -> tuple[Job, bool]:
    """Atomically return an active SYNC job if one exists, otherwise enqueue a new one."""
    db.execute(select(Account).where(Account.id == account_id).with_for_update()).scalar_one()
    existing = db.execute(
        select(Job)
        .where(
            Job.account_id == account_id,
            Job.type == "SYNC",
            Job.status.in_(["QUEUED", "RUNNING", "RETRY_WAIT"]),
        )
        .order_by(Job.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    now = datetime.now(UTC)
    job = Job(
        account_id=account_id,
        type="SYNC",
        status="RUNNING",
        attempts=1,
        lease_until=now + timedelta(seconds=JOB_LEASE_SECONDS),
        next_run_at=now,
        summary_counts={},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, True


def recover_expired_job_leases(engine: Engine, *, now_utc: datetime | None = None) -> int:
    ref_now = now_utc or datetime.now(UTC)
    recovered = 0
    with Session(engine) as db:
        expired_jobs = list(
            db.execute(
                select(Job)
                .where(
                    Job.status == "RUNNING",
                    Job.lease_until.is_not(None),
                    Job.lease_until < ref_now,
                )
                .with_for_update(skip_locked=True)
            ).scalars()
        )
        for job in expired_jobs:
            if job.attempts >= MAX_JOB_ATTEMPTS:
                job.status = "FAILED"
                job.error_code = job.error_code or "LEASE_EXPIRED_MAX_ATTEMPTS"
            else:
                job.status = "RETRY_WAIT"
                job.next_run_at = ref_now
            job.lease_until = None
            recovered += 1
        if recovered:
            db.commit()
    return recovered


def claim_and_run_next_job(engine: Engine, *, now_utc: datetime | None = None) -> uuid.UUID | None:
    ref_now = now_utc or datetime.now(UTC)
    recover_expired_job_leases(engine, now_utc=ref_now)

    with Session(engine) as db:
        job = db.execute(
            select(Job)
            .where(
                Job.status.in_(["QUEUED", "RETRY_WAIT"]),
                Job.next_run_at <= ref_now,
            )
            .order_by(Job.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if job is None:
            return None
        job.status = "RUNNING"
        job.attempts += 1
        job.lease_until = ref_now + timedelta(seconds=JOB_LEASE_SECONDS)
        job_id = job.id
        claimed_attempt = job.attempts
        job_type = job.type
        account_id = job.account_id
        email_id = job.email_id
        db.commit()

    if job_type == "SYNC":
        run_gmail_sync_for_account(
            engine, account_id=account_id, job_id=job_id, expected_attempt=claimed_attempt
        )
    elif job_type == "ANALYZE" and email_id is not None:
        with keep_job_lease(engine, job_id, expected_attempt=claimed_attempt):
            outcome = analyze_single_email(
                engine, email_id=email_id, job_id=job_id, expected_attempt=claimed_attempt
            )
        with Session(engine) as db:
            try:
                require_job_lease(db, job_id, claimed_attempt)
            except JobLeaseLost:
                return job_id
            j_row = db.get(Job, job_id)
            if j_row is not None:
                j_row.status = "FAILED" if outcome.status == "FAILED" else "SUCCEEDED"
                j_row.error_code = outcome.error_code
                j_row.lease_until = None
                db.commit()
    return job_id
