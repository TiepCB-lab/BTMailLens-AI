from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import secrets
import time
from collections.abc import Callable
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Account, Preference
from app.security import AppError, decrypt_secret, encrypt_secret


class OAuthCredentialsChanged(Exception):
    """The stored refresh token changed while a request was in flight."""


GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_EXCHANGE_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
logger = logging.getLogger(__name__)
GMAIL_OAUTH_SCOPES = "openid email https://www.googleapis.com/auth/gmail.readonly"
OAUTH_STATE_COOKIE_NAME = "btmaillens_oauth_state"
OAUTH_STATE_TTL_SECONDS = 600


def _ensure_oauth_configured(settings: Settings) -> None:
    cid = settings.google_client_id.strip()
    csec = settings.google_client_secret.strip()
    if not cid or cid.startswith("CHANGE_ME") or not csec or csec.startswith("CHANGE_ME"):
        raise AppError(
            503,
            "GOOGLE_OAUTH_NOT_CONFIGURED",
            "Google OAuth credentials are not configured in environment.",
        )


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def create_oauth_authorization_url(
    *,
    settings: Settings,
    needs_consent_prompt: bool,
) -> tuple[str, str]:
    _ensure_oauth_configured(settings)
    state = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(48)
    code_challenge = _pkce_challenge(code_verifier)
    issued_at = int(time.time())

    raw_cookie = f"{state}|{code_verifier}|{issued_at}"
    encoded = base64.urlsafe_b64encode(raw_cookie.encode("utf-8")).decode("ascii")
    sig = hmac.new(
        settings.session_secret_key.encode("utf-8"),
        encoded.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    signed_state_cookie = f"{encoded}.{sig}"

    params: dict[str, str] = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GMAIL_OAUTH_SCOPES,
        "access_type": "offline",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if needs_consent_prompt:
        params["prompt"] = "consent"

    return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}", signed_state_cookie


def verify_oauth_state_cookie(
    *,
    cookie_value: str | None,
    query_state: str | None,
    secret_key: str,
) -> str:
    if not cookie_value or not query_state:
        raise AppError(400, "INVALID_OAUTH_STATE", "Missing OAuth state parameter or state cookie.")
    parts = cookie_value.split(".", maxsplit=1)
    if len(parts) != 2:
        raise AppError(400, "INVALID_OAUTH_STATE", "Malformed OAuth state cookie.")
    encoded, sig = parts
    expected_sig = hmac.new(
        secret_key.encode("utf-8"),
        encoded.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise AppError(400, "INVALID_OAUTH_STATE", "Invalid OAuth state signature.")

    try:
        decoded = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
        expected_state, code_verifier, issued_str = decoded.split("|", maxsplit=2)
        issued_at = int(issued_str)
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise AppError(400, "INVALID_OAUTH_STATE", "Corrupted OAuth state payload.") from exc

    if not secrets.compare_digest(query_state, expected_state):
        raise AppError(400, "INVALID_OAUTH_STATE", "OAuth state mismatch.")
    if int(time.time()) - issued_at > OAUTH_STATE_TTL_SECONDS:
        raise AppError(400, "OAUTH_STATE_EXPIRED", "OAuth authorization session expired.")

    return code_verifier


def complete_google_oauth_callback(
    db: Session,
    *,
    code: str,
    code_verifier: str,
    settings: Settings,
    transport: httpx.BaseTransport | None = None,
) -> Account:
    _ensure_oauth_configured(settings)
    with httpx.Client(transport=transport, timeout=15.0) as client:
        tok_resp = client.post(
            GOOGLE_OAUTH_EXCHANGE_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if tok_resp.status_code != 200:
            raise AppError(400, "OAUTH_TOKEN_EXCHANGE_FAILED", "Google token exchange failed.")
        tok_data = tok_resp.json()
        access_token = str(tok_data.get("access_token") or "")
        refresh_token = tok_data.get("refresh_token")
        if not access_token:
            raise AppError(400, "OAUTH_TOKEN_EXCHANGE_FAILED", "Missing Google access token.")

        u_resp = client.get(
            GOOGLE_USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if u_resp.status_code != 200:
            raise AppError(400, "OAUTH_USERINFO_FAILED", "Could not fetch Google account identity.")
        u_data = u_resp.json()
        google_sub = str(u_data.get("sub") or "").strip()
        email_addr = str(u_data.get("email") or "").strip()
        if not google_sub or not email_addr:
            raise AppError(400, "OAUTH_USERINFO_INVALID", "Google identity missing sub or email.")

    account = db.execute(select(Account).limit(1)).scalar_one_or_none()
    if account is None:
        account = Account(
            google_subject=google_sub,
            email=email_addr,
            status="CONNECTED",
        )
        db.add(account)
        db.flush()
    else:
        account.google_subject = google_sub
        account.email = email_addr
        account.status = "CONNECTED"

    if isinstance(refresh_token, str) and refresh_token.strip():
        account.encrypted_refresh_token = encrypt_secret(
            refresh_token.strip(),
            settings.token_encryption_key,
        )
    elif not account.encrypted_refresh_token:
        account.status = "RECONNECT_REQUIRED"

    if db.get(Preference, account.id) is None:
        db.add(
            Preference(
                account_id=account.id,
                language="vi",
                topics=["ACADEMIC", "CAREER", "COMPETITION", "TECHNOLOGY"],
                telegram_enabled=False,
                timezone="Asia/Ho_Chi_Minh",
                daily_limit=50,
            )
        )

    db.commit()
    db.refresh(account)
    return account


def exchange_google_access_token_for_sync(
    db: Session,
    account: Account,
    *,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
    before_account_change: Callable[[], None] | None = None,
) -> str | None:
    cfg = settings or get_settings()
    if not account.encrypted_refresh_token:
        if before_account_change is not None:
            before_account_change()
        db.refresh(account, with_for_update=True)
        if account.encrypted_refresh_token:
            raise OAuthCredentialsChanged
        if account.status == "DISCONNECTED":
            return None
        account.status = "RECONNECT_REQUIRED"
        db.commit()
        return None

    original_token = account.encrypted_refresh_token
    refresh_token = decrypt_secret(original_token, cfg.token_encryption_key)
    with httpx.Client(transport=transport, timeout=15.0) as client:
        resp = client.post(
            GOOGLE_OAUTH_EXCHANGE_URL,
            data={
                "client_id": cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    if resp.status_code == 200:
        access_tok = str(resp.json().get("access_token") or "")
        return access_tok or None

    if resp.status_code == 429 or resp.status_code >= 500:
        resp.raise_for_status()

    err_payload = (
        resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    )
    if resp.status_code in {400, 401} and err_payload.get("error") == "invalid_grant":
        if before_account_change is not None:
            before_account_change()
        db.refresh(account, with_for_update=True)
        if account.encrypted_refresh_token != original_token:
            raise OAuthCredentialsChanged
        account.encrypted_refresh_token = None
        account.status = "RECONNECT_REQUIRED"
        db.commit()
        return None
    return None


def disconnect_google_account(
    db: Session,
    account: Account,
    *,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> None:
    cfg = settings or get_settings()
    if account.encrypted_refresh_token:
        try:
            refresh_tok = decrypt_secret(account.encrypted_refresh_token, cfg.token_encryption_key)
            with httpx.Client(transport=transport, timeout=10.0) as client:
                client.post(GOOGLE_REVOKE_ENDPOINT, data={"token": refresh_tok})
        except Exception:
            logger.debug("Best-effort Google token revocation failed during disconnect.")
    account.encrypted_refresh_token = None
    account.status = "DISCONNECTED"
    account.sync_page_token = None
    db.commit()
