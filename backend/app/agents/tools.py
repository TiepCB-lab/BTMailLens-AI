from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.tools import BaseTool, tool

from app.schemas import IntelligenceOutput


def _safe_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Ho_Chi_Minh")


def build_intelligence_tools(
    *,
    topics: list[str],
    timezone_name: str,
    received_at: datetime,
    now_utc: datetime,
    trace_sink: list[dict[str, Any]],
) -> list[BaseTool]:
    tz = _safe_tz(timezone_name)

    @tool("get_priority_policy")
    def get_priority_policy() -> dict[str, Any]:
        """Return the user's personalized email priority policy and topic preferences."""
        trace_sink.append({"name": "get_priority_policy", "status": "ok"})
        return {
            "preferredTopics": list(topics),
            "highRule": (
                "HIGH requires explicit user obligation, urgent deadline, or direct action "
                "within preferred topics."
            ),
            "newsletterRule": "Newsletters and promotions do not become HIGH solely due to dates.",
        }

    @tool("get_current_date_context")
    def get_current_date_context() -> dict[str, Any]:
        """Return current local date/time and email received timestamp for deadline grounding."""
        trace_sink.append({"name": "get_current_date_context", "status": "ok"})
        local_now = now_utc.astimezone(tz)
        local_received = received_at.astimezone(tz)
        return {
            "timezone": timezone_name,
            "currentLocalDate": local_now.date().isoformat(),
            "emailReceivedLocalDate": local_received.date().isoformat(),
        }

    return [get_priority_policy, get_current_date_context]


def build_assistant_tools(
    *,
    language: str,
    email_id: uuid.UUID,
    intelligence: IntelligenceOutput | None,
    truncated: bool,
    trace_sink: list[dict[str, Any]],
) -> list[BaseTool]:
    @tool("get_language_preference")
    def get_language_preference() -> dict[str, Any]:
        """Return the user's preferred output language and summary formatting rules."""
        trace_sink.append({"name": "get_language_preference", "status": "ok"})
        return {
            "defaultLanguage": language,
            "summaryPointsRange": [2, 5],
            "preserveNumbersAndDates": True,
        }

    @tool("get_analysis_context")
    def get_analysis_context() -> dict[str, Any]:
        """Return validated Agent 1 output scoped strictly to the current email."""
        trace_sink.append({"name": "get_analysis_context", "status": "ok"})
        return {
            "emailId": str(email_id),
            "truncated": truncated,
            "intelligence": intelligence.model_dump(mode="json") if intelligence else None,
        }

    return [get_language_preference, get_analysis_context]
