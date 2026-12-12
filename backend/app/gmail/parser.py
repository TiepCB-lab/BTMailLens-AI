from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup

MAX_EMAIL_INPUT_CHARS = 12_000

_STRIP_TAGS = (
    "script",
    "style",
    "noscript",
    "iframe",
    "object",
    "embed",
    "svg",
    "img",
    "link",
    "meta",
)
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

_SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "OTP_CODE",
        re.compile(
            r"\b(?:otp|one[- ]time\s+password|verification\s+code|security\s+code|"
            r"mã\s+xác\s+thực|mã\s+otp)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "PASSWORD_RESET",
        re.compile(
            r"\b(?:password\s+reset|reset\s+your\s+password|đặt\s+lại\s+mật\s+khẩu|"
            r"khôi\s+phục\s+mật\s+khẩu)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "PAYMENT_SECRET",
        re.compile(
            r"\b(?:cvv|cvc|card\s+security\s+code|số\s+thẻ\s+tín\s+dụng|mã\s+pin\s+ngân\s+hàng)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "MEDICAL_CONFIDENTIAL",
        re.compile(
            r"\b(?:patient\s+medical\s+record|hồ\s+sơ\s+bệnh\s+án\s+bảo\s+mật)\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class NormalizedEmailContent:
    text: str
    body_hash: str
    truncated: bool
    is_empty: bool


def html_to_safe_text(html_text: str) -> str:
    if not html_text or not html_text.strip():
        return ""
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all(_STRIP_TAGS):
        tag.decompose()
    extracted = soup.get_text(separator="\n")
    return _clean_whitespace(extracted)


def _clean_whitespace(raw: str) -> str:
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    normalized = "\n".join(line.rstrip(" \t") for line in normalized.split("\n"))
    normalized = _MULTI_SPACE_RE.sub(" ", normalized)
    normalized = _MULTI_NEWLINE_RE.sub("\n\n", normalized)
    return normalized.strip()


def normalize_email_content(
    *,
    plain_text: str | None,
    html_text: str | None,
    max_chars: int = MAX_EMAIL_INPUT_CHARS,
) -> NormalizedEmailContent:
    cleaned_plain = _clean_whitespace(plain_text) if plain_text else ""
    cleaned_html = html_to_safe_text(html_text) if html_text else ""
    chosen = cleaned_plain if cleaned_plain else cleaned_html

    if not chosen:
        empty_hash = hashlib.sha256(b"").hexdigest()
        return NormalizedEmailContent(
            text="",
            body_hash=empty_hash,
            truncated=False,
            is_empty=True,
        )

    truncated = False
    if len(chosen) > max_chars:
        chosen = chosen[:max_chars]
        truncated = True

    digest = hashlib.sha256(chosen.encode("utf-8")).hexdigest()
    return NormalizedEmailContent(
        text=chosen,
        body_hash=digest,
        truncated=truncated,
        is_empty=False,
    )


def detect_sensitive_content(subject: str, body_text: str) -> tuple[bool, str | None]:
    combined = f"{subject}\n{body_text}"
    for reason_code, pattern in _SENSITIVE_PATTERNS:
        if pattern.search(combined):
            return True, reason_code
    return False, None


def _decode_base64url(data: str | None) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error):
        return ""
    return raw.decode("utf-8", errors="replace")


def extract_bodies_from_gmail_payload(
    payload: dict[str, Any] | None,
) -> tuple[str | None, str | None]:
    if not payload:
        return None, None

    plain_parts: list[str] = []
    html_parts: list[str] = []

    def _walk(part: dict[str, Any]) -> None:
        mime_type = str(part.get("mimeType") or "").lower()
        filename = str(part.get("filename") or "")
        if filename:
            return
        body = part.get("body") or {}
        data = body.get("data")
        if mime_type == "text/plain" and isinstance(data, str):
            decoded = _decode_base64url(data)
            if decoded:
                plain_parts.append(decoded)
        elif mime_type == "text/html" and isinstance(data, str):
            decoded = _decode_base64url(data)
            if decoded:
                html_parts.append(decoded)

        for child in part.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    _walk(payload)
    plain = "\n\n".join(plain_parts) if plain_parts else None
    html = "\n\n".join(html_parts) if html_parts else None
    return plain, html
