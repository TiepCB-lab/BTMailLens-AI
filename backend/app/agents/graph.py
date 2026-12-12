from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypedDict, cast

from langchain_core.exceptions import OutputParserException
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.agents.llm import (
    PROMPT_VERSION,
    AgentRunner,
    LlmTransientError,
    resolve_agent_runner,
)
from app.agents.tools import build_assistant_tools, build_intelligence_tools
from app.agents.validators import validate_assistant_output, validate_intelligence_output
from app.config import get_settings
from app.gmail.parser import detect_sensitive_content, normalize_email_content
from app.job_lease import JobLeaseLost, require_job_lease
from app.models import (
    Account,
    AgentRun,
    Analysis,
    Deadline,
    Email,
    Notification,
    Preference,
    Translation,
)
from app.schemas import AssistantOutput, IntelligenceOutput, LanguageType


@dataclass(frozen=True)
class EmailWorkflowOutcome:
    email_id: uuid.UUID
    status: str
    error_code: str | None = None


class WorkflowState(TypedDict, total=False):
    email_id: uuid.UUID
    job_id: uuid.UUID
    account_id: uuid.UUID
    sender: str
    subject: str
    received_at: datetime
    raw_plain: str | None
    raw_html: str | None
    normalized_text: str
    body_hash: str
    truncated: bool
    is_empty: bool
    is_sensitive: bool
    topics: list[str]
    language: LanguageType
    timezone_name: str
    telegram_enabled: bool
    intelligence_output: IntelligenceOutput | None
    intelligence_errors: list[str]
    intelligence_repairs: int
    intelligence_attempts: int
    assistant_output: AssistantOutput | None
    assistant_errors: list[str]
    assistant_repairs: int
    assistant_attempts: int
    final_status: str
    error_code: str | None


