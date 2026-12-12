from __future__ import annotations

import uuid
from typing import Literal, cast

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.agents.graph import analyze_single_email, translate_single_email
from app.config import Settings, get_settings
from app.db import check_database_health, get_db, get_engine
from app.gmail.fixtures import get_synthetic_fixtures
from app.gmail.oauth import (
    OAUTH_STATE_COOKIE_NAME,
    OAUTH_STATE_TTL_SECONDS,
    complete_google_oauth_callback,
    create_oauth_authorization_url,
    disconnect_google_account,
    verify_oauth_state_cookie,
)
from app.gmail.parser import normalize_email_content
from app.gmail.sync import run_gmail_sync_for_account
from app.models import (
    Account,
    AgentRun,
    Analysis,
    Deadline,
    Email,
    Job,
    Preference,
    Translation,
)
from app.schemas import (
    AccountStatusResponse,
    AgentRunDto,
    AnalysisDto,
    DeadlineDto,
    EmailDetailResponse,
    EmailListItemDto,
    HealthResponse,
    JobAcceptedResponse,
    JobStatusResponse,
    LanguageType,
    PagedEmailsResponse,
    PriorityOverrideRequest,
    PriorityOverrideResponse,
    PurgeDataRequest,
    SettingsResponse,
    SettingsUpdateRequest,
    SyncRequest,
    TranslationDto,
    TranslationRequest,
    TranslationResultResponse,
)
from app.security import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    AppError,
    AuthenticatedSession,
    issue_session_cookie_and_csrf,
    mask_email,
    require_browser_csrf,
    require_browser_session,
)
from app.worker import enqueue_or_get_active_sync_job

health_router = APIRouter(tags=["health"])
browser_router = APIRouter(prefix="/api/v1", tags=["browser"])


def ensure_local_account(db: Session) -> tuple[Account, Preference]:
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is None:
        account = Account(
            google_subject="local-single-user",
            email="local-demo@btmaillens.local",
            status="DISCONNECTED",
            cloud_llm_opt_in=False,
        )
        db.add(account)
        db.flush()

    pref = db.get(Preference, account.id)
    if pref is None:
        pref = Preference(
            account_id=account.id,
            language="vi",
            topics=["ACADEMIC", "CAREER", "COMPETITION", "TECHNOLOGY"],
            telegram_enabled=False,
            timezone="Asia/Ho_Chi_Minh",
            daily_limit=50,
        )
        db.add(pref)
        db.flush()
    db.commit()
    db.refresh(account)
    db.refresh(pref)
    return account, pref


