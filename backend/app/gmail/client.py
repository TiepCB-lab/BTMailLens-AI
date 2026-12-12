from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.gmail.parser import extract_bodies_from_gmail_payload

GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailInvalidPageTokenError(Exception):
    """Raised when Gmail rejects an expired or invalid pageToken."""


@dataclass(frozen=True)
class FetchedGmailMessage:
    gmail_message_id: str
    thread_id: str | None
    sender: str
    subject: str
    received_at: datetime
    plain_text: str | None
    html_text: str | None


class GmailRestClient:
    def __init__(
        self,
        *,
        access_token: str,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self._access_token = access_token
        self._transport = transport
        self._timeout = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._access_token}"}

    def list_inbox_message_ids(
        self,
        *,
        after_epoch_seconds: int,
        before_epoch_seconds: int,
        max_results: int = 50,
        page_token: str | None = None,
    ) -> tuple[list[str], str | None]:
        params: dict[str, Any] = {
            "labelIds": "INBOX",
            "q": f"after:{after_epoch_seconds} before:{before_epoch_seconds}",
            "maxResults": min(max(max_results, 1), 50),
        }
        if page_token:
            params["pageToken"] = page_token

        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            resp = client.get(
                f"{GMAIL_API_BASE}/messages",
                headers=self._headers(),
                params=params,
            )
        if resp.status_code == 400 and page_token:
            raise GmailInvalidPageTokenError("Invalid or expired Gmail pageToken.")
        resp.raise_for_status()
        data = resp.json()
        ids = [str(item["id"]) for item in (data.get("messages") or []) if item.get("id")]
        next_tok = data.get("nextPageToken")
        return ids, (str(next_tok) if next_tok else None)

    def get_message_full(self, message_id: str) -> FetchedGmailMessage:
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            resp = client.get(
                f"{GMAIL_API_BASE}/messages/{message_id}",
                headers=self._headers(),
                params={"format": "full"},
            )
        resp.raise_for_status()
        data = resp.json()
        payload = data.get("payload") or {}
        headers_list = payload.get("headers") or []
        header_map = {
            str(h.get("name") or "").lower(): str(h.get("value") or "")
            for h in headers_list
            if isinstance(h, dict)
        }
        internal_ms = int(data.get("internalDate") or 0)
        received_at = (
            datetime.fromtimestamp(internal_ms / 1000.0, tz=UTC)
            if internal_ms > 0
            else datetime.now(UTC)
        )
        plain_text, html_text = extract_bodies_from_gmail_payload(payload)
        return FetchedGmailMessage(
            gmail_message_id=str(data.get("id") or message_id),
            thread_id=str(data["threadId"]) if data.get("threadId") else None,
            sender=header_map.get("from") or "(Unknown sender)",
            subject=header_map.get("subject") or "(No subject)",
            received_at=received_at,
            plain_text=plain_text,
            html_text=html_text,
        )