def analyze_single_email(
    engine: Engine,
    *,
    email_id: uuid.UUID,
    job_id: uuid.UUID,
    runner: AgentRunner | None = None,
    max_attempts: int = 3,
    expected_attempt: int | None = None,
) -> EmailWorkflowOutcome:
    max_attempts = max(1, min(max_attempts, 3))
    settings = get_settings()
    active_runner = runner or resolve_agent_runner(settings)
    forbidden_secrets = [
        settings.session_secret_key,
        settings.internal_service_token,
        settings.token_encryption_key,
        settings.gemini_api_key,
        settings.google_client_secret,
    ]

    def fence(db: Session) -> None:
        if expected_attempt is not None:
            require_job_lease(db, job_id, expected_attempt)

    def check_before_model() -> None:
        if expected_attempt is not None:
            with Session(engine) as db:
                fence(db)

    with Session(engine) as db:
        email = db.get(Email, email_id)
        if email is None:
            return EmailWorkflowOutcome(
                email_id=email_id, status="FAILED", error_code="EMAIL_NOT_FOUND"
            )
        account = db.get(Account, email.account_id)
        pref = db.get(Preference, email.account_id)
        if account is None:
            return EmailWorkflowOutcome(
                email_id=email_id, status="FAILED", error_code="ACCOUNT_NOT_FOUND"
            )

        try:
            fence(db)
        except JobLeaseLost:
            return EmailWorkflowOutcome(
                email_id=email_id, status="FAILED", error_code="JOB_LEASE_LOST"
            )

        if (
            active_runner.model_name == settings.gemini_model
            and not account.cloud_llm_opt_in
            and not email.gmail_message_id.startswith("fixture-")
        ):
            email.status = "FAILED"
            db.commit()
            return EmailWorkflowOutcome(
                email_id=email_id,
                status="FAILED",
                error_code="CLOUD_LLM_OPT_IN_REQUIRED",
            )

        email.status = "PROCESSING"
        initial_state: WorkflowState = {
            "email_id": email.id,
            "job_id": job_id,
            "account_id": email.account_id,
            "sender": email.sender,
            "subject": email.subject,
            "received_at": email.received_at,
            "raw_plain": email.body_text,
            "raw_html": None,
            "topics": list(pref.topics)
            if pref
            else ["ACADEMIC", "CAREER", "COMPETITION", "TECHNOLOGY"],
            "language": cast(
                LanguageType, pref.language if pref and pref.language in {"vi", "en"} else "vi"
            ),
            "timezone_name": pref.timezone if pref else "Asia/Ho_Chi_Minh",
            "telegram_enabled": bool(pref.telegram_enabled) if pref else False,
            "intelligence_repairs": 0,
            "assistant_repairs": 0,
            "intelligence_errors": [],
            "assistant_errors": [],
            "error_code": None,
        }
        db.commit()

    def _record_run(
        *,
        agent_name: str,
        mode: str,
        status_val: str,
        duration_ms: int,
        tool_calls: list[dict[str, Any]],
        err_code: str | None = None,
    ) -> None:
        with Session(engine) as s:
            fence(s)
            s.add(
                AgentRun(
                    job_id=job_id,
                    email_id=email_id,
                    agent_name=agent_name,
                    mode=mode,
                    status=status_val,
                    duration_ms=max(duration_ms, 0),
                    model=active_runner.model_name,
                    prompt_version=PROMPT_VERSION,
                    tool_calls=tool_calls,
                    error_code=err_code,
                )
            )
            s.commit()

    def normalize_node(state: WorkflowState) -> dict[str, Any]:
        norm = normalize_email_content(
            plain_text=state.get("raw_plain"),
            html_text=state.get("raw_html"),
        )
        return {
            "normalized_text": norm.text,
            "body_hash": norm.body_hash,
            "truncated": norm.truncated,
            "is_empty": norm.is_empty,
        }

    def route_after_normalize(state: WorkflowState) -> str:
        return "mark_skipped_empty" if state.get("is_empty") else "check_sensitive_content"

    def mark_skipped_empty_node(_state: WorkflowState) -> dict[str, Any]:
        with Session(engine) as s:
            fence(s)
            row = s.get(Email, email_id)
            if row is not None:
                row.body_text = None
                row.status = "SKIPPED_EMPTY"
                s.commit()
        return {"final_status": "SKIPPED_EMPTY"}

    def check_sensitive_node(state: WorkflowState) -> dict[str, Any]:
        sensitive, _reason = detect_sensitive_content(
            state.get("subject", ""),
            state.get("normalized_text", ""),
        )
        return {"is_sensitive": sensitive}

    def route_after_sensitive(state: WorkflowState) -> str:
        return "mark_skipped_sensitive" if state.get("is_sensitive") else "email_intelligence_agent"

    def mark_skipped_sensitive_node(_state: WorkflowState) -> dict[str, Any]:
        with Session(engine) as s:
            fence(s)
            row = s.get(Email, email_id)
            if row is not None:
                row.body_text = None
                row.status = "SKIPPED_SENSITIVE"
                s.commit()
        return {"final_status": "SKIPPED_SENSITIVE"}

    def intelligence_agent_node(state: WorkflowState) -> dict[str, Any]:
        repair_hint = "; ".join(state.get("intelligence_errors") or []) or None
        last_err: str | None = None
        for attempt in range(state.get("intelligence_attempts", 0) + 1, max_attempts + 1):
            trace_sink: list[dict[str, Any]] = []
            tools = build_intelligence_tools(
                topics=state["topics"],
                timezone_name=state["timezone_name"],
                received_at=state["received_at"],
                now_utc=datetime.now(UTC),
                trace_sink=trace_sink,
            )
            t0 = time.perf_counter()
            try:
                check_before_model()
                out = active_runner.run_intelligence(
                    subject=state["subject"],
                    sender=state["sender"],
                    body_text=state["normalized_text"],
                    tools=tools,
                    repair_hint=repair_hint,
                )
                elapsed = int((time.perf_counter() - t0) * 1000)
                _record_run(
                    agent_name="INTELLIGENCE",
                    mode="ANALYZE",
                    status_val="SUCCEEDED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                )
                return {
                    "intelligence_output": out,
                    "error_code": None,
                    "intelligence_attempts": attempt,
                }
            except (ValidationError, OutputParserException):
                _record_run(
                    agent_name="INTELLIGENCE",
                    mode="ANALYZE",
                    status_val="FAILED",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    tool_calls=trace_sink,
                    err_code="VALIDATION_FAILED",
                )
                return {
                    "intelligence_output": None,
                    "intelligence_errors": ["Invalid output schema."],
                    "intelligence_repairs": state.get("intelligence_repairs", 0) + 1,
                    "intelligence_attempts": attempt,
                    "error_code": None,
                }
            except LlmTransientError as exc:
                elapsed = int((time.perf_counter() - t0) * 1000)
                last_err = exc.code
                _record_run(
                    agent_name="INTELLIGENCE",
                    mode="ANALYZE",
                    status_val="FAILED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                    err_code=exc.code,
                )
                if attempt < max_attempts:
                    time.sleep(max(exc.retry_after, 0))
            except JobLeaseLost:
                raise
            except Exception:
                elapsed = int((time.perf_counter() - t0) * 1000)
                last_err = "AGENT_EXECUTION_ERROR"
                _record_run(
                    agent_name="INTELLIGENCE",
                    mode="ANALYZE",
                    status_val="FAILED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                    err_code=last_err,
                )
                break
        return {"intelligence_output": None, "error_code": last_err or "AGENT_EXECUTION_ERROR"}

    def validate_intelligence_node(state: WorkflowState) -> dict[str, Any]:
        if state.get("error_code"):
            return {}
        out = state.get("intelligence_output")
        if out is None:
            return {
                "intelligence_errors": state.get("intelligence_errors")
                or ["Missing intelligence output."]
            }
        errs = validate_intelligence_output(
            out,
            source_text=state["normalized_text"],
            subject=state["subject"],
            forbidden_secrets=forbidden_secrets,
        )
        repairs = state.get("intelligence_repairs", 0)
        if errs:
            return {
                "intelligence_errors": errs,
                "intelligence_repairs": repairs + 1,
            }
        return {"intelligence_errors": []}

    def route_after_validate_intelligence(state: WorkflowState) -> str:
        if state.get("error_code"):
            return "mark_failed"
        errs = state.get("intelligence_errors") or []
        if not errs:
            return "email_assistant_agent"
        if (
            state.get("intelligence_repairs", 0) <= 1
            and state.get("intelligence_attempts", 0) < max_attempts
        ):
            return "email_intelligence_agent"
        return "mark_failed"

    def assistant_agent_node(state: WorkflowState) -> dict[str, Any]:
        repair_hint = "; ".join(state.get("assistant_errors") or []) or None
        last_err: str | None = None
        prior_intelligence = state.get("intelligence_attempts", 0)
        for attempt in range(
            prior_intelligence + state.get("assistant_attempts", 0) + 1, max_attempts + 1
        ):
            trace_sink: list[dict[str, Any]] = []
            tools = build_assistant_tools(
                language=state["language"],
                email_id=state["email_id"],
                intelligence=state.get("intelligence_output"),
                truncated=state["truncated"],
                trace_sink=trace_sink,
            )
            t0 = time.perf_counter()
            try:
                check_before_model()
                out = active_runner.run_assistant(
                    subject=state["subject"],
                    sender=state["sender"],
                    body_text=state["normalized_text"],
                    truncated=state["truncated"],
                    mode="SUMMARY",
                    target_language=state["language"],
                    intelligence=state.get("intelligence_output"),
                    tools=tools,
                    repair_hint=repair_hint,
                )
                elapsed = int((time.perf_counter() - t0) * 1000)
                _record_run(
                    agent_name="ASSISTANT",
                    mode="SUMMARY",
                    status_val="SUCCEEDED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                )
                return {
                    "assistant_output": out,
                    "error_code": None,
                    "assistant_attempts": attempt - prior_intelligence,
                }
            except (ValidationError, OutputParserException):
                _record_run(
                    agent_name="ASSISTANT",
                    mode="SUMMARY",
                    status_val="FAILED",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    tool_calls=trace_sink,
                    err_code="VALIDATION_FAILED",
                )
                return {
                    "assistant_output": None,
                    "assistant_errors": ["Invalid output schema."],
                    "assistant_repairs": state.get("assistant_repairs", 0) + 1,
                    "assistant_attempts": attempt - prior_intelligence,
                    "error_code": None,
                }
            except LlmTransientError as exc:
                elapsed = int((time.perf_counter() - t0) * 1000)
                last_err = exc.code
                _record_run(
                    agent_name="ASSISTANT",
                    mode="SUMMARY",
                    status_val="FAILED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                    err_code=exc.code,
                )
                if attempt < max_attempts:
                    time.sleep(max(exc.retry_after, 0))
            except JobLeaseLost:
                raise
            except Exception:
                elapsed = int((time.perf_counter() - t0) * 1000)
                last_err = "AGENT_EXECUTION_ERROR"
                _record_run(
                    agent_name="ASSISTANT",
                    mode="SUMMARY",
                    status_val="FAILED",
                    duration_ms=elapsed,
                    tool_calls=trace_sink,
                    err_code=last_err,
                )
                break
        return {"assistant_output": None, "error_code": last_err or "AGENT_EXECUTION_ERROR"}

    def validate_assistant_node(state: WorkflowState) -> dict[str, Any]:
        if state.get("error_code"):
            return {}
        out = state.get("assistant_output")
        if out is None:
            return {
                "assistant_errors": state.get("assistant_errors") or ["Missing assistant output."]
            }
        errs = validate_assistant_output(
            out,
            mode="SUMMARY",
            truncated=state["truncated"],
            forbidden_secrets=forbidden_secrets,
        )
        repairs = state.get("assistant_repairs", 0)
        if errs:
            return {"assistant_errors": errs, "assistant_repairs": repairs + 1}
        return {"assistant_errors": []}

    def route_after_validate_assistant(state: WorkflowState) -> str:
        if state.get("error_code"):
            return "mark_failed"
        errs = state.get("assistant_errors") or []
        if not errs:
            return "persist_results"
        if (
            state.get("assistant_repairs", 0) <= 1
            and state.get("assistant_attempts", 0) + state.get("intelligence_attempts", 0)
            < max_attempts
        ):
            return "email_assistant_agent"
        return "mark_failed"

    def mark_failed_node(state: WorkflowState) -> dict[str, Any]:
        err = state.get("error_code") or "VALIDATION_FAILED"
        with Session(engine) as s:
            fence(s)
            row = s.get(Email, email_id)
            if row is not None:
                row.status = "FAILED"
                s.commit()
        return {"final_status": "FAILED", "error_code": err}

    def persist_results_node(state: WorkflowState) -> dict[str, Any]:
        intel = state.get("intelligence_output")
        assist = state.get("assistant_output")
        if intel is None or assist is None:
            return {"final_status": "FAILED", "error_code": "VALIDATION_FAILED"}

        has_conflict = any(
            "conflict" in w.lower() or "mâu thuẫn" in w.lower() for w in assist.warnings
        )

        with Session(engine) as s:
            fence(s)
            email_row = s.get(Email, email_id)
            if email_row is None:
                return {"final_status": "FAILED", "error_code": "EMAIL_NOT_FOUND"}
            email_row.body_text = state["normalized_text"]
            email_row.body_hash = state["body_hash"]
            email_row.truncated = state["truncated"]
            email_row.status = "PROCESSED"

            existing_analysis = s.execute(
                select(Analysis).where(Analysis.email_id == email_id)
            ).scalar_one_or_none()
            preserved_user_priority = existing_analysis.user_priority if existing_analysis else None

            if existing_analysis is None:
                analysis_row = Analysis(
                    email_id=email_id,
                    category=intel.category,
                    ai_priority=intel.priority,
                    user_priority=preserved_user_priority,
                    requires_action=intel.requires_action,
                    reason=intel.reason,
                    summary=assist.summary,
                    action=assist.suggested_action,
                    evidence=intel.evidence,
                    warnings=assist.warnings,
                    safe_notification_text=assist.safe_notification_text,
                    model=active_runner.model_name,
                    prompt_version=PROMPT_VERSION,
                )
                s.add(analysis_row)
                s.flush()
            else:
                analysis_row = existing_analysis
                analysis_row.category = intel.category
                analysis_row.ai_priority = intel.priority
                analysis_row.user_priority = preserved_user_priority
                analysis_row.requires_action = intel.requires_action
                analysis_row.reason = intel.reason
                analysis_row.summary = assist.summary
                analysis_row.action = assist.suggested_action
                analysis_row.evidence = intel.evidence
                analysis_row.warnings = assist.warnings
                analysis_row.safe_notification_text = assist.safe_notification_text
                analysis_row.model = active_runner.model_name
                analysis_row.prompt_version = PROMPT_VERSION
                s.execute(delete(Deadline).where(Deadline.analysis_id == analysis_row.id))

            for dl in intel.deadlines:
                s.add(
                    Deadline(
                        analysis_id=analysis_row.id,
                        raw_text=dl.raw_text,
                        date_value=dl.date,
                        instant_value=dl.instant,
                        timezone=dl.timezone,
                        evidence=dl.evidence,
                        needs_review=dl.needs_review or has_conflict,
                    )
                )
            s.commit()
        return {"final_status": "PROCESSED"}

    def evaluate_notification_policy_node(state: WorkflowState) -> dict[str, Any]:
        if not state.get("telegram_enabled"):
            return {}
        with Session(engine) as s:
            fence(s)
            analysis_row = s.execute(
                select(Analysis).where(Analysis.email_id == email_id)
            ).scalar_one_or_none()
            if analysis_row is None:
                return {}
            effective_priority = analysis_row.user_priority or analysis_row.ai_priority
            if effective_priority != "HIGH":
                return {}

            deadlines = list(
                s.execute(select(Deadline).where(Deadline.analysis_id == analysis_row.id)).scalars()
            )
            if deadlines and all(d.needs_review for d in deadlines):
                return {}

            dedupe_key = f"high:{email_id}"
            existing_notif = s.execute(
                select(Notification).where(Notification.dedupe_key == dedupe_key)
            ).scalar_one_or_none()
            if existing_notif is None:
                safe_text = (
                    analysis_row.safe_notification_text
                    or f"[{analysis_row.category}] Email ưu tiên cao cần kiểm tra."
                )
                s.add(
                    Notification(
                        email_id=email_id,
                        type="HIGH_PRIORITY_ALERT",
                        dedupe_key=dedupe_key,
                        safe_text=safe_text[:400],
                        status="PENDING",
                    )
                )
                s.commit()
        return {}

    graph = StateGraph(WorkflowState)
    graph.add_node("normalize_email", normalize_node)
    graph.add_node("mark_skipped_empty", mark_skipped_empty_node)
    graph.add_node("check_sensitive_content", check_sensitive_node)
    graph.add_node("mark_skipped_sensitive", mark_skipped_sensitive_node)
    graph.add_node("email_intelligence_agent", intelligence_agent_node)
    graph.add_node("validate_intelligence_output", validate_intelligence_node)
    graph.add_node("email_assistant_agent", assistant_agent_node)
    graph.add_node("validate_assistant_output", validate_assistant_node)
    graph.add_node("mark_failed", mark_failed_node)
    graph.add_node("persist_results", persist_results_node)
    graph.add_node("evaluate_notification_policy", evaluate_notification_policy_node)

    graph.add_edge(START, "normalize_email")
    graph.add_conditional_edges("normalize_email", route_after_normalize)
    graph.add_edge("mark_skipped_empty", END)
    graph.add_conditional_edges("check_sensitive_content", route_after_sensitive)
    graph.add_edge("mark_skipped_sensitive", END)
    graph.add_edge("email_intelligence_agent", "validate_intelligence_output")
    graph.add_conditional_edges("validate_intelligence_output", route_after_validate_intelligence)
    graph.add_edge("email_assistant_agent", "validate_assistant_output")
    graph.add_conditional_edges("validate_assistant_output", route_after_validate_assistant)
    graph.add_edge("mark_failed", END)
    graph.add_edge("persist_results", "evaluate_notification_policy")
    graph.add_edge("evaluate_notification_policy", END)

    compiled = graph.compile()
    try:
        final_state = compiled.invoke(initial_state)
    except JobLeaseLost:
        return EmailWorkflowOutcome(email_id=email_id, status="FAILED", error_code="JOB_LEASE_LOST")
    return EmailWorkflowOutcome(
        email_id=email_id,
        status=final_state.get("final_status", "FAILED"),
        error_code=final_state.get("error_code"),
    )


def translate_single_email(
    engine: Engine,
    *,
    email_id: uuid.UUID,
    job_id: uuid.UUID,
    target_language: LanguageType,
    runner: AgentRunner | None = None,
) -> tuple[str | None, str | None]:
    """Run ONLY Agent 2 in TRANSLATE mode without re-running Agent 1."""
    settings = get_settings()
    active_runner = runner or resolve_agent_runner(settings)
    forbidden_secrets = [
        settings.session_secret_key,
        settings.internal_service_token,
        settings.token_encryption_key,
        settings.gemini_api_key,
    ]

    with Session(engine) as s:
        email = s.get(Email, email_id)
        if email is None:
            return None, "EMAIL_NOT_FOUND"
        if email.status == "SKIPPED_SENSITIVE":
            return None, "SENSITIVE_EMAIL_BLOCKED"
        if not email.body_text:
            return None, "EMAIL_BODY_UNAVAILABLE"

        cached = s.execute(
            select(Translation).where(
                Translation.email_id == email_id,
                Translation.language == target_language,
                Translation.body_hash == email.body_hash,
            )
        ).scalar_one_or_none()
        if cached is not None:
            return cached.translated_text, None

        subject = email.subject
        sender = email.sender
        body_text = email.body_text
        body_hash = email.body_hash
        truncated = email.truncated

    repair_hint: str | None = None
    repairs = 0
    for attempt in range(3):
        trace_sink: list[dict[str, Any]] = []
        tools = build_assistant_tools(
            language=target_language,
            email_id=email_id,
            intelligence=None,
            truncated=truncated,
            trace_sink=trace_sink,
        )
        t0 = time.perf_counter()
        out = None
        retry_after = 0.0
        try:
            out = active_runner.run_assistant(
                subject=subject,
                sender=sender,
                body_text=body_text,
                truncated=truncated,
                mode="TRANSLATE",
                target_language=target_language,
                intelligence=None,
                tools=tools,
                repair_hint=repair_hint,
            )
            errs = validate_assistant_output(
                out,
                mode="TRANSLATE",
                truncated=truncated,
                forbidden_secrets=forbidden_secrets,
            )
            error_code = "VALIDATION_FAILED" if errs else None
        except (ValidationError, OutputParserException):
            error_code = "VALIDATION_FAILED"
        except LlmTransientError as exc:
            error_code = exc.code
            retry_after = exc.retry_after
        except Exception:
            error_code = "TRANSLATION_FAILED"

        with Session(engine) as s:
            s.add(
                AgentRun(
                    job_id=job_id,
                    email_id=email_id,
                    agent_name="ASSISTANT",
                    mode="TRANSLATE",
                    status="FAILED" if error_code else "SUCCEEDED",
                    duration_ms=max(int((time.perf_counter() - t0) * 1000), 0),
                    model=active_runner.model_name,
                    prompt_version=PROMPT_VERSION,
                    tool_calls=trace_sink,
                    error_code=error_code,
                )
            )
            if error_code is None and out is not None:
                s.add(
                    Translation(
                        email_id=email_id,
                        language=target_language,
                        body_hash=body_hash,
                        translated_text=out.translation,
                    )
                )
            s.commit()

        if error_code is None and out is not None:
            return out.translation, None
        if error_code == "VALIDATION_FAILED":
            repairs += 1
            if repairs > 1:
                return None, error_code
            repair_hint = "Invalid translation output; follow the required schema and constraints."
        elif error_code not in {"LLM_RATE_LIMITED", "LLM_TIMEOUT", "LLM_UNAVAILABLE"}:
            return None, error_code
        if attempt < 2 and retry_after:
            time.sleep(max(retry_after, 0))
    return None, error_code
