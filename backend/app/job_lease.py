from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Job

logger = logging.getLogger(__name__)


class JobLeaseLost(Exception):
    """A newer attempt owns the job or its lease expired."""


def require_job_lease(db: Session, job_id: uuid.UUID, attempt: int) -> None:
    job = db.execute(
        select(Job.id)
        .where(
            Job.id == job_id,
            Job.status == "RUNNING",
            Job.attempts == attempt,
            or_(Job.lease_until.is_(None), Job.lease_until > datetime.now(UTC)),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if job is None:
        raise JobLeaseLost


@contextmanager
def keep_job_lease(
    engine: Engine,
    job_id: uuid.UUID,
    *,
    interval_seconds: float = 60,
    lease_seconds: int = 1800,
    expected_attempt: int | None = None,
) -> Iterator[int | None]:
    with Session(engine) as db:
        attempt = (
            expected_attempt
            if expected_attempt is not None
            else db.execute(select(Job.attempts).where(Job.id == job_id)).scalar_one_or_none()
        )
    stopped = threading.Event()

    def renew() -> None:
        while not stopped.wait(interval_seconds):
            now = datetime.now(UTC)
            try:
                with Session(engine) as db:
                    result = db.execute(
                        update(Job)
                        .where(
                            Job.id == job_id,
                            Job.status == "RUNNING",
                            Job.attempts == attempt,
                            Job.lease_until > now,
                        )
                        .values(lease_until=now + timedelta(seconds=lease_seconds))
                    )
                    db.commit()
                    if result.rowcount == 0:
                        return
            except SQLAlchemyError:
                logger.warning("Job lease renewal failed; will retry.")

    thread = threading.Thread(target=renew, name="btmaillens-lease", daemon=True)
    if attempt is not None:
        thread.start()
    try:
        yield attempt
    finally:
        stopped.set()
        if thread.is_alive():
            thread.join(timeout=2)
