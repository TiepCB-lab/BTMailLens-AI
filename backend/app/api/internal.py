from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.public import ensure_local_account, run_fixture_sync_job
from app.config import Settings, get_settings
from app.db import get_db, get_engine
from app.gmail.sync import enforce_retention_policy, run_gmail_sync_for_account
from app.models import Job
from app.outbox import (
    ack_claimed_notification,
    claim_pending_notifications,
    fail_claimed_notification,
)
from app.schemas import (
    AckNotificationRequest,
    ClaimNotificationsRequest,
    ClaimNotificationsResponse,
    FailNotificationRequest,
    JobAcceptedResponse,
    JobStatusResponse,
    SyncRequest,
)
from app.security import AppError, require_internal_service_token
from app.worker import enqueue_or_get_active_sync_job

internal_router = APIRouter(
    prefix="/api/v1/internal",
    tags=["internal"],
    dependencies=[Depends(require_internal_service_token)],
)


@internal_router.post(
    "/sync",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_internal_sync(
    request: Request,
    payload: SyncRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JobAcceptedResponse:
    account, pref = ensure_local_account(db)
    source = (
        payload.source if payload and payload.source else settings.sync_source_default
    ).lower()
    if source == "fixtures":
        job = run_fixture_sync_job(db, account, pref)
        return JobAcceptedResponse(jobId=job.id, status=job.status)
    if account.status != "CONNECTED" or not account.encrypted_refresh_token:
        raise AppError(
            409,
            "GMAIL_NOT_CONNECTED",
            "Gmail account is not connected for live internal sync.",
        )
    job, created = enqueue_or_get_active_sync_job(db, account.id)
    if created:
        transport = getattr(request.app.state, "oauth_transport", None)
        res = run_gmail_sync_for_account(
            get_engine(),
            account_id=account.id,
            job_id=job.id,
            transport=transport,
            expected_attempt=job.attempts,
        )
        return JobAcceptedResponse(jobId=job.id, status=res.status)
    return JobAcceptedResponse(jobId=job.id, status=job.status)


@internal_router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_internal_job_status(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> JobStatusResponse:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(404, "JOB_NOT_FOUND", "Job not found.")
    return JobStatusResponse(
        id=job.id,
        type=job.type,
        status=job.status,
        attempts=job.attempts,
        summaryCounts=job.summary_counts or {},
        errorCode=job.error_code,
    )


@internal_router.post("/notifications/claim", response_model=ClaimNotificationsResponse)
def claim_notifications(
    payload: ClaimNotificationsRequest,
    db: Session = Depends(get_db),
) -> ClaimNotificationsResponse:
    items = claim_pending_notifications(db, limit=payload.limit)
    return ClaimNotificationsResponse(items=items)


@internal_router.post("/notifications/{notification_id}/ack")
def ack_notification(
    notification_id: uuid.UUID,
    payload: AckNotificationRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    row = ack_claimed_notification(
        db,
        notification_id=notification_id,
        claim_token=payload.claimToken,
        provider_message_id=payload.providerMessageId,
    )
    return {"notificationId": str(row.id), "status": row.status}


@internal_router.post("/notifications/{notification_id}/fail")
def fail_notification(
    notification_id: uuid.UUID,
    payload: FailNotificationRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    row = fail_claimed_notification(
        db,
        notification_id=notification_id,
        claim_token=payload.claimToken,
        outcome=payload.outcome,
        error_code=payload.errorCode,
    )
    return {"notificationId": str(row.id), "status": row.status}


@internal_router.post("/maintenance/retention")
def trigger_retention_cleanup(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, int]:
    return enforce_retention_policy(
        db,
        body_retention_days=settings.body_retention_days,
        metadata_retention_days=settings.metadata_retention_days,
    )
