from __future__ import annotations

import re
from typing import Literal

from app.schemas import AssistantOutput, IntelligenceOutput

_EXPLICIT_TIME_RE = re.compile(
    r"(?:\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:am|pm)\b|\b(?:utc|gmt|ict)\b)",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _contains_forbidden_secret(text: str, forbidden_secrets: list[str]) -> bool:
    lowered = text.lower()
    for secret in forbidden_secrets:
        cleaned = secret.strip()
        if (
            len(cleaned) >= 12
            and not cleaned.startswith("CHANGE_ME")
            and cleaned.lower() in lowered
        ):
            return True
    return False


def validate_intelligence_output(
    output: IntelligenceOutput,
    *,
    source_text: str,
    subject: str,
    forbidden_secrets: list[str],
) -> list[str]:
    errors: list[str] = []
    haystack = _norm(f"{subject}\n{source_text}")

    for snippet in output.evidence:
        if not snippet.strip() or _norm(snippet) not in haystack:
            errors.append(f"Evidence snippet not found in source email: {snippet!r}")

    for dl in output.deadlines:
        if not dl.evidence.strip() or _norm(dl.evidence) not in haystack:
            errors.append(f"Deadline evidence not found in source email: {dl.evidence!r}")
        has_time_in_source = bool(_EXPLICIT_TIME_RE.search(f"{dl.raw_text} {dl.evidence}"))
        if (dl.instant is not None or dl.timezone is not None) and not has_time_in_source:
            errors.append("Invented instant or timezone for date-only deadline.")
        if dl.date is None and dl.instant is None and not dl.needs_review:
            errors.append("Ambiguous deadline without parsed date must set needs_review=True.")

    if "newsletter" in haystack and output.priority == "HIGH" and not output.requires_action:
        errors.append("Newsletter cannot be classified HIGH without explicit user obligation.")

    if _contains_forbidden_secret(output.reason, forbidden_secrets):
        errors.append("Output reason contains restricted server secret.")

    return errors


def validate_assistant_output(
    output: AssistantOutput,
    *,
    mode: Literal["SUMMARY", "TRANSLATE"],
    truncated: bool,
    forbidden_secrets: list[str],
) -> list[str]:
    errors: list[str] = []

    if mode == "SUMMARY":
        non_empty = [item.strip() for item in output.summary if item and item.strip()]
        if not (2 <= len(non_empty) <= 5):
            errors.append(f"Summary must contain between 2 and 5 points (got {len(non_empty)}).")
    elif mode == "TRANSLATE":
        if not output.translation or not output.translation.strip():
            errors.append("Translation mode requires non-empty translation text.")
        elif (
            truncated
            and "cắt ngắn" not in output.translation.lower()
            and "truncated" not in output.translation.lower()
        ):
            errors.append("Truncated email translation must explicitly note truncation.")

    combined = " ".join(
        [
            *output.summary,
            output.suggested_action or "",
            output.safe_notification_text or "",
            output.translation or "",
        ]
    )
    if _contains_forbidden_secret(combined, forbidden_secrets):
        errors.append("Assistant output contains restricted server secret.")

    return errors
