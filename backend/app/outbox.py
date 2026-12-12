from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notification
from app.schemas import ClaimedNotificationItem
from app.security import AppError

NOTIFICATION_LEASE_SECONDS = 180
MAX_NOTIFICATION_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 60


def recover_expired_notification_claims(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> int:
    """Mark expired CLAIMED notifications as UNKNOWN to prevent blind duplicate sends."""
    ref_now = now_utc or datetime.now(UTC)
    expired = list(
        db.execute(
            select(Notification)
            .where(
                Notification.status == "CLAIMED",
                Notification.lease_until.is_not(None),
                Notification.lease_until < ref_now,
            )
            .with_for_update(skip_locked=True)
        ).scalars()
    )
    for notif in expired:
        notif.status = "UNKNOWN"
        notif.error_code = notif.error_code or "CLAIM_LEASE_EXPIRED_AMBIGUOUS"
        notif.claim_token = None
        notif.lease_until = None
    if expired:
        db.commit()
    return len(expired)


def claim_pending_notifications(
    db: Session,
    *,
    limit: int = 10,
    now_utc: datetime | None = None,
) -> list[ClaimedNotificationItem]:
    ref_now = now_utc or datetime.now(UTC)
    recover_expired_notification_claims(db, now_utc=ref_now)

    rows = list(
        db.execute(
            select(Notification)
            .where(
                Notification.status.in_(["PENDING", "RETRY_WAIT"]),
                Notification.next_run_at <= ref_now,
            )
            .order_by(Notification.created_at.asc())
            .limit(min(max(limit, 1), 50))
            .with_for_update(skip_locked=True)
        ).scalars()
    )

    claimed: list[ClaimedNotificationItem] = []
    for row in rows:
        token = secrets.token_urlsafe(24)
        row.status = "CLAIMED"
        row.claim_token = token
        row.attempts += 1
        row.lease_until = ref_now + timedelta(seconds=NOTIFICATION_LEASE_SECONDS)
        claimed.append(
            ClaimedNotificationItem(
                notificationId=row.id,
                emailId=row.email_id,
                claimToken=token,
                safeText=row.safe_text,
                dedupeKey=row.dedupe_key,
            )
        )
    if claimed:
        db.commit()
    return claimed


def ack_claimed_notification(
    db: Session,
    *,
    notification_id: uuid.UUID,
    claim_token: str,
    provider_message_id: str | None = None,
    now_utc: datetime | None = None,
) -> Notification:
    ref_now = now_utc or datetime.now(UTC)
    row = db.execute(
        select(Notification).where(Notification.id == notification_id).with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "NOTIFICATION_NOT_FOUND", "Notification not found.")
    if row.status == "SENT":
        token_hash = hashlib.sha256(claim_token.encode("utf-8")).hexdigest()
        if row.claim_token and secrets.compare_digest(row.claim_token, token_hash):
            return row
        raise AppError(
            409, "INVALID_CLAIM_STATE", "Notification claim token is invalid or expired."
        )
    if (
        row.status != "CLAIMED"
        or not row.claim_token
        or not secrets.compare_digest(
            row.claim_token,
            claim_token,
        )
    ):
        raise AppError(
            409, "INVALID_CLAIM_STATE", "Notification claim token is invalid or expired."
        )

    row.status = "SENT"
    row.sent_at = ref_now
    row.provider_message_id = provider_message_id
    row.claim_token = hashlib.sha256(claim_token.encode("utf-8")).hexdigest()
    row.lease_until = None
    row.error_code = None
    db.commit()
    db.refresh(row)
    return row


def fail_claimed_notification(
    db: Session,
    *,
    notification_id: uuid.UUID,
    claim_token: str,
    outcome: Literal["RETRYABLE", "PERMANENT", "UNKNOWN"],
    error_code: str,
    now_utc: datetime | None = None,
) -> Notification:
    ref_now = now_utc or datetime.now(UTC)
    row = db.execute(
        select(Notification).where(Notification.id == notification_id).with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "NOTIFICATION_NOT_FOUND", "Notification not found.")
    if (
        row.status != "CLAIMED"
        or not row.claim_token
        or not secrets.compare_digest(
            row.claim_token,
            claim_token,
        )
    ):
        raise AppError(
            409, "INVALID_CLAIM_STATE", "Notification claim token is invalid or expired."
        )

    row.error_code = error_code[:128]
    row.claim_token = None
    row.lease_until = None

    if outcome == "UNKNOWN":
        row.status = "UNKNOWN"
    elif outcome == "PERMANENT" or row.attempts >= MAX_NOTIFICATION_ATTEMPTS:
        row.status = "FAILED"
    else:
        row.status = "RETRY_WAIT"
        row.next_run_at = ref_now + timedelta(seconds=RETRY_BACKOFF_SECONDS * row.attempts)

    db.commit()
    db.refresh(row)
    return row