def run_fixture_sync_job(db: Session, account: Account, pref: Preference) -> Job:
    active_job = db.execute(
        select(Job).where(
            Job.account_id == account.id,
            Job.type == "SYNC",
            Job.status.in_(["QUEUED", "RUNNING"]),
        )
    ).scalar_one_or_none()
    if active_job is not None:
        return active_job

    job = Job(
        account_id=account.id,
        type="SYNC",
        status="RUNNING",
        attempts=1,
        summary_counts={"fetched": 0, "processed": 0, "skipped": 0, "failed": 0},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    fetched = 0
    for fx in get_synthetic_fixtures():
        existing = db.execute(
            select(Email).where(
                Email.account_id == account.id,
                Email.gmail_message_id == fx.gmail_message_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue
        norm = normalize_email_content(plain_text=fx.plain_text, html_text=fx.html_text)
        stored_body = fx.plain_text if fx.plain_text and fx.plain_text.strip() else norm.text
        db.add(
            Email(
                account_id=account.id,
                gmail_message_id=fx.gmail_message_id,
                thread_id=fx.thread_id,
                sender=fx.sender,
                subject=fx.subject,
                received_at=fx.received_at,
                body_text=stored_body if not norm.is_empty else "",
                body_hash=norm.body_hash,
                truncated=norm.truncated,
                status="NEW",
            )
        )
        fetched += 1
    db.commit()

    pending_emails = list(
        db.execute(
            select(Email)
            .where(Email.account_id == account.id, Email.status == "NEW")
            .order_by(Email.received_at.asc())
            .limit(pref.daily_limit)
        ).scalars()
    )

    engine = get_engine()
    processed = 0
    skipped = 0
    failed = 0
    job_id = job.id
    for em in pending_emails:
        outcome = analyze_single_email(engine, email_id=em.id, job_id=job_id)
        if outcome.status == "PROCESSED":
            processed += 1
        elif outcome.status.startswith("SKIPPED"):
            skipped += 1
        else:
            failed += 1

    job_row = db.get(Job, job_id)
    if job_row is None:
        raise AppError(500, "JOB_STATE_LOST", "Job record disappeared.")
    job_row.summary_counts = {
        "fetched": fetched,
        "processed": processed,
        "skipped": skipped,
        "failed": failed,
    }
    job_row.status = (
        "PARTIAL"
        if failed > 0 and (processed + skipped) > 0
        else ("FAILED" if failed > 0 else "SUCCEEDED")
    )
    db.commit()
    db.refresh(job_row)
    return job_row


@health_router.get("/health", response_model=HealthResponse)
@health_router.get("/api/v1/health", response_model=HealthResponse)
def get_health(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    db_ok = check_database_health()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="degraded", database="down", version=settings.app_version)
    return HealthResponse(status="ok", database="up", version=settings.app_version)


@browser_router.get("/account", response_model=AccountStatusResponse)
def get_account_status(
    session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
) -> AccountStatusResponse:
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is None or account.status == "DISCONNECTED":
        return AccountStatusResponse(
            status="DISCONNECTED",
            maskedEmail=mask_email(account.email)
            if account and account.status != "DISCONNECTED"
            else None,
            csrfToken=session.csrf_token,
        )
    allowed = {"DISCONNECTED", "CONNECTED", "RECONNECT_REQUIRED"}
    acc_status = account.status if account.status in allowed else "DISCONNECTED"
    typed_status = cast(
        Literal["DISCONNECTED", "CONNECTED", "RECONNECT_REQUIRED"],
        acc_status,
    )
    return AccountStatusResponse(
        status=typed_status,
        maskedEmail=mask_email(account.email),
        csrfToken=session.csrf_token,
    )


@browser_router.get("/settings", response_model=SettingsResponse)
def get_user_settings(
    _session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
) -> SettingsResponse:
    account, pref = ensure_local_account(db)
    lang = cast(LanguageType, pref.language if pref.language in {"vi", "en"} else "vi")
    return SettingsResponse(
        language=lang,
        topics=list(pref.topics),
        telegramEnabled=pref.telegram_enabled,
        timezone=pref.timezone,
        dailyLimit=pref.daily_limit,
        cloudLlmOptIn=account.cloud_llm_opt_in,
    )


@browser_router.put("/settings", response_model=SettingsResponse)
def update_user_settings(
    payload: SettingsUpdateRequest,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
) -> SettingsResponse:
    account, pref = ensure_local_account(db)
    pref.language = payload.language
    pref.topics = list(payload.topics)
    pref.telegram_enabled = payload.telegramEnabled
    pref.daily_limit = payload.dailyLimit
    account.cloud_llm_opt_in = payload.cloudLlmOptIn
    db.commit()
    db.refresh(pref)
    db.refresh(account)
    return SettingsResponse(
        language=payload.language,
        topics=list(pref.topics),
        telegramEnabled=pref.telegram_enabled,
        timezone=pref.timezone,
        dailyLimit=pref.daily_limit,
        cloudLlmOptIn=account.cloud_llm_opt_in,
    )


@browser_router.post(
    "/sync", response_model=JobAcceptedResponse, status_code=status.HTTP_202_ACCEPTED
)
def trigger_manual_sync(
    request: Request,
    payload: SyncRequest | None = Body(default=None),
    _session: AuthenticatedSession = Depends(require_browser_csrf),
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
            409, "GMAIL_NOT_CONNECTED", "Connect Gmail OAuth first or trigger fixture sync."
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


@browser_router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_browser_job_status(
    job_id: uuid.UUID,
    _session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
) -> JobStatusResponse:
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    job = db.get(Job, job_id)
    if job is None or (account is not None and job.account_id != account.id):
        raise AppError(404, "JOB_NOT_FOUND", "Job not found.")
    return JobStatusResponse(
        id=job.id,
        type=job.type,
        status=job.status,
        attempts=job.attempts,
        summaryCounts=job.summary_counts or {},
        errorCode=job.error_code,
    )


@browser_router.get("/emails", response_model=PagedEmailsResponse)
def list_emails(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=50),
    priority: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    _session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
) -> PagedEmailsResponse:
    account, _ = ensure_local_account(db)
    stmt = (
        select(Email, Analysis)
        .outerjoin(Analysis, Analysis.email_id == Email.id)
        .where(Email.account_id == account.id)
    )
    if status_filter:
        stmt = stmt.where(Email.status == status_filter)
    if category:
        stmt = stmt.where(Analysis.category == category)
    if priority:
        stmt = stmt.where(
            or_(
                Analysis.user_priority == priority,
                (Analysis.user_priority.is_(None)) & (Analysis.ai_priority == priority),
            )
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.execute(count_stmt).scalar_one()

    rows = db.execute(
        stmt.order_by(Email.received_at.desc()).offset((page - 1) * size).limit(size)
    ).all()

    analysis_ids = [an.id for _em, an in rows if an is not None]
    deadline_analysis_ids: set[uuid.UUID] = set()
    if analysis_ids:
        dl_rows = db.execute(
            select(Deadline.analysis_id).where(Deadline.analysis_id.in_(analysis_ids)).distinct()
        ).scalars()
        deadline_analysis_ids = set(dl_rows)

    items: list[EmailListItemDto] = []
    for em, an in rows:
        eff_prio = (an.user_priority or an.ai_priority) if an else None
        preview = an.summary[0] if (an and an.summary) else None
        items.append(
            EmailListItemDto(
                id=em.id,
                gmailMessageId=em.gmail_message_id,
                threadId=em.thread_id,
                sender=em.sender,
                subject=em.subject,
                receivedAt=em.received_at,
                status=em.status,
                truncated=em.truncated,
                category=an.category if an else None,
                effectivePriority=eff_prio,
                summaryPreview=preview,
                hasDeadline=bool(an and an.id in deadline_analysis_ids),
            )
        )
    return PagedEmailsResponse(items=items, page=page, size=size, total=total)


@browser_router.get("/emails/{email_id}", response_model=EmailDetailResponse)
def get_email_detail(
    email_id: uuid.UUID,
    _session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
) -> EmailDetailResponse:
    account, _ = ensure_local_account(db)
    em = db.get(Email, email_id)
    if em is None or em.account_id != account.id:
        raise AppError(404, "EMAIL_NOT_FOUND", "Email not found.")

    an = db.execute(select(Analysis).where(Analysis.email_id == em.id)).scalar_one_or_none()
    deadlines: list[DeadlineDto] = []
    analysis_dto: AnalysisDto | None = None
    if an is not None:
        dls = list(db.execute(select(Deadline).where(Deadline.analysis_id == an.id)).scalars())
        deadlines = [
            DeadlineDto(
                id=d.id,
                rawText=d.raw_text,
                date=d.date_value,
                instant=d.instant_value,
                timezone=d.timezone,
                evidence=d.evidence,
                needsReview=d.needs_review,
            )
            for d in dls
        ]
        analysis_dto = AnalysisDto(
            category=an.category,
            aiPriority=an.ai_priority,
            userPriority=an.user_priority,
            effectivePriority=an.user_priority or an.ai_priority,
            requiresAction=an.requires_action,
            reason=an.reason,
            summary=list(an.summary),
            suggestedAction=an.action,
            evidence=list(an.evidence),
            warnings=list(an.warnings),
            model=an.model,
            promptVersion=an.prompt_version,
            updatedAt=an.updated_at,
        )

    trans_rows = list(
        db.execute(
            select(Translation)
            .where(Translation.email_id == em.id)
            .order_by(Translation.created_at.desc())
        ).scalars()
    )
    runs_rows = list(
        db.execute(
            select(AgentRun).where(AgentRun.email_id == em.id).order_by(AgentRun.created_at.asc())
        ).scalars()
    )

    gmail_link = f"https://mail.google.com/mail/u/0/#inbox/{em.gmail_message_id}"
    return EmailDetailResponse(
        id=em.id,
        gmailMessageId=em.gmail_message_id,
        threadId=em.thread_id,
        sender=em.sender,
        subject=em.subject,
        receivedAt=em.received_at,
        bodyText=em.body_text,
        truncated=em.truncated,
        status=em.status,
        gmailLink=gmail_link,
        analysis=analysis_dto,
        deadlines=deadlines,
        translations=[
            TranslationDto(
                id=t.id,
                language=t.language,
                bodyHash=t.body_hash,
                translatedText=t.translated_text,
                createdAt=t.created_at,
            )
            for t in trans_rows
        ],
        agentRuns=[
            AgentRunDto(
                id=r.id,
                jobId=r.job_id,
                agentName=r.agent_name,
                mode=r.mode,
                status=r.status,
                durationMs=r.duration_ms,
                model=r.model,
                promptVersion=r.prompt_version,
                toolCalls=list(r.tool_calls),
                errorCode=r.error_code,
                createdAt=r.created_at,
            )
            for r in runs_rows
        ],
    )


@browser_router.post(
    "/emails/{email_id}/analyze",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyze_email(
    email_id: uuid.UUID,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
) -> JobAcceptedResponse:
    account, _ = ensure_local_account(db)
    em = db.get(Email, email_id)
    if em is None or em.account_id != account.id:
        raise AppError(404, "EMAIL_NOT_FOUND", "Email not found.")

    job = Job(account_id=account.id, email_id=em.id, type="ANALYZE", status="RUNNING", attempts=1)
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id

    outcome = analyze_single_email(get_engine(), email_id=em.id, job_id=job_id)
    job_row = db.get(Job, job_id)
    if job_row is None:
        raise AppError(500, "JOB_STATE_LOST", "Job record disappeared.")
    job_row.status = "FAILED" if outcome.status == "FAILED" else "SUCCEEDED"
    job_row.error_code = outcome.error_code
    db.commit()
    return JobAcceptedResponse(jobId=job_row.id, status=job_row.status)


@browser_router.post("/emails/{email_id}/translations", response_model=TranslationResultResponse)
def translate_email(
    email_id: uuid.UUID,
    payload: TranslationRequest,
    response: Response,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
) -> TranslationResultResponse:
    account, _ = ensure_local_account(db)
    em = db.get(Email, email_id)
    if em is None or em.account_id != account.id:
        raise AppError(404, "EMAIL_NOT_FOUND", "Email not found.")
    if em.status == "SKIPPED_SENSITIVE":
        raise AppError(409, "SENSITIVE_EMAIL_BLOCKED", "Sensitive emails cannot be sent to LLM.")
    if not em.body_text:
        raise AppError(
            409, "EMAIL_BODY_UNAVAILABLE", "Email body is empty or expired; re-fetch from Gmail."
        )

    cached = db.execute(
        select(Translation).where(
            Translation.email_id == em.id,
            Translation.language == payload.language,
            Translation.body_hash == em.body_hash,
        )
    ).scalar_one_or_none()
    if cached is not None:
        response.status_code = status.HTTP_200_OK
        return TranslationResultResponse(
            jobId=None,
            status="SUCCEEDED",
            cached=True,
            language=payload.language,
            translatedText=cached.translated_text,
        )

    job = Job(account_id=account.id, email_id=em.id, type="TRANSLATE", status="RUNNING", attempts=1)
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id

    translated_text, err_code = translate_single_email(
        get_engine(),
        email_id=em.id,
        job_id=job_id,
        target_language=payload.language,
    )
    job_row = db.get(Job, job_id)
    if job_row is None:
        raise AppError(500, "JOB_STATE_LOST", "Job record disappeared.")
    if err_code:
        job_row.status = "FAILED"
        job_row.error_code = err_code
        db.commit()
        raise AppError(503, err_code, "Translation failed.")

    job_row.status = "SUCCEEDED"
    db.commit()
    response.status_code = status.HTTP_202_ACCEPTED
    return TranslationResultResponse(
        jobId=job_row.id,
        status="SUCCEEDED",
        cached=False,
        language=payload.language,
        translatedText=translated_text,
    )


@browser_router.patch("/emails/{email_id}/priority", response_model=PriorityOverrideResponse)
def override_email_priority(
    email_id: uuid.UUID,
    payload: PriorityOverrideRequest,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
) -> PriorityOverrideResponse:
    account, _ = ensure_local_account(db)
    em = db.get(Email, email_id)
    if em is None or em.account_id != account.id:
        raise AppError(404, "EMAIL_NOT_FOUND", "Email not found.")
    an = db.execute(select(Analysis).where(Analysis.email_id == em.id)).scalar_one_or_none()
    if an is None:
        raise AppError(
            409, "EMAIL_NOT_ANALYZED", "Email must be analyzed before overriding priority."
        )

    an.user_priority = payload.priority
    db.commit()
    db.refresh(an)
    return PriorityOverrideResponse(
        emailId=em.id,
        aiPriority=an.ai_priority,
        userPriority=an.user_priority,
        effectivePriority=an.user_priority or an.ai_priority,
    )


@browser_router.post("/auth/local-session", response_model=AccountStatusResponse)
def bootstrap_local_session(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AccountStatusResponse:
    if not settings.bootstrap_local_session_enabled:
        raise AppError(
            403,
            "LOCAL_BOOTSTRAP_DISABLED",
            "Local session bootstrap is disabled.",
        )
    cookie_val, csrf_tok = issue_session_cookie_and_csrf(
        subject="local-owner",
        secret_key=settings.session_secret_key,
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_val,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is None or account.status == "DISCONNECTED":
        return AccountStatusResponse(status="DISCONNECTED", maskedEmail=None, csrfToken=csrf_tok)
    acc_status = cast(
        Literal["DISCONNECTED", "CONNECTED", "RECONNECT_REQUIRED"],
        account.status if account.status in {"CONNECTED", "RECONNECT_REQUIRED"} else "DISCONNECTED",
    )
    return AccountStatusResponse(
        status=acc_status,
        maskedEmail=mask_email(account.email),
        csrfToken=csrf_tok,
    )


@browser_router.get("/auth/google/start")
def google_oauth_start(
    _session: AuthenticatedSession = Depends(require_browser_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    needs_consent = (
        account is None
        or not account.encrypted_refresh_token
        or account.status == "RECONNECT_REQUIRED"
    )
    auth_url, state_cookie = create_oauth_authorization_url(
        settings=settings,
        needs_consent_prompt=needs_consent,
    )
    redirect = RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    redirect.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=state_cookie,
        max_age=OAUTH_STATE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return redirect


@browser_router.get("/auth/google/callback")
def google_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    cookie_val = request.cookies.get(OAUTH_STATE_COOKIE_NAME)
    code_verifier = verify_oauth_state_cookie(
        cookie_value=cookie_val,
        query_state=state,
        secret_key=settings.session_secret_key,
    )
    if error:
        redirect_err = RedirectResponse(
            url=f"{settings.frontend_origin}/settings?oauth=denied",
            status_code=status.HTTP_302_FOUND,
        )
        redirect_err.delete_cookie(OAUTH_STATE_COOKIE_NAME)
        return redirect_err
    if not code:
        raise AppError(400, "MISSING_OAUTH_CODE", "Missing authorization code from Google.")

    transport = getattr(request.app.state, "oauth_transport", None)
    complete_google_oauth_callback(
        db,
        code=code,
        code_verifier=code_verifier,
        settings=settings,
        transport=transport,
    )
    session_cookie, _csrf = issue_session_cookie_and_csrf(
        subject="local-owner",
        secret_key=settings.session_secret_key,
    )
    redirect_ok = RedirectResponse(
        url=f"{settings.frontend_origin}/settings?oauth=connected",
        status_code=status.HTTP_302_FOUND,
    )
    redirect_ok.delete_cookie(OAUTH_STATE_COOKIE_NAME)
    redirect_ok.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_cookie,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return redirect_ok


@browser_router.delete("/account/connection", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_account(
    request: Request,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is not None:
        transport = getattr(request.app.state, "oauth_transport", None)
        disconnect_google_account(db, account, settings=settings, transport=transport)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@browser_router.delete("/account/data", status_code=status.HTTP_204_NO_CONTENT)
def purge_account_data(
    payload: PurgeDataRequest,
    _session: AuthenticatedSession = Depends(require_browser_csrf),
    db: Session = Depends(get_db),
) -> Response:
    _ = payload
    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is not None:
        db.execute(delete(Email).where(Email.account_id == account.id))
        db.execute(delete(Job).where(Job.account_id == account.id))
        account.sync_cursor_at = None
        account.sync_page_token = None
        account.sync_upper_bound_at = None
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
